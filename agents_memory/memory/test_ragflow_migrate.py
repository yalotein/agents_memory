"""P10-9: resumable two-pass document migration on the real QA Postgres (rolled back).

RAGFlow is faked by two recording ``FakeHttpClient``s that keep datasets and documents in
memory: the service tenant (legacy dataset) and the workspace tenant (native dataset).
"""

from __future__ import annotations

import re
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from _ragflow_test_fake import FakeHttpClient, FakeResponse
from _repo_test_support import owner_seed, requires_db

from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.ragflow_migrate import (
    MigrateCtx,
    _target_dataset,
    migrate_scope,
    purge_legacy,
    rollback_scope,
)
from agents_memory.memory.test_ragflow_tenants import _make, _seed

# The migration commands run over the owner DSN (decision 16), so the rolled-back conn is the owner too.
pytestmark = [requires_db, pytest.mark.usefixtures("conn_as_owner")]
SCOPE = "team_m"


class Rag(FakeHttpClient):
    """One RAGFlow tenant: datasets -> {id: doc}; ``running`` names never finish parsing."""

    def __init__(self, token: str, prefix: str) -> None:
        super().__init__(token=token)
        self.prefix, self.n = prefix, 0
        self.datasets: dict[str, dict] = {}
        self.docs: dict[str, dict[str, dict]] = {}
        self.objects: dict[str, list] = {
            "/agents": [],
            "/memories": [],
            "/files": [],
            "/chats": [],
            "/searches": [],
        }
        self.running: set[str] = set()

    def add_dataset(self, ds: str, name: str = "x", **extra) -> None:
        self.datasets[ds] = {"id": ds, "name": name, "chunk_method": "naive", **extra}
        self.docs[ds] = {}

    def add_doc(self, ds: str, name: str, doc_id: str | None = None, **extra) -> str:
        self.n += 1
        doc_id = doc_id or f"{self.prefix}{self.n}"
        self.docs[ds][doc_id] = {
            "id": doc_id,
            "name": name,
            "size": len(name),
            "run": "DONE",
            "status": "1",
            "meta_fields": {},
            "_blob": name.encode(),
            **extra,
        }
        return doc_id

    def names(self, ds: str) -> list[str]:
        return sorted(d["name"] for d in self.docs[ds].values())

    def _dispatch(self, method: str, path: str, **kw) -> FakeResponse:
        self.calls.append((method, path, kw))
        hook = self._hooks.get((method, path))
        if hook:
            hook()
        ok = lambda data: FakeResponse({"code": 0, "data": data})
        params, body = kw.get("params") or {}, kw.get("json") or {}
        if path in self.objects:
            key = {
                "/agents": "canvas",
                "/memories": "memory_list",
                "/files": "files",
                "/chats": "chats",
                "/searches": "search_apps",
            }[path]
            return ok({key: self.objects[path], "total": len(self.objects[path])})
        if path == "/datasets":
            if method == "POST":
                ds = f"ds-native{'' if not self.datasets else len(self.datasets)}"
                self.add_dataset(ds, body["name"], parser_config=body.get("parser_config"))
                return ok({"id": ds})
            if method == "DELETE":
                for ds in body["ids"]:
                    self.datasets.pop(ds, None)
                return ok(True)
            rows = [
                d
                for d in self.datasets.values()
                if params.get("id") in (None, d["id"]) and params.get("name") in (None, d["name"])
            ]
            return ok(rows if params.get("page", 1) == 1 else [])
        m = re.fullmatch(r"/datasets/([^/]+)/documents(?:/([^/]+))?", path)
        ds, doc = m.groups()
        docs = self.docs[ds]
        if doc == "parse":
            for d in body["document_ids"]:
                docs[d]["run"] = "RUNNING" if docs[d]["name"] in self.running else "DONE"
            return ok({"success_count": len(body["document_ids"])})
        if doc and method == "GET":
            return FakeResponse(
                {}, content=docs[doc]["_blob"], headers={"content-type": "application/pdf"}
            )
        if doc and method == "PUT":
            docs[doc].update(body)
            return ok({"id": doc})
        if method == "POST":
            name, blob, _ = kw["files"]["file"]
            new = self.add_doc(ds, name, _blob=blob.read(), run="UNSTART")
            return ok([{"id": new, "name": name, "run": "UNSTART"}])
        if method == "DELETE":
            for d in body["ids"]:
                docs.pop(d, None)
            return ok(True)
        rows = [
            {k: v for k, v in d.items() if k != "_blob"}
            for d in docs.values()
            if params.get("id") in (None, d["id"])
        ]
        return ok({"docs": rows if params.get("page", 1) == 1 else [], "total": len(rows)})


