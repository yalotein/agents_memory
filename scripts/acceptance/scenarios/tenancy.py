"""Tenancy scenario (P10-11): every workspace reads and writes through its own RAGFlow tenant.

Setup mints keys for ``owner``, ``member`` and ``removed``, creates team A (``member`` and
``removed`` in it) and team B (owner only), each with its own ``Idempotency-Key``, and opens
gateway sessions in team A for ``member`` and ``removed``. ``migrate_legacy`` seeds a third
team on the shared service tenant through the owner DSN and the service key, migrates it with
``migrate_scope(apply=True)`` and purges the legacy dataset. Every scope is registered before it
is created, so cleanup retires its tenant (``cleanup.retire_tenants``). Check ids are
``tenancy.<row>``; facts are statuses, codes and counts, never a token.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping

import sqlalchemy as sa

from scripts.acceptance import cleanup, kit, personas, surfaces
from scripts.acceptance.kit import Ctx, check, envelope_problems

REQUIRES = (
    "RAGFLOW_PROVISIONER_EMAIL",
    "RAGFLOW_PROVISIONER_PASSWORD",
    "AM_RAGFLOW_TOKEN_KEYS",
    "AM_RAGFLOW_TENANT_SALT",
    "RAGFLOW_API_KEY",
)
LABELS = ("owner", "member", "removed")
PARSE_TIMEOUT_S = 180
_T = "agents_memory.ragflow_tenants"


def _team_id(owner: str, idem: str) -> str:
    return f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"


def _setup(
    ctx: Ctx, env: Mapping[str, str], platform: str
) -> tuple[dict[str, str], dict[str, str], str, str]:
    """Keys of the three personas, their user ids, team A (member and removed) and team B (owner only)."""
    users = {label: f"acc.{ctx.nonce}.{label}" for label in LABELS}
    for user in users.values():
        ctx.registry.add_user(user)
    keys = {}
    for label, user in users.items():
        body = personas._ok(
            f"keys create {label}",
            surfaces.cli(
                ctx,
                env,
                None,
                None,
                "--profile",
                "local",
                "--as",
                user,
                "keys",
                "create",
                "--label",
                "acc-tenancy",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    teams = []
    for name, members in (("a", ("member", "removed")), ("b", ())):
        idem = f"acc-{ctx.nonce}-tenancy-{name}"
        team = _team_id(users["owner"], idem)
        ctx.registry.add_team(team)
        resp = kit.http(
            ctx,
            "POST",
            f"{platform}/am/v1/teams",
            bearer=keys["owner"],
            json={"name": f"acc tenancy {name} {ctx.nonce}"},
            headers={"Idempotency-Key": idem},
        )
        if (
            personas._ok(f"create team {name}", surfaces.from_response(resp), 201).get("team_id")
            != team
        ):
            raise personas.SetupFailed(f"create team {name}: unexpected team id")
        for label in members:
            personas.add_member(
                ctx, platform, team, keys["owner"], users[label], keys[label], f"add {label}"
            )
        teams.append(team)
    return keys, users, teams[0], teams[1]


def _enter(ctx: Ctx, gateway: str, key: str, team: str) -> str:
    opened = surfaces.gateway(
        ctx, gateway, "PUT", "/workbench/session", bearer=key, json={"workspace_id": team}
    )
    personas._ok("gateway session", opened, 200)
    if not opened["cookie"]:
        raise personas.SetupFailed("gateway session: no cookie")
    return personas._secret(ctx, opened["cookie"])


def _tenant_status(engine: sa.Engine, scope: str) -> str:
    with engine.connect() as conn:
        return (
            conn.execute(
                sa.text(f"SELECT status FROM {_T} WHERE scope_id = :s"), {"s": scope}
            ).scalar()
            or ""
        )


def _provision(ctx: Ctx, platform: str, owner_key: str, owner_engine: sa.Engine, team: str) -> str:
    """The first document call provisions team A's tenant; returns its dataset id."""
    listed = surfaces.rpc(
        ctx, platform, owner_key, "list_documents", {"workspace_id": team, "limit": 1}
    )
    found = surfaces.rpc(ctx, platform, owner_key, "list_workspaces", {})
    row = next(
        (w for w in found["body"].get("workspaces") or [] if w.get("workspace_id") == team), {}
    )
    status = _tenant_status(owner_engine, team)
    dataset = listed["body"].get("dataset_id") or ""
    check(
        ctx,
        "tenancy.provision",
        listed["status"] == 200
        and bool(dataset)
        and status == "active"
        and row.get("ragflow_status") == "ready",
        status=status,
        ragflow_status=row.get("ragflow_status") or "",
        list_status=listed["status"],
    )
    return dataset


