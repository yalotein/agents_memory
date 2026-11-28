"""Per-workspace RAGFlow tenants (P10-5): lifecycle, reconciler and the token lookup.

Every personal or team workspace gets its own RAGFlow user (email derived from
``AM_RAGFLOW_TENANT_SALT``), an API key minted by the provisioner superuser and sealed by
:class:`TokenVault`, and the operator's model profile. ``agents_memory.ragflow_tenants``
(0016) holds the status machine; every transition for one scope runs under
:func:`scope_lock`. Tokens, sealed values and the salt are never logged; ``last_error``
holds the exception type and an HTTP status (or a reason) only.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import sqlalchemy as sa

from .errors import MemoryError
from .ragflow_admin import DEFAULT_API_URL, RagflowAdmin, RagflowAdminError
from .ragflow_models import ModelProfile, apply_model_profile, model_profile_from_env, profile_sha
from .token_vault import TokenVault

SALT_ENV = "AM_RAGFLOW_TENANT_SALT"
ES_URL_ENV = (
    "AM_RAGFLOW_ES_URL"  # RAGFlow's Elasticsearch, where retire drops the tenant's chunk index
)
STATUSES = ("pending", "ready", "migrating", "active", "retiring", "retired", "failed")
_T = "agents_memory.ragflow_tenants"
_COLS = "scope_id, status, ragflow_email, ragflow_user_id, token_sealed, model_profile_sha, attempts, last_error"
_CACHE_MAX = 256


def tenant_email(scope_id: str, salt: bytes) -> str:
    return f"am-{hmac.new(salt, scope_id.encode(), hashlib.sha256).hexdigest()[:32]}@agents-memory.invalid"


@dataclass(frozen=True)
class TenantRow:
    scope_id: str
    status: str
    ragflow_email: str
    ragflow_user_id: str | None
    token_sealed: str | None
    model_profile_sha: str | None
    attempts: int
    last_error: str | None


@contextmanager
def scope_lock(store: Any, scope_id: str) -> Iterator[bool]:
    """Session advisory lock for one scope; yields whether it was taken (never waits).

    An engine-backed store takes it on its own pooled connection; a bound (test) store on
    its bound connection.
    """
    params = {"k": f"am.ragflow_tenant:{scope_id}"}
    with store._connect(tenant=None, user=None) as conn:
        got = bool(
            conn.execute(
                sa.text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), params
            ).scalar_one()
        )
        try:
            yield got
        finally:
            if got:
                conn.execute(sa.text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), params)


def _error(exc: Exception) -> str:
    """Exception type plus an HTTP status or a catalog reason; never a message body."""
    if isinstance(exc, RagflowAdminError):
        return f"{type(exc).__name__}:{exc.status}"
    if isinstance(exc, MemoryError):
        return f"{type(exc).__name__}:{exc.detail.details.get('reason', exc.code.value)}"
    return type(exc).__name__


def unavailable(last_error: str | None) -> bool:
    """True when a stored ``last_error`` means the admin server or RAGFlow did not answer."""
    if not last_error:
        return False
    tail = last_error.rpartition(":")[2]
    return tail in ("0", "ragflow_unavailable", "provider_unavailable") or (
        tail.isdigit() and int(tail) >= 500
    )


def status_counts(store: Any) -> dict[str, int]:
    """Counts by status, plus ``legacy``, ``items_failed`` and ``stuck_migrating`` (> 15 min)."""
    with store._connect(tenant=None, user=None) as conn:
        out = {s: 0 for s in STATUSES}
        out.update(
            dict(conn.execute(sa.text(f"SELECT status, count(*) FROM {_T} GROUP BY status")).all())
        )
        # Only a default binding can be in the shared tenant; named datasets live in the workspace's own.
        # A retiring or retired workspace had its own tenant, so its leftover binding is not legacy.
        out["legacy"] = conn.execute(
            sa.text(
                "SELECT count(*) FROM agents_memory.scope_datasets d LEFT JOIN "
                + _T
                + " t USING (scope_id)"
                " WHERE d.is_default AND (t.status IS NULL OR t.status NOT IN ('active', 'retiring', 'retired'))"
            )
        ).scalar_one()
        out["items_failed"] = conn.execute(
            sa.text(
                "SELECT count(*) FROM agents_memory.ragflow_migration_items WHERE status = 'failed'"
            )
        ).scalar_one()
        out["stuck_migrating"] = conn.execute(
            sa.text(
                f"SELECT count(*) FROM {_T} WHERE status = 'migrating'"
                " AND status_changed_at < now() - interval '15 minutes'"
            )
        ).scalar_one()
    return out


class RagflowTenants:
    def __init__(
        self,
        store: Any,
        *,
        admin: RagflowAdmin | None,
        vault: TokenVault,
        salt: bytes,
        api_url: str,
        profile: ModelProfile | None,
        es_url: str | None = None,
    ) -> None:
        self.store, self.admin, self.vault, self.profile = store, admin, vault, profile
        self.es_url = (es_url or "").strip().rstrip("/") or None
        self._salt = salt
        self._api = api_url.rstrip("/") + "/api/v1"
        self._tokens: dict[str, str] = {}
        self.sleep: Callable[[float], None] = time.sleep

    @classmethod
    def from_env(cls, store: Any) -> RagflowTenants | None:
        vault = TokenVault.from_env()
        salt = os.environ.get(SALT_ENV, "").strip()
        if vault is None or not salt:
            return None
        return cls(
            store,
            admin=RagflowAdmin.from_env(),
            vault=vault,
            salt=salt.encode(),
            api_url=os.environ.get("RAGFLOW_BASE_URL") or DEFAULT_API_URL,
            profile=model_profile_from_env(),
            es_url=os.environ.get(ES_URL_ENV),
        )

    # -- reads -------------------------------------------------------------------------
    # Request-time reads and lifecycle writes run in the scope's own context with the caller's
    # ``user``; a personal scope is its own user. A team scope without a member user fails closed
    # once RLS is on (maintenance runs over the owner DSN, where the context is not checked).

    def status_of(self, scope_id: str, *, user: str | None = None) -> TenantRow | None:
        with self.store._connect(tenant=scope_id, user=user or scope_id) as conn:
            row = conn.execute(
                sa.text(f"SELECT {_COLS} FROM {_T} WHERE scope_id = :s"), {"s": scope_id}
            ).one_or_none()
        return TenantRow(*row) if row else None

    def token_for(
        self,
        scope_id: str,
        *,
        states: frozenset[str] = frozenset({"active"}),
        user: str | None = None,
    ) -> str | None:
        row = self.status_of(scope_id, user=user)
        if row is None or row.status not in states or not row.token_sealed:
            return None
        key = hashlib.sha256(
            f"{scope_id}\0{row.token_sealed}".encode()
        ).hexdigest()  # scope keeps the AAD bind
        token = self._tokens.get(key)
        if token is None:
            token = self.vault.open(scope_id, row.token_sealed)
            if len(self._tokens) >= _CACHE_MAX:
                self._tokens.pop(next(iter(self._tokens)))
            self._tokens[key] = token
        return token

    # -- writes ------------------------------------------------------------------------

    def _exec(self, sql: str, *, user: str | None = None, **params: Any) -> None:
        with self.store._begin(tenant=params["s"], user=user or params["s"]) as conn:
            conn.execute(sa.text(sql), params)

    def _client(self, token: str) -> httpx.Client:
        return httpx.Client(
            base_url=self._api, headers={"Authorization": f"Bearer {token}"}, timeout=30
        )

    def _with_client(self, token: str, fn: Callable[[Any], Any]) -> Any:
        client = self._client(token)
        try:
            return fn(client)
        finally:
            getattr(client, "close", lambda: None)()

    def _insert(self, scope_id: str, user: str | None = None) -> None:
        self._exec(
            f"INSERT INTO {_T} (scope_id, ragflow_email) VALUES (:s, :e) ON CONFLICT (scope_id) DO NOTHING",
            user=user,
            s=scope_id,
            e=tenant_email(scope_id, self._salt),
        )

    def request_tenant(self, scope_id: str, *, user: str | None = None) -> TenantRow:
        return self.ensure_tenant(scope_id, activate=True, user=user)

    def ensure_tenant(self, scope_id: str, *, activate: bool, user: str | None = None) -> TenantRow:
        """Provision (or re-check) the tenant; failures land in ``failed``, never raise."""
        self._insert(scope_id, user)
        with scope_lock(self.store, scope_id) as got:
            row = self.status_of(scope_id, user=user)
            if not got or row is None or row.status not in ("pending", "failed", "ready", "active"):
                return row  # busy, or owned by the migration / retirement path
            sealed, user_id = row.token_sealed, row.ragflow_user_id
            try:
                self._need_admin()
                user_id = self.admin.ensure_user(
                    row.ragflow_email, secrets.token_urlsafe(32)
                )  # password discarded
                if sealed is None:
                    sealed = self.vault.seal(scope_id, self.admin.mint_key(row.ragflow_email))
                token = self.vault.open(scope_id, sealed)
                sha = self._with_client(
                    token, lambda c: apply_model_profile(c, self.profile, scope_id)
                )
            except Exception as exc:  # every provisioning error parks the row in failed
                self._exec(
                    f"UPDATE {_T} SET status = 'failed', attempts = attempts + 1, last_error = :err,"
                    " token_sealed = :t, ragflow_user_id = :u,"
                    " status_changed_at = CASE WHEN status = 'failed' THEN status_changed_at ELSE now() END"
                    " WHERE scope_id = :s AND status = :old",
                    user=user,
                    s=scope_id,
                    old=row.status,
                    err=_error(exc),
                    t=sealed,
                    u=user_id,
                )
                return self.status_of(scope_id, user=user)
            legacy = self.store.bound_dataset_id(scope_id, user=user) is not None
            if row.status in ("ready", "active"):
                status = row.status
            else:
                status = "active" if activate and not legacy else "ready"
            self._exec(
                f"UPDATE {_T} SET status = :st, token_sealed = :t, ragflow_user_id = :u,"
                " model_profile_sha = :sha, last_error = NULL,"
                " status_changed_at = CASE WHEN status = :st THEN status_changed_at ELSE now() END"
                " WHERE scope_id = :s AND status = :old",  # a concurrent purge wins
                user=user,
                s=scope_id,
                old=row.status,
                st=status,
                t=sealed,
                u=user_id,
                sha=sha,
            )
            return self.status_of(scope_id, user=user)

    def _need_admin(self) -> RagflowAdmin:
        if self.admin is None:
            raise RagflowAdminError(0, "RAGFlow provisioner is not configured")
        return self.admin

    def _delete_keys(self, email: str) -> int:
        keys = self.admin.list_keys(email)
        for key in keys:
            self.admin.delete_key(email, key)
        return len(keys)

    def _mark_retiring(self, scope_id: str, user: str | None = None) -> TenantRow | None:
        """Drop the sealed token and move to ``retiring`` (busy lock or not: a purge always wins)."""
        with scope_lock(self.store, scope_id):
            row = self.status_of(scope_id, user=user)
            if row is not None and row.status != "retired":
                self._exec(
                    f"UPDATE {_T} SET status = 'retiring', token_sealed = NULL,"
                    " status_changed_at = CASE WHEN status = 'retiring' THEN status_changed_at ELSE now() END"
                    " WHERE scope_id = :s",
                    user=user,
                    s=scope_id,
                )
        return row

    def on_purge(self, scope_id: str, *, user: str | None = None) -> None:
        """Any status but ``retired`` -> ``retiring``; the token is dropped first, then every key."""
        row = self._mark_retiring(scope_id, user)
        if row is not None and row.status != "retired" and self.admin is not None:
            try:
                self._delete_keys(row.ragflow_email)
            except RagflowAdminError as exc:  # reconcile's retire deletes them again
                self._record(scope_id, exc, user)

    def _record(self, scope_id: str, exc: Exception, user: str | None = None) -> None:
        self._exec(
            f"UPDATE {_T} SET attempts = attempts + 1, last_error = :err WHERE scope_id = :s",
            user=user,
            s=scope_id,
            err=_error(exc),
        )

    def retire(self, scope_id: str, *, delete_user: bool) -> dict:
        row = self._mark_retiring(scope_id)
        if row is None:
            raise LookupError("no RAGFlow tenant for this scope")
        self._need_admin()
        email, user_deleted, keys_deleted = row.ragflow_email, False, 0
        try:
            if delete_user and row.status != "retired":
                # RAGFlow's delete_user_data removes agents, dialogs and searches only with a dataset present.
                def ensure_dataset(c: Any) -> None:
                    if not (c.get("/datasets", params={"page_size": 1}).json().get("data") or []):
                        code = (
                            c.post("/datasets", json={"name": "am-retire", "permission": "me"})
                            .json()
                            .get("code")
                        )
                        if code != 0:
                            raise RagflowAdminError(500, f"RAGFlow POST /datasets: {code}")

                self._with_client(self.admin.mint_key(email), ensure_dataset)
            keys_deleted = self._delete_keys(email)
            if delete_user:
                self.admin.delete_user(email)
                user_deleted = True
        except RagflowAdminError as exc:
            if exc.status != 404:  # 404: the RAGFlow user is already gone
                self._record(scope_id, exc)
                raise
            user_deleted = delete_user
        index = f"ragflow_{row.ragflow_user_id}" if row.ragflow_user_id else None
        drop = f'curl -X DELETE "$ES_URL/{index}"' if index else None
        if user_deleted and index and self.es_url:  # before 'retired', so a failed drop is retried
            try:
                self._drop_index(index)
            except (RagflowAdminError, httpx.HTTPError) as exc:
                self._record(scope_id, exc)
                raise
            drop = "dropped"
        if user_deleted:
            self._exec(
                f"UPDATE {_T} SET status = 'retired', last_error = NULL, status_changed_at = now()"
                " WHERE scope_id = :s AND status <> 'retired'",
                s=scope_id,
            )
        return {"keys_deleted": keys_deleted, "user_deleted": user_deleted, "index_drop": drop}

    def _drop_index(self, index: str) -> None:
        """RAGFlow never drops a deleted tenant's chunk index; an index already gone is fine."""
        status = httpx.delete(f"{self.es_url}/{index}", timeout=30).status_code
        if status not in (200, 404):
            raise RagflowAdminError(status, "Elasticsearch index drop")

    def rotate_token(self, scope_id: str, *, grace_s: int = 60) -> None:
        """Mint and store a new key, then delete the old one after ``grace_s`` seconds."""
        with scope_lock(self.store, scope_id) as got:
            row = self.status_of(scope_id)
            if not got or row is None or row.status not in ("ready", "migrating", "active"):
                return
            old = self.vault.open(scope_id, row.token_sealed) if row.token_sealed else None
            sealed = self.vault.seal(scope_id, self._need_admin().mint_key(row.ragflow_email))
            self._exec(
                f"UPDATE {_T} SET token_sealed = :t WHERE scope_id = :s", s=scope_id, t=sealed
            )
        if old is not None:
            if grace_s > 0:
                self.sleep(grace_s)
            try:
                self.admin.delete_key(row.ragflow_email, old)
            except RagflowAdminError as exc:
                if exc.status != 404:
                    raise

    def rotate_all(self, *, grace_s: int = 60) -> int:
        # shortcut: one grace sleep per scope; batch the old-key deletes if fleets grow large.
        with self.store._connect(tenant=None, user=None) as conn:
            scopes = (
                conn.execute(
                    sa.text(
                        f"SELECT scope_id FROM {_T} WHERE status IN ('ready','migrating','active')"
                        " AND token_sealed IS NOT NULL ORDER BY scope_id"
                    )
                )
                .scalars()
                .all()
            )
        for scope_id in scopes:
            self.rotate_token(scope_id, grace_s=grace_s)
        return len(scopes)

    def rekey(self) -> int:
        """Reseal every token not under the first key of the ring; returns the count."""
        with self.store._connect(tenant=None, user=None) as conn:
            rows = conn.execute(
                sa.text(f"SELECT scope_id, token_sealed FROM {_T} WHERE token_sealed IS NOT NULL")
            ).all()
        n = 0
        for scope_id, sealed in rows:
            if self.vault.needs_rekey(sealed):
                self._exec(
                    f"UPDATE {_T} SET token_sealed = :new WHERE scope_id = :s AND token_sealed = :old",
                    s=scope_id,
                    old=sealed,
                    new=self.vault.seal(scope_id, self.vault.open(scope_id, sealed)),
                )
                n += 1
        return n

    def _check_active(self, row: TenantRow) -> str:
        token = self.vault.open(row.scope_id, row.token_sealed)
        resp = self._with_client(token, lambda c: c.get("/datasets", params={"page_size": 1}))
        if 401 in (resp.status_code, resp.json().get("code")):
            self.rotate_token(row.scope_id, grace_s=0)
            token, outcome = self.token_for(row.scope_id), "rotated"
            if token is None:
                return "busy"
        else:
            outcome = "ok"
        if self.profile is not None and row.model_profile_sha != profile_sha(self.profile):
            sha = self._with_client(
                token, lambda c: apply_model_profile(c, self.profile, row.scope_id)
            )
            self._exec(
                f"UPDATE {_T} SET model_profile_sha = :sha WHERE scope_id = :s",
                s=row.scope_id,
                sha=sha,
            )
            outcome = "reprofiled"
        return outcome

    def reconcile(self, *, limit: int = 50) -> dict[str, int]:
        """One pass: ensure pending/failed, finish retiring, probe active tokens and profiles."""
        out = dict.fromkeys(
            (
                "activated",
                "ready",
                "failed",
                "unavailable",
                "busy",
                "retired",
                "ok",
                "rotated",
                "reprofiled",
            ),
            0,
        )
        with self.store._connect(tenant=None, user=None) as conn:
            rows = [
                TenantRow(*r)
                for r in conn.execute(
                    sa.text(
                        f"SELECT {_COLS} FROM {_T} WHERE status IN ('pending','failed','retiring','active')"
                        " ORDER BY status_changed_at LIMIT :n"
                    ),
                    {"n": limit},
                ).all()
            ]
        for row in rows:
            try:
                if row.status in ("pending", "failed"):
                    new = self.ensure_tenant(row.scope_id, activate=True)
                    key = {"active": "activated", "ready": "ready"}.get(
                        new.status if new else "", "busy"
                    )
                    if new and new.status == "failed":
                        key = "unavailable" if unavailable(new.last_error) else "failed"
                    out[key] += 1
                elif row.status == "retiring":
                    self.retire(row.scope_id, delete_user=True)
                    out["retired"] += 1
                else:
                    out[self._check_active(row)] += 1
            except (RagflowAdminError, MemoryError, httpx.HTTPError, ValueError) as exc:
                out[
                    "unavailable"
                    if unavailable(_error(exc)) or isinstance(exc, httpx.HTTPError)
                    else "failed"
                ] += 1
        return out
