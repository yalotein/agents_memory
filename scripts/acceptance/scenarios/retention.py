"""Retention scenario: memories, documents, annotations and projections (FEAT-08, TEST-08, CRIT-05, FEAT-09).

Setup mints fresh keys for ``owner`` and ``member`` and creates a team (its own
``Idempotency-Key``) with ``member`` in it. Documents are uploaded and never parsed,
so they cost no embedding. A native RAGFlow delete runs only when
:func:`native_delete_allowed` holds. In-process enforcement runs only for this
registry team through ``enforce_team_retention`` and its ``reference_time`` seam;
the all-teams ``retention_job`` is never run. Check ids are ``retention.<row>``;
facts are statuses, codes and counts.
"""

from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from scripts.acceptance import cleanup, kit, personas, surfaces
from scripts.acceptance.kit import Ctx, Registry, check
from scripts.acceptance.scenarios.documents import _upload

REQUIRES = ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL")
PROJECTION_DEADLINE_S = 60
RUN_COUNTS = ("dry_run", "memories", "documents", "annotations_purged", "failures")


def native_delete_allowed(
    registry: Registry, bound_dataset_id: str, dataset_id: str, document_id: str
) -> bool:
    """A native delete touches only a document this run registered in the team's bound documents dataset."""
    return (
        bool(bound_dataset_id)
        and dataset_id == bound_dataset_id
        and (dataset_id, document_id) in registry.documents()
    )


def _setup(ctx: Ctx, env: Mapping[str, str], platform: str) -> tuple[dict[str, str], str, str]:
    users = {label: f"acc.{ctx.nonce}.{label}" for label in ("owner", "member")}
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
                "acc-ret",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    idem, owner, name = f"acc-{ctx.nonce}-retention", users["owner"], f"acc ret {ctx.nonce}"
    team = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team)
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": name},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    personas.add_member(ctx, platform, team, keys["owner"], users["member"], keys["member"])
    return keys, team, name


def _store(env: Mapping[str, str]) -> tuple[sa.Engine, Any]:
    """Owner-DSN engine and a bound RAGFlow index, as ``retention_job`` builds them: under RLS
    (0019) the app role sees no team rows without a member context (decision 16)."""
    from agents_memory.memory import db
    from agents_memory.memory._dsn import to_sqlalchemy_url
    from agents_memory.memory.ragflow_index import RagflowIndex
    from agents_memory.memory.repo import MemoryRepo

    kit.assert_loopback_qa(env["AGENTS_MEMORY_MIGRATE_DSN"], "AGENTS_MEMORY_MIGRATE_DSN")
    engine = db.create_engine(to_sqlalchemy_url(env["AGENTS_MEMORY_MIGRATE_DSN"]))
    index = RagflowIndex(api_key=env["RAGFLOW_API_KEY"], base_url=env["RAGFLOW_BASE_URL"])
    index.attach_bindings(MemoryRepo(engine))
    index.attach_tenants(
        cleanup.tenants_from_env(engine, env)
    )  # documents live in the team's tenant
    return engine, index


def _count(engine: sa.Engine, sql: str, **params: Any) -> int:
    with engine.connect() as conn:
        return int(conn.execute(sa.text(sql), params).scalar_one())


def _bound(engine: sa.Engine, team: str) -> dict[str, str]:
    from agents_memory.memory import scope_datasets

    with engine.connect() as conn:
        return scope_datasets.bound_datasets(conn, team)


def _has_projection(index: Any, dataset_id: str | None, event_id: str) -> bool:
    if not dataset_id:
        return False
    body = index._client.get(
        f"/datasets/{dataset_id}/documents", params={"name": f"{event_id}.txt"}
    ).json()
    return body.get("code") == 0 and bool((body.get("data") or {}).get("docs"))


def _wait_projection(engine: sa.Engine, index: Any, team: str, event_id: str) -> bool:
    deadline = time.monotonic() + PROJECTION_DEADLINE_S
    while time.monotonic() < deadline:
        if _has_projection(index, _bound(engine, team).get("memory"), event_id):
            return True
        time.sleep(2)
    return False