@pytest.fixture
def mig(repo, conn):
    tenants = _make(repo)
    _seed(tenants, conn, SCOPE, "ready", token=True)
    svc, native = Rag("svc", "doc-"), Rag("ragflow-tok", "n-")
    svc.add_dataset("ds-legacy", f"agent-memory::{SCOPE}", parser_config={"chunk_token_num": 128})
    index = RagflowIndex("svc", "http://rf")
    index._client = svc
    index.attach_bindings(repo)
    index.attach_tenants(tenants)
    index._client_for_token = lambda token: native
    repo.bind_dataset(SCOPE, "ds-legacy")
    ctx = MigrateCtx(repo, index, tenants, sleep=lambda s: None)
    ns = SimpleNamespace(ctx=ctx, repo=repo, conn=conn, svc=svc, native=native, tenants=tenants)
    ns.legacy_docs = lambda names: [svc.add_doc("ds-legacy", n) for n in names]
    ns.projection = lambda: svc.add_doc(
        "ds-legacy",
        f"{(e := str(uuid.uuid4()))}.txt",
        meta_fields={"event_id": e, "wedge_tenant": SCOPE},
    )
    ns.tenant_uploads = lambda: sorted(
        kw["files"]["file"][0]
        for m, p, kw in native.calls
        if m == "POST" and p.endswith("/documents")
    )
    ns.status = lambda: tenants.status_of(SCOPE).status
    ns.items = lambda kind="document": dict(
        conn.execute(
            sa.text(
                "SELECT source_id, status FROM agents_memory.ragflow_migration_items WHERE scope_id = :s AND kind = :k"
            ),
            {"s": SCOPE, "k": kind},
        ).all()
    )
    ns.native_id = lambda name: next(
        d["id"] for d in native.docs["ds-native"].values() if d["name"] == name
    )
    return ns


@owner_seed
def _annotate(conn, ds: str, doc: str) -> str:
    aid = str(uuid.uuid4())
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.document_annotations (annotation_id, tenant, author_user_id, dataset_id,"
            " document_id, quote, visibility) VALUES (:a, :t, 'u_a', :ds, :doc, 'q', 'team')"
        ),
        {"a": aid, "t": SCOPE, "ds": ds, "doc": doc},
    )
    return aid


@owner_seed
def _annotation(conn, aid: str) -> tuple:
    return tuple(
        conn.execute(
            sa.text(
                "SELECT dataset_id, document_id FROM agents_memory.document_annotations WHERE annotation_id = :a"
            ),
            {"a": aid},
        ).one()
    )


def _writes(fake: FakeHttpClient) -> list:
    return [c for c in fake.calls if c[0] != "GET"]


def test_dry_run_writes_nothing(mig):
    mig.legacy_docs(["a.pdf", "b.pdf"])
    mig.projection()
    admin_calls = len(mig.tenants.log)
    out = migrate_scope(mig.ctx, SCOPE, apply=False)
    assert out["plan"]["documents"] == 2 and out["plan"]["projections_skipped"] == 1
    assert out["plan"]["bytes"] == len("a.pdf") + len("b.pdf")
    assert mig.items() == {} and mig.items("dataset") == {}
    assert _writes(mig.svc) == [] and mig.native.calls == [] and len(mig.tenants.log) == admin_calls
    assert mig.status() == "ready"


def test_two_pass_cutover(mig):
    mig.legacy_docs(["a.pdf", "b.pdf"])
    mig.projection()
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert out["status"] == "active" and mig.repo.bound_dataset_id(SCOPE) == "ds-native"
    assert mig.tenant_uploads() == ["a.pdf", "b.pdf"]
    assert out["pass1"]["copied"] == 2 and out["pass2"] == {
        "copied": 0,
        "skipped": 0,
        "failed": 0,
        "deleted": 0,
    }
    assert sorted(mig.items().values()) == ["copied", "copied"] and mig.items("dataset") == {
        "ds-legacy": "copied"
    }


def test_user_file_named_like_a_projection_is_copied_and_survives_purge(mig):
    user = f"{uuid.uuid4()}.txt"  # no projection meta_fields: a real user file
    mig.legacy_docs([user])
    mig.projection()
    assert migrate_scope(mig.ctx, SCOPE, apply=False)["plan"]["projections_skipped"] == 1
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert out["status"] == "active" and mig.tenant_uploads() == [user]
    assert purge_legacy(mig.ctx, SCOPE, apply=True)["action"] == "deleted"
    assert mig.native.names("ds-native") == [user]


def test_pass2_applies_source_deletions(mig):
    a, _ = mig.legacy_docs(["a.pdf", "b.pdf"])
    mig.ctx.sleep = lambda s: mig.svc.docs["ds-legacy"].pop(a)
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert out["status"] == "active" and out["pass2"]["deleted"] == 1
    assert mig.native.names("ds-native") == ["b.pdf"] and mig.items()[a] == "deleted"