def _cross_tenant(ctx: Ctx, gw: str, jar: str, a_kb: str, b_kb: str) -> None:
    listed = surfaces.gateway(ctx, gw, "GET", "/api/v1/datasets", cookie=jar)
    data = listed["body"].get("data")
    ids = {d.get("id") for d in data if isinstance(d, dict)} if isinstance(data, list) else set()
    mind = surfaces.gateway(
        ctx,
        gw,
        "POST",
        "/api/v1/chat/mindmap",
        cookie=jar,
        json={"question": "acceptance", "kb_ids": [b_kb]},
    )
    mind_code = mind["body"].get("code")
    check(
        ctx,
        "tenancy.cross_tenant",
        listed["status"] == 200
        and listed["body"].get("code") == 0
        and a_kb in ids
        and b_kb not in ids
        and isinstance(mind_code, int)
        and mind_code != 0,
        datasets=len(ids),
        own_listed=a_kb in ids,
        foreign_listed=b_kb in ids,
        mindmap_status=mind["status"],
        mindmap_code=mind_code if isinstance(mind_code, int) else -1,
    )


def _denied_and_families(ctx: Ctx, gw: str, jar: str) -> None:
    denied = {
        path: surfaces.gateway(ctx, gw, method, f"/api/v1/{path}", cookie=jar, json=body)["status"]
        for method, path, body in (
            ("POST", "system/tokens", {}),
            ("POST", "datasets", {"name": "x"}),
            ("PATCH", "users/me/models", {}),
        )
    }
    check(
        ctx,
        "tenancy.denied",
        set(denied.values()) == {403},
        **{p.replace("/", "_"): s for p, s in denied.items()},
    )
    codes = {
        fam: surfaces.gateway(ctx, gw, "GET", f"/api/v1/{fam}", cookie=jar)["body"].get("code")
        for fam in ("agents", "memories", "files")
    }
    check(
        ctx,
        "tenancy.families",
        set(codes.values()) == {0},
        **{f: c if isinstance(c, int) else -1 for f, c in codes.items()},
    )


def _migrating_503(
    ctx: Ctx, gw: str, jar: str, owner_engine: sa.Engine, team: str, a_kb: str
) -> None:
    flip = f"UPDATE {_T} SET status = :new, status_changed_at = now() WHERE scope_id = :s AND status = :old"
    with owner_engine.begin() as conn:
        frozen = conn.execute(
            sa.text(flip), {"s": team, "old": "active", "new": "migrating"}
        ).rowcount
    try:
        read = surfaces.gateway(ctx, gw, "GET", "/api/v1/datasets", cookie=jar)
        write = surfaces.gateway(
            ctx, gw, "POST", f"/api/v1/datasets/{a_kb}/documents", cookie=jar, json={}
        )
    finally:
        with owner_engine.begin() as conn:
            restored = conn.execute(
                sa.text(flip), {"s": team, "old": "migrating", "new": "active"}
            ).rowcount
    # Since P10-12 the gateway has no service key, so a migrating workspace refuses reads as well as writes.
    check(
        ctx,
        "tenancy.migrating_503",
        frozen == 1
        and restored == 1
        and not envelope_problems(
            read["status"], read["body"], code="WORKSPACE_PREPARING", status_expected=503
        )
        and not envelope_problems(
            write["status"], write["body"], code="WORKSPACE_PREPARING", status_expected=503
        ),
        read_status=read["status"],
        write_status=write["status"],
        write_code=write["code"] or "",
    )


def _removal(
    ctx: Ctx, platform: str, gw: str, owner_key: str, team: str, removed: str, jar: str
) -> None:
    resp = kit.http(
        ctx, "DELETE", f"{platform}/am/v1/teams/{team}/members/{removed}", bearer=owner_key
    )
    first = surfaces.gateway(ctx, gw, "GET", "/api/v1/datasets", cookie=jar)
    again = surfaces.gateway(ctx, gw, "GET", "/api/v1/datasets", cookie=jar)
    check(
        ctx,
        "tenancy.removal",
        resp.status_code == 204
        and (first["status"], first["code"], again["status"], again["code"])
        == (403, "OUTSIDE_WORKSPACE", 401, "NO_SESSION"),
        remove_status=resp.status_code,
        first_status=first["status"],
        first_code=first["code"] or "",
        again_status=again["status"],
        again_code=again["code"] or "",
    )