def _parsed(index: Any, team: str) -> int:
    corpus = index.list_corpus_documents(team) or {"documents": []}
    return sum(d["run"] == "DONE" for d in corpus["documents"])


def _annotate(ctx: Ctx, platform: str, key: str, team: str, doc_id: str) -> dict:
    return surfaces.rpc(
        ctx,
        platform,
        key,
        "create_annotation",
        {"document_id": doc_id, "body": "acceptance retention note", "workspace_id": team},
    )


def _blob(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _put_policy(ctx: Ctx, platform: str, key: str, team: str, doc_days: int | None) -> int:
    resp = kit.http(
        ctx,
        "PUT",
        f"{platform}/am/v1/teams/{team}/retention",
        bearer=key,
        json={"retention_days": 1, "document_retention_days": doc_days},
    )
    return resp.status_code


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    platform = urls["platform"]
    keys, team, name = _setup(ctx, env, platform)
    owner, member = keys["owner"], keys["member"]
    engine, index = _store(env)
    try:
        return _scenario(ctx, env, platform, owner, member, team, name, engine, index)
    finally:
        engine.dispose()


def _scenario(
    ctx: Ctx,
    env: Mapping[str, str],
    platform: str,
    owner: str,
    member: str,
    team: str,
    name: str,
    engine: sa.Engine,
    index: Any,
) -> dict:
    from agents_memory.memory import retention, retention_documents

    ann_sql = "SELECT count(*) FROM agents_memory.document_annotations WHERE tenant = :t AND document_id = ANY(:d)"
    # 1. note M, documents A and C (unparsed), one team annotation on each
    noted = surfaces.rpc(
        ctx,
        platform,
        owner,
        "remember",
        {"text": f"Retention note {ctx.nonce}: expires after a day.", "workspace_id": team},
    )
    event_id = personas._ok("remember", noted, 200)["event_id"]
    a = _upload(
        ctx, platform, owner, f"acc-{ctx.nonce}-ret-a.txt", _blob("Retention document A."), team
    )
    c = _upload(
        ctx, platform, owner, f"acc-{ctx.nonce}-ret-c.txt", _blob("Retention document C."), team
    )
    made = [_annotate(ctx, platform, owner, team, d) for d in (a, c)]
    check(
        ctx,
        "retention.owner.seed",
        all(m["status"] == 200 and m["code"] is None for m in made),
        annotations=sum(m["code"] is None for m in made),
    )
    check(ctx, "retention.projection.present", _wait_projection(engine, index, team, event_id))
    docs = index.for_scope(
        team, write=True
    )  # the team tenant's view; memory datasets stay on the service key
    parsed = _parsed(docs, team)

    # 2. delete C natively, so its annotation is an orphan
    docs_ds = _bound(engine, team).get("documents", "")
    c_ds = next((ds for ds, doc in ctx.registry.documents() if doc == c), "")
    allowed = native_delete_allowed(ctx.registry, docs_ds, c_ds, c)
    deleted = allowed and docs.delete_corpus_document(c_ds, c)
    check(
        ctx,
        "retention.ragflow.delete_c",
        bool(deleted) and docs.document_exists(docs_ds, c) is False,
        allowed=allowed,
    )

    # 3. a memory-only policy keeps documents (FEAT-08); the CLI dry run agrees (TEST-08)
    put = _put_policy(ctx, platform, owner, team, None)
    resp = kit.http(
        ctx, "POST", f"{platform}/am/v1/teams/{team}/retention/runs", bearer=owner, json={}
    )
    dry = surfaces.from_response(resp)
    counts = {k: dry["body"].get(k) for k in RUN_COUNTS}
    check(
        ctx,
        "retention.http.dry_run",
        put == 200
        and dry["status"] == 200
        and counts["dry_run"] is True
        and counts["documents"] == 0,
        status=dry["status"],
        documents=counts["documents"] or 0,
    )
    cli = surfaces.cli(
        ctx,
        env,
        platform,
        owner,
        "--profile",
        "default",
        "teams",
        "retention",
        "run",
        team,
        "--dry-run",
    )
    check(
        ctx,
        "retention.cli.dry_run",
        cli["exit"] == 0 and {k: cli["body"].get(k) for k in RUN_COUNTS} == counts,
        exit=cli["exit"],
        code=cli["code"] or "",
    )

    # 4. enforce two days ahead: M and its projection go, A stays, C's orphan annotation goes (FEAT-09)
    later = datetime.now(UTC) + timedelta(days=2)
    summary = retention.enforce_team_retention(
        engine,
        index,
        team=team,
        actor=f"acc.{ctx.nonce}.owner",
        dry_run=False,
        reference_time=later,
    )
    m_left = _count(
        engine,
        "SELECT count(*) FROM agents_memory.memories WHERE tenant = :t AND event_id = :e",
        t=team,
        e=event_id,
    )
    c_ann = _count(engine, ann_sql, t=team, d=[c])
    projected = _has_projection(index, _bound(engine, team).get("memory"), event_id)
    a_listed = docs.document_exists(docs_ds, a) is True
    check(
        ctx,
        "retention.enforce.memories",
        m_left == 0 and c_ann == 0 and not projected and a_listed and summary["failures"] == 0,
        memories=m_left,
        orphan_annotations=c_ann,
        projection=projected,
        a_listed=a_listed,
        failures=summary["failures"],
    )

    # 5. opt documents in; A and B are deleted from RAGFlow with their annotations
    put = _put_policy(ctx, platform, owner, team, 1)
    b = _upload(
        ctx, platform, owner, f"acc-{ctx.nonce}-ret-b.txt", _blob("Retention document B."), team
    )
    noted_b = _annotate(ctx, platform, owner, team, b)
    parsed = max(parsed, _parsed(docs, team))
    summary = retention.enforce_team_retention(
        engine,
        index,
        team=team,
        actor=f"acc.{ctx.nonce}.owner",
        dry_run=False,
        reference_time=later,
    )
    gone = [docs.document_exists(docs_ds, d) is False for d in (a, b)]
    left = _count(engine, ann_sql, t=team, d=[a, b])
    check(
        ctx,
        "retention.enforce.documents",
        put == 200
        and noted_b["code"] is None
        and all(gone)
        and left == 0
        and summary["documents"] == 2
        and summary["failures"] == 0,  # corpus_purged is internal since P13-1
        documents=summary["documents"],
        failures=summary["failures"],
        annotations=left,
    )

    # 6. annotating the deleted A is NOT_FOUND on the document (CRIT-05)
    missing = _annotate(ctx, platform, member, team, a)
    obj = ((missing["body"].get("error") or {}).get("details") or {}).get("object")
    check(
        ctx,
        "retention.member.annotate_deleted",
        missing["code"] == "NOT_FOUND" and obj == "document",
        status=missing["status"],
        code=missing["code"] or "",
    )

    # 7. delete the team, then purge it: both bound datasets and their bindings go
    resp = kit.http(
        ctx, "DELETE", f"{platform}/am/v1/teams/{team}", bearer=owner, json={"confirm_name": name}
    )
    purged = retention_documents.purge_archived_team(
        engine, index, team=team, complete_listing=True, failures=0, dry_run=False
    )
    bindings = _count(
        engine, "SELECT count(*) FROM agents_memory.scope_datasets WHERE scope_id = :t", t=team
    )
    check(
        ctx,
        "retention.team.purged",
        resp.status_code == 204 and purged["datasets_deleted"] == 2 and bindings == 0,
        status=resp.status_code,
        datasets_deleted=purged["datasets_deleted"],
        bindings=bindings,
    )
    return {"team_id": team, "documents_parsed": parsed}