def test_settle_wait_before_pass2(mig):
    mig.legacy_docs(["a.pdf"])
    waited = []

    def settle(s):
        waited.append(s)
        assert mig.status() == "migrating"  # the write freeze is on before the wait
        mig.svc.add_doc("ds-legacy", "late.pdf")

    mig.ctx.sleep = settle
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=7)
    assert waited == [7] and out["pass2"]["copied"] == 1
    assert mig.native.names("ds-native") == ["a.pdf", "late.pdf"] and out["status"] == "active"


def test_meta_fields_and_enabled_copied(mig):
    mig.svc.add_doc(
        "ds-legacy",
        "a.pdf",
        meta_fields={"k": "v"},
        status="0",
        parser_config={"chunk_token_num": 64},
    )
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    puts = [kw["json"] for m, p, kw in mig.native.calls if m == "PUT"]
    assert puts == [
        {"meta_fields": {"k": "v"}, "enabled": 0, "parser_config": {"chunk_token_num": 64}}
    ]


def test_tag_kb_ids_remapped_or_dropped(mig, conn):
    mig.svc.datasets["ds-legacy"]["parser_config"] = {
        "chunk_token_num": 128,
        "tag_kb_ids": ["ds-tag1", "ds-tag2"],
    }
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_migration_items (scope_id, kind, source_id, target_id,"
            " status) VALUES (:s, 'dataset', 'ds-tag1', 'ds-tag1n', 'copied')"
        ),
        {"s": SCOPE},
    )
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    body = next(kw["json"] for m, p, kw in mig.native.calls if (m, p) == ("POST", "/datasets"))
    assert body["parser_config"] == {"chunk_token_num": 128, "tag_kb_ids": ["ds-tag1n"]}
    mig.svc.datasets["ds-legacy"]["parser_config"] = {"tag_kb_ids": ["ds-gone"]}
    conn.execute(
        sa.text("DELETE FROM agents_memory.ragflow_migration_items WHERE source_id = 'ds-legacy'")
    )
    mig.native.datasets.clear()
    _target_dataset(mig.ctx, SCOPE, "ds-legacy")
    body = [kw["json"] for m, p, kw in mig.native.calls if (m, p) == ("POST", "/datasets")][-1]
    assert "parser_config" not in body


def test_annotations_remapped_in_cutover_transaction(mig, conn):
    a, _ = mig.legacy_docs(["a.pdf", "b.pdf"])
    aid = _annotate(conn, "ds-legacy", a)
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert _annotation(conn, aid) == ("ds-native", mig.native_id("a.pdf"))


def test_cas_refuses_changed_binding(mig, conn):
    a, _ = mig.legacy_docs(["a.pdf", "b.pdf"])
    aid = _annotate(conn, "ds-legacy", a)
    mig.ctx.sleep = lambda s: conn.execute(
        sa.text(
            "UPDATE agents_memory.scope_datasets SET dataset_id = 'ds-other' WHERE scope_id = :s"
        ),
        {"s": SCOPE},
    )
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert (
        out["status"] == "migrating"
        and out["error"] == "binding_changed"
        and mig.status() == "migrating"
    )
    assert (
        _annotation(conn, aid) == ("ds-legacy", a)
        and mig.repo.bound_dataset_id(SCOPE) == "ds-other"
    )


def test_failed_parse_refuses_cutover_and_resumes(mig):
    _, b = mig.legacy_docs(["a.pdf", "b.pdf"])
    mig.native.running.add("b.pdf")
    mig.ctx.parse_timeout_s = 0
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert (
        out["status"] == "migrating"
        and out["error"] == "items_failed"
        and mig.items()[b] == "failed"
    )
    assert mig.repo.bound_dataset_id(SCOPE) == "ds-legacy"
    mig.native.running.clear()
    mig.native.calls.clear()
    out = migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert out["status"] == "active" and mig.tenant_uploads() == ["b.pdf"] and "pass1" not in out
    assert mig.native.names("ds-native") == ["a.pdf", "b.pdf"]  # the half-done copy was replaced