def _migrate_legacy(
    ctx: Ctx,
    env: Mapping[str, str],
    platform: str,
    users: Mapping[str, str],
    owner_key: str,
    owner_engine: sa.Engine,
) -> dict:
    """A team on the shared service tenant (a document and an annotation) migrates into its own tenant."""
    from agents_memory.memory import ragflow_migrate as mig

    owner = users["owner"]
    team = _team_id(owner, f"acc-{ctx.nonce}-tenancy-legacy")
    ctx.registry.add_team(team)
    with owner_engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.teams(tenant, display_name, created_by)"
                " VALUES (:t, :n, :o)"
            ),
            {"t": team, "n": f"acc legacy {ctx.nonce}", "o": owner},
        )
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.memberships(tenant, user_id, role, created_by)"
                " VALUES (:t, :o, 'owner', :o)"
            ),
            {"t": team, "o": owner},
        )
    tenants = cleanup.tenants_from_env(
        owner_engine, env
    )  # the migration runs over the owner DSN (decision 16)
    svc = cleanup.index_from_env(env)
    svc.attach_bindings(tenants.store)
    svc.attach_tenants(tenants)
    legacy = svc._create_dataset(svc._dataset_name(team))
    tenants.store.bind_dataset(
        team, legacy
    )  # bound, so the sweep deletes it even if the upload fails
    up = svc.upload_document(
        legacy,
        f"acc-{ctx.nonce}-legacy.txt",
        b"Legacy acceptance note: the assay readers are blinded to the dose group.",
    )
    if not up:
        raise personas.SetupFailed("legacy upload failed")
    source = up["document_id"]
    ctx.registry.add_document(legacy, source)
    with owner_engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO agents_memory.document_annotations(annotation_id, tenant, author_user_id, dataset_id,"
                " document_id, body, visibility) VALUES (:id, :t, :o, :d, :doc, 'acceptance legacy note', 'team')"
            ),
            {"id": str(uuid.uuid4()), "t": team, "o": owner, "d": legacy, "doc": source},
        )
    mctx = mig.MigrateCtx(tenants.store, svc, tenants, parse_timeout_s=PARSE_TIMEOUT_S)
    result = mig.migrate_scope(mctx, team, apply=True, settle_s=1.0)
    with owner_engine.connect() as conn:
        ds, doc = conn.execute(
            sa.text(
                "SELECT dataset_id, document_id FROM agents_memory.document_annotations"
                " WHERE tenant = :t"
            ),
            {"t": team},
        ).one()
    listed = surfaces.rpc(
        ctx, platform, owner_key, "list_annotations", {"workspace_id": team, "document_id": doc}
    )
    notes = listed["body"].get("annotations") or []
    purged = mig.purge_legacy(mctx, team, apply=True) if result.get("status") == "active" else {}
    check(
        ctx,
        "tenancy.migrate_legacy",
        result.get("status") == "active"
        and ds == result.get("dataset_id")
        and ds != legacy
        and doc != source
        and len(notes) == 1
        and purged.get("action") == "deleted",
        status=result.get("status") or "",
        error=result.get("error") or "",
        copied=(result.get("pass1") or {}).get("copied", 0)
        + (result.get("pass2") or {}).get("copied", 0),
        annotations=len(notes),
        purge=purged.get("action") or "",
    )
    return {"legacy_team_id": team}


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    platform, gw = urls["platform"], urls["gateway"]
    owner_engine = cleanup.owner_engine(env)
    kit.assert_loopback_qa(env["AGENTS_MEMORY_DSN"], "AGENTS_MEMORY_DSN")
    try:
        keys, users, team_a, team_b = _setup(ctx, env, platform)
        a_kb = _provision(ctx, platform, keys["owner"], owner_engine, team_a)
        b_kb = (
            surfaces.rpc(
                ctx, platform, keys["owner"], "list_documents", {"workspace_id": team_b, "limit": 1}
            )["body"].get("dataset_id")
            or ""
        )
        if not a_kb or not b_kb:
            raise personas.SetupFailed("a team has no dataset")
        jar_a = _enter(ctx, gw, keys["member"], team_a)
        jar_b = _enter(ctx, gw, keys["removed"], team_a)
        _cross_tenant(ctx, gw, jar_a, a_kb, b_kb)
        _denied_and_families(ctx, gw, jar_a)
        _migrating_503(ctx, gw, jar_a, owner_engine, team_a, a_kb)
        _removal(ctx, platform, gw, keys["owner"], team_a, users["removed"], jar_b)
        facts = _migrate_legacy(ctx, env, platform, users, keys["owner"], owner_engine)
        return {"team_a": team_a, "team_b": team_b, **facts}
    finally:
        owner_engine.dispose()
