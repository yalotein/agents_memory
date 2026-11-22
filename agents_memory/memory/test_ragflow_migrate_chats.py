"""P10-10: chats, searches and history export on the real QA Postgres (rolled back).

RAGFlow is faked per token by a recording ``FakeHttpClient`` that keeps chats, sessions,
searches and Files in memory: the service tenant (legacy objects), the team tenant and each
member's personal tenant.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from _ragflow_test_fake import FakeHttpClient, FakeResponse
from _repo_test_support import requires_db

from agents_memory.memory.ragflow_index import RagflowIndex
from agents_memory.memory.ragflow_migrate import MigrateCtx
from agents_memory.memory.ragflow_migrate_chats import migrate_chats
from agents_memory.memory.ragflow_tenants import tenant_email
from agents_memory.memory.test_ragflow_tenants import SALT, _make
from agents_memory.platform.gateway.ownership import (
    chat_owner_marker,
    workspace_owner_marker,
)

# migrate_chats runs over the owner DSN (decision 16), so the rolled-back conn is the owner too.
pytestmark = [requires_db, pytest.mark.usefixtures("conn_as_owner")]
TEAM = "team_" + "c" * 32
FOLDER = "Chat history (migrated) 聊天记录（已迁移）"


class Rag(FakeHttpClient):
    """One RAGFlow tenant's chats, sessions, searches and Files."""

    def __init__(self, token: str) -> None:
        super().__init__(token=token)
        self.chats: dict[str, dict] = {}
        self.sessions: dict[str, list] = {}
        self.searches: dict[str, dict] = {}
        self.files: list[dict] = []
        self.n = 0

    def _id(self, kind: str) -> str:
        self.n += 1
        return f"{self.token}-{kind}{self.n}"

    def _dispatch(self, method: str, path: str, **kw) -> FakeResponse:
        self.calls.append((method, path, kw))
        ok = lambda data: FakeResponse({"code": 0, "data": data})
        params, body = kw.get("params") or {}, kw.get("json") or {}
        first = params.get("page", 1) == 1
        if path == "/chats" and method == "POST":
            cid = self._id("chat")
            self.chats[cid] = {**body, "id": cid}
            return ok(self.chats[cid])
        if path == "/chats":
            rows = [c for c in self.chats.values() if params.get("name") in (None, c["name"])]
            return ok({"chats": rows if first else [], "total": len(rows)})
        if m := re.fullmatch(r"/chats/([^/]+)/sessions", path):
            return ok(self.sessions.get(m.group(1), []) if first else [])
        if path == "/searches" and method == "POST":
            sid = self._id("search")
            self.searches[sid] = {**body, "id": sid}
            return ok({"search_id": sid})
        if path == "/searches":
            rows = [
                {k: v for k, v in s.items() if k != "search_config"} for s in self.searches.values()
            ]
            return ok({"search_apps": rows if first else [], "total": len(rows)})
        if m := re.fullmatch(r"/searches/([^/]+)", path):
            return ok(self.searches[m.group(1)])
        if path == "/files" and method == "POST":
            name, blob, _ = kw["files"]["file"]
            fid = self._id("file")
            self.files.append({"id": fid, "name": name, "text": blob.read().decode()})
            return ok([{"id": fid, "name": name.rsplit("/", 1)[-1]}])
        raise AssertionError(f"unexpected {method} {path}")


def _tenant(t, conn, scope: str, status: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_tenants (scope_id, ragflow_email, ragflow_user_id, token_sealed, status)"
            " VALUES (:s, :e, :u, :t, :st)"
        ),
        {
            "s": scope,
            "e": tenant_email(scope, SALT),
            "u": f"rf-{scope}",
            "st": status,
            "t": t.vault.seal(scope, f"tok-{scope}"),
        },
    )


@pytest.fixture
def mig(repo, conn):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.teams (tenant, display_name, created_by) VALUES (:t, 'M', 'u_member')"
        ),
        {"t": TEAM},
    )
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.memberships (tenant, user_id, role, created_by)"
            " VALUES (:t, 'u_member', 'owner', 'u_member')"
        ),
        {"t": TEAM},
    )
    tenants = _make(repo)
    for scope in (TEAM, "u_member", "u_removed"):
        _tenant(tenants, conn, scope, "active")
    svc = Rag("svc")
    fakes = {f"tok-{s}": Rag(s) for s in (TEAM, "u_member", "u_removed")}
    index = RagflowIndex("svc", "http://rf")
    index._client = svc
    index._client_for_token = lambda token: fakes[token]
    ctx = MigrateCtx(repo, index, tenants, sleep=lambda s: None)
    ns = SimpleNamespace(ctx=ctx, conn=conn, svc=svc, team=fakes[f"tok-{TEAM}"], fakes=fakes)
    ns.files_uploaded_for = lambda user: fakes[f"tok-{user}"].files
    ns.recreated_chats = lambda: [
        c.get("description", "") for c in fakes[f"tok-{TEAM}"].chats.values()
    ]

    def chat(cid: str, owner: str | None, datasets=("ds-legacy",), name: str = "Ask") -> None:
        marker = chat_owner_marker(owner) if owner else ""
        suffix = f"~am{marker[len('[agents-memory-owner:') :][:16]}" if owner else ""
        svc.chats[cid] = {
            "id": cid,
            "name": f"{name}{suffix}",
            "description": f"{marker}\n{cid}",
            "dataset_ids": list(datasets),
            "llm_id": "svc-llm",
            "tenant_llm_id": 7,
            "prompt_config": {"system": "s"},
            "tenant_id": "svc",
            "kb_names": ["x"],
        }
        svc.sessions[cid] = [
            {
                "id": f"s-{cid}",
                "name": "First",
                "messages": [
                    {"role": "user", "content": f"question in {cid}"},
                    {"role": "assistant", "content": "answer"},
                ],
            }
        ]

    ns.chat = chat
    return ns