def test_rollback_freezes_and_remaps_post_cutover_annotations(mig, conn):
    a, _ = mig.legacy_docs(["a.pdf", "b.pdf"])
    aid = _annotate(conn, "ds-legacy", a)
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    n = mig.native.add_doc("ds-native", "native.pdf")
    nid = _annotate(conn, "ds-native", n)
    seen = []
    mig.ctx.sleep = lambda s: seen.append(mig.status())
    out = rollback_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert seen == ["migrating"] and out["status"] == "ready" and mig.status() == "ready"
    assert out["copied_back"] == 1 and mig.svc.names("ds-legacy") == [
        "a.pdf",
        "b.pdf",
        "native.pdf",
    ]
    copy_id = next(d["id"] for d in mig.svc.docs["ds-legacy"].values() if d["name"] == "native.pdf")
    assert mig.repo.bound_dataset_id(SCOPE) == "ds-legacy"
    assert _annotation(conn, aid) == ("ds-legacy", a) and _annotation(conn, nid) == (
        "ds-legacy",
        copy_id,
    )
    mig.native.calls.clear()
    out = migrate_scope(
        mig.ctx, SCOPE, apply=True, settle_s=0
    )  # a second migrate ends active again
    assert (
        out["status"] == "active"
        and mig.tenant_uploads() == []
        and mig.native.names("ds-native") == ["a.pdf", "b.pdf", "native.pdf"]
    )
    assert _annotation(conn, nid) == ("ds-native", n) and _annotation(conn, aid) == (
        "ds-native",
        mig.native_id("a.pdf"),
    )


def test_rollback_lists_stranded_native_objects(mig):
    mig.legacy_docs(["a.pdf"])
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    mig.native.objects["/agents"].append({"id": "ag-1", "title": "Agent"})
    mig.native.objects["/files"] += [
        {"id": "f-1", "name": "notes"},
        {"id": "f-kb", "name": ".knowledgebase"},
    ]
    mig.native.add_dataset("ds-extra", "extra")
    mig.native.calls.clear()
    dry = rollback_scope(mig.ctx, SCOPE, apply=False)
    assert mig.status() == "active" and _writes(mig.native) == [] and _writes(mig.svc) == []
    out = rollback_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    want = [
        {"kind": "agent", "id": "ag-1", "name": "Agent"},
        {"kind": "file", "id": "f-1", "name": "notes"},
        {"kind": "dataset", "id": "ds-extra", "name": "extra"},
    ]
    assert dry["stranded"] == want and out["stranded"] == want
    assert [c for c in mig.native.calls if c[0] == "DELETE"] == []


def test_purge_legacy_requires_active_and_clean_items(mig, conn):
    mig.legacy_docs(["a.pdf"])
    assert purge_legacy(mig.ctx, SCOPE, apply=True)["action"] == "refused"  # still ready
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_migration_items (scope_id, kind, source_id, status)"
            " VALUES (:s, 'document', 'doc-x', 'failed')"
        ),
        {"s": SCOPE},
    )
    assert purge_legacy(mig.ctx, SCOPE, apply=True) == {
        "scope_id": SCOPE,
        "legacy_dataset_id": "ds-legacy",
        "action": "refused",
        "reason": "items_not_done",
    }
    conn.execute(
        sa.text(
            "UPDATE agents_memory.ragflow_migration_items SET status = 'deleted' WHERE source_id = 'doc-x'"
        )
    )
    assert purge_legacy(mig.ctx, SCOPE, apply=False)["action"] == "would_delete"
    assert "ds-legacy" in mig.svc.datasets
    assert (
        purge_legacy(mig.ctx, SCOPE, apply=True)["action"] == "deleted"
        and "ds-legacy" not in mig.svc.datasets
    )
    assert purge_legacy(mig.ctx, SCOPE, apply=True)["action"] == "already_purged"


def test_failed_rollback_resumes_instead_of_flipping_ready(mig):
    mig.legacy_docs(["a.pdf"])
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    mig.native.add_doc("ds-native", "native.pdf")
    mig.svc.running.add("native.pdf")
    mig.ctx.parse_timeout_s = 0
    out = rollback_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert out["error"] == "items_failed" and mig.status() == "migrating"
    assert mig.repo.bound_dataset_id(SCOPE) == "ds-native"  # cutover not reversed yet
    mig.svc.running.clear()
    out = rollback_scope(mig.ctx, SCOPE, apply=True, settle_s=0)  # the re-run finishes the rollback
    assert out["status"] == "ready" and out["copied_back"] == 1 and mig.status() == "ready"
    assert mig.repo.bound_dataset_id(SCOPE) == "ds-legacy" and "native.pdf" in mig.svc.names(
        "ds-legacy"
    )


def test_rollback_refused_after_purge(mig):
    mig.legacy_docs(["a.pdf"])
    migrate_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert purge_legacy(mig.ctx, SCOPE, apply=True)["action"] == "deleted"
    mig.native.calls.clear()
    out = rollback_scope(mig.ctx, SCOPE, apply=True, settle_s=0)
    assert (
        out["error"] == "legacy_purged" and mig.status() == "active" and _writes(mig.native) == []
    )
    assert mig.repo.bound_dataset_id(SCOPE) == "ds-native"