def _posts(fake: Rag) -> list:
    return [c for c in fake.calls if c[0] != "GET"]


def test_team_chat_recreated_with_marker(mig):
    mig.chat("chat-a", "u_member")
    dry = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=False)
    assert dry["chats"] == 1 and all(_posts(f) == [] for f in (mig.svc, *mig.fakes.values()))
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert out["chats"] == 1 and out["unattributed"] == 0
    (new,) = mig.team.chats.values()
    marker = chat_owner_marker("u_member")
    assert new["dataset_ids"] == ["ds-native"] and new["description"].startswith(marker)
    assert new["name"] == mig.svc.chats["chat-a"]["name"] and new["prompt_config"] == {
        "system": "s"
    }
    sent = next(kw["json"] for m, p, kw in mig.team.calls if (m, p) == ("POST", "/chats"))
    assert (
        not {"llm_id", "tenant_llm_id", "id", "tenant_id", "kb_names"} & sent.keys()
    )  # tenant default model


def test_personal_chat_loses_marker(mig):
    mig.chat("chat-p", "u_member", datasets=("ds-personal",))
    out = migrate_chats(mig.ctx, "u_member", "ds-personal", "ds-pnative", apply=True)
    (new,) = mig.fakes["tok-u_member"].chats.values()
    assert out["chats"] == 1 and new["name"] == "Ask" and new["description"] == "chat-p"
    assert new["dataset_ids"] == ["ds-pnative"]


def test_past_member_chat_not_exported(mig):
    mig.chat("chat-a", "u_member")
    mig.chat("chat-removed", "u_removed", name="Old")
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert (
        out["unattributed"] == 1
        and mig.files_uploaded_for("u_removed") == []
        and "chat-removed" not in " ".join(mig.recreated_chats())
    )
    assert out["chats"] == 1


def test_history_exported_to_current_member_only(mig):
    mig.chat("chat-a", "u_member")
    mig.chat("chat-removed", "u_removed")
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    (f,) = mig.files_uploaded_for("u_member")
    assert out["exported"] == 1 and f["name"].startswith(FOLDER + "/") and f["name"].endswith(".md")
    assert (
        "question in chat-a" in f["text"]
        and "answer" in f["text"]
        and "[agents-memory-owner:" not in f["text"]
    )
    assert mig.team.files == [] and mig.files_uploaded_for("u_removed") == []


def test_mixed_workspace_chat_skipped_with_reason(mig):
    mig.chat("chat-mixed", "u_member", datasets=("ds-legacy", "ds-other"))
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert out["skipped"] == [{"id": "chat-mixed", "reason": "spans_workspaces"}]
    assert mig.team.chats == {} and out["chats"] == 0


def test_inactive_personal_tenant_defers_export(mig, conn):
    mig.chat("chat-a", "u_member")
    conn.execute(
        sa.text(
            "UPDATE agents_memory.ragflow_tenants SET status = 'ready' WHERE scope_id = 'u_member'"
        )
    )
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert out["skipped"] == [{"id": "chat-a", "reason": "personal_tenant_not_active"}]
    assert out["chats"] == 1 and out["exported"] == 0 and mig.files_uploaded_for("u_member") == []
    conn.execute(
        sa.text(
            "UPDATE agents_memory.ragflow_tenants SET status = 'active' WHERE scope_id = 'u_member'"
        )
    )
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert out["chats"] == 0 and out["exported"] == 1 and out["skipped"] == []
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert out["exported"] == 0 and len(mig.files_uploaded_for("u_member")) == 1


def test_search_kb_and_doc_ids_remapped(mig, conn):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.ragflow_migration_items (scope_id, kind, source_id, target_id,"
            " status) VALUES (:s, 'document', 'doc-a', 'doc-a2', 'copied')"
        ),
        {"s": TEAM},
    )
    mig.svc.searches["se-1"] = {
        "id": "se-1",
        "name": "Find",
        "description": workspace_owner_marker("search", "u_member") + "\nd",
        "search_config": {"kb_ids": ["ds-legacy"], "doc_ids": ["doc-a"], "chat_id": "m"},
    }
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    (new,) = mig.team.searches.values()
    assert out["searches"] == 1 and new["description"] == mig.svc.searches["se-1"]["description"]
    assert new["search_config"] == {"kb_ids": ["ds-native"], "doc_ids": ["doc-a2"], "chat_id": ""}


def test_rerun_is_idempotent(mig):
    mig.chat("chat-a", "u_member")
    mig.svc.searches["se-1"] = {
        "id": "se-1",
        "name": "Find",
        "description": workspace_owner_marker("search", "u_member"),
        "search_config": {"kb_ids": ["ds-legacy"]},
    }
    first = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert (first["chats"], first["searches"], first["exported"]) == (1, 1, 1)
    out = migrate_chats(mig.ctx, TEAM, "ds-legacy", "ds-native", apply=True)
    assert (out["chats"], out["searches"], out["exported"]) == (0, 0, 0)
    assert (
        len(mig.team.chats) == 1
        and len(mig.team.searches) == 1
        and len(mig.files_uploaded_for("u_member")) == 1
    )
