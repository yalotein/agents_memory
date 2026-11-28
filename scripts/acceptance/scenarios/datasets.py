"""Datasets scenario (P11-10, ARCH-09): a named dataset next to the default of a team workspace.

Setup mints keys for ``owner``, ``member`` and ``outsider`` and creates a team (its own
``Idempotency-Key``) with ``member`` in it. The owner creates "Acceptance B" over ``/am/v1``;
the member uploads and parses one document into it and one into the default over remote MCP.
The limit step seeds ``::ds::`` rows through the owner DSN (registry kind ``dataset_row``,
never RAGFlow). The team and the personas are registered before they exist, so cleanup retires
their tenants (the named RAGFlow dataset goes with the team tenant) and sweeps every
``scope_datasets`` row by ``workspace_id``. Check ids are ``datasets.<row>``; facts are
statuses, codes and counts, never a token or a name.
"""

from __future__ import annotations

import base64
import secrets
import time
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
LABELS = ("owner", "member", "outsider")
NAME = "Acceptance B"
LIMIT = 20  # workspace_datasets.MAX_DATASETS_PER_WORKSPACE, the default included
PARSE_DEADLINE_S = 180
QUERY = "zebrafish cardiotoxicity assay exposure window"
_SD = "agents_memory.scope_datasets"


def _setup(
    ctx: Ctx, env: Mapping[str, str], platform: str
) -> tuple[dict[str, str], dict[str, str], str]:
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
                "acc-datasets",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    idem, owner = f"acc-{ctx.nonce}-datasets", users["owner"]
    team = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team)
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc datasets {ctx.nonce}"},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    personas.add_member(ctx, platform, team, keys["owner"], users["member"], keys["member"])
    return keys, users, team


def _create(ctx: Ctx, platform: str, owner: str, team: str) -> str:
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/workspaces/{team}/datasets",
        bearer=owner,
        json={"name": NAME},
    )
    made = surfaces.from_response(resp)
    named = made["body"].get("dataset_id") or ""
    check(
        ctx,
        "datasets.owner_create",
        made["status"] == 201 and bool(named) and made["body"].get("is_default") is False,
        status=made["status"],
        code=made["code"] or "",
    )
    if not named:
        raise personas.SetupFailed("create dataset failed")
    return named


def _upload_and_parse(
    ctx: Ctx, platform: str, key: str, team: str, named: str
) -> tuple[str, str, int]:
    """One document into the default and one into ``named``; returns (default id, named doc id, parsed)."""
    docs: dict[str, dict] = {}
    default = ""
    for label, selector in (("default", None), ("named", named)):
        text = f"{QUERY}: the {label} copy scores heart rate blind, starting at 72 hpf."
        args = {
            "filename": f"acc-{ctx.nonce}-{label}.txt",
            "workspace_id": team,
            "content_base64": base64.b64encode(text.encode()).decode(),
            **({"dataset_id": selector} if selector else {}),
        }
        up = personas._ok(
            f"upload {label}", surfaces.mcp_remote(ctx, platform, key, "upload_document", args), 200
        )
        doc = (up.get("document") or {}).get("document_id")
        if not doc or (selector and up.get("dataset_id") != selector):
            raise personas.SetupFailed(
                f"upload {label}: warnings={[w.get('code') for w in up.get('warnings', [])]}"
            )
        ctx.registry.add_document(up["dataset_id"], doc)
        default = default or up["dataset_id"]
        docs[label] = {
            "document_id": doc,
            "workspace_id": team,
            **({"dataset_id": selector} if selector else {}),
        }
        surfaces.mcp_remote(ctx, platform, key, "parse_document", docs[label])
    retried: set[str] = set()
    deadline = time.monotonic() + PARSE_DEADLINE_S
    while True:
        listed = surfaces.mcp_remote(ctx, platform, key, "list_documents", {"workspace_id": team})[
            "body"
        ]
        runs = {d["document_id"]: d.get("run") for d in listed.get("documents") or []}
        failed = {label for label, a in docs.items() if runs.get(a["document_id"]) == "FAIL"}
        done = sum(runs.get(a["document_id"]) == "DONE" for a in docs.values())
        if done == len(docs) or time.monotonic() > deadline or failed & retried:
            break
        for (
            label
        ) in failed:  # one re-parse each: the embedding provider drops a TLS read now and then
            retried.add(label)
            surfaces.mcp_remote(ctx, platform, key, "parse_document", docs[label])
        time.sleep(3)
    check(
        ctx,
        "datasets.member_upload",
        done == len(docs) and default != named,
        parsed=done,
        retried=len(retried),
        **{f"{label}_run": str(runs.get(a["document_id"]) or "") for label, a in docs.items()},
    )
    return default, docs["named"]["document_id"], done


def _search(ctx: Ctx, platform: str, member: str, team: str, default: str, named: str) -> None:
    every = surfaces.mcp_remote(
        ctx,
        platform,
        member,
        "search_documents",
        {"query": QUERY, "top_k": 10, "workspace_id": team},
    )
    seen = {h.get("dataset_id") for h in every["body"].get("results") or []}
    check(
        ctx,
        "datasets.search_all",
        every["status"] == 200 and every["code"] is None and {default, named} <= seen,
        status=every["status"],
        datasets=len(seen),
        results=len(every["body"].get("results") or []),
    )
    one = surfaces.mcp_remote(
        ctx,
        platform,
        member,
        "search_documents",
        {"query": QUERY, "top_k": 10, "workspace_id": team, "dataset_id": named},
    )
    hits = one["body"].get("results") or []
    check(
        ctx,
        "datasets.search_selected",
        one["code"] is None and len(hits) >= 1 and all(h.get("dataset_id") == named for h in hits),
        status=one["status"],
        results=len(hits),
        foreign=sum(h.get("dataset_id") != named for h in hits),
    )


def _foreign(ctx: Ctx, platform: str, keys: Mapping[str, str], team: str) -> None:
    """The outsider's own default dataset id is NOT_FOUND inside the member's team."""
    theirs = surfaces.mcp_remote(ctx, platform, keys["outsider"], "list_documents", {"limit": 1})
    if surfaces.preparing(
        theirs
    ):  # the first call provisions the tenant; a provider timeout parks it
        theirs = surfaces.mcp_remote(
            ctx, platform, keys["outsider"], "list_documents", {"limit": 1}
        )
    foreign = theirs["body"].get("dataset_id") or ""
    if not foreign:
        raise personas.SetupFailed("outsider has no default dataset")
    got = surfaces.mcp_remote(
        ctx,
        platform,
        keys["member"],
        "search_documents",
        {"query": QUERY, "workspace_id": team, "dataset_id": foreign},
    )
    obj = ((got["body"].get("error") or {}).get("details") or {}).get("object")
    check(
        ctx,
        "datasets.foreign_dataset",
        got["code"] == "NOT_FOUND" and obj == "dataset" and "results" not in got["body"],
        status=got["status"],
        code=got["code"] or "",
    )


def _limit(
    ctx: Ctx, platform: str, owner_key: str, owner_engine: sa.Engine, team: str, owner: str
) -> None:
    """Seed ``::ds::`` rows up to the limit through the owner DSN, then one more create is 409."""
    with owner_engine.connect() as conn:
        have = conn.execute(
            sa.text(
                f"SELECT count(*) FROM {_SD} WHERE purpose = 'documents' AND workspace_id = :w"
            ),
            {"w": team},
        ).scalar_one()
    seeded, scopes = 0, []
    for i in range(LIMIT - have):
        scope = f"{team}::ds::{secrets.token_hex(6)}"
        ctx.registry.add_dataset_row(scope)  # on disk before the insert
        scopes.append(scope)
        with owner_engine.begin() as conn:
            seeded += conn.execute(
                sa.text(
                    f"INSERT INTO {_SD}(scope_id, purpose, dataset_id, name, created_by)"
                    " VALUES (:s, 'documents', :d, :n, :o)"
                ),
                {"s": scope, "d": f"acc-{ctx.nonce}-row-{i}", "n": f"acc row {i}", "o": owner},
            ).rowcount
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/workspaces/{team}/datasets",
        bearer=owner_key,
        json={"name": "Acceptance over limit"},
    )
    over = surfaces.from_response(resp)
    with (
        owner_engine.begin() as conn
    ):  # the seeded ids are not in RAGFlow: drop them before any listing
        removed = conn.execute(
            sa.text(f"DELETE FROM {_SD} WHERE scope_id = ANY(:s)"), {"s": scopes}
        ).rowcount
    check(
        ctx,
        "datasets.limit",
        removed == seeded
        and have + seeded == LIMIT
        and not envelope_problems(
            over["status"], over["body"], code="DATASET_LIMIT_REACHED", status_expected=409
        ),
        seeded=seeded,
        status=over["status"],
        code=over["code"] or "",
    )


def _delete(
    ctx: Ctx,
    urls: Mapping[str, str],
    keys: Mapping[str, str],
    owner_engine: sa.Engine,
    team: str,
    named: str,
    named_doc: str,
) -> None:
    platform, gw = urls["platform"], urls["gateway"]
    note = surfaces.mcp_remote(
        ctx,
        platform,
        keys["member"],
        "create_annotation",
        {
            "document_id": named_doc,
            "dataset_id": named,
            "body": "acceptance note",
            "workspace_id": team,
        },
    )
    opened = surfaces.gateway(
        ctx, gw, "PUT", "/workbench/session", bearer=keys["member"], json={"workspace_id": team}
    )
    personas._ok("gateway session", opened, 200)
    jar = opened["cookie"] and personas._secret(ctx, opened["cookie"])
    if not jar:
        raise personas.SetupFailed("gateway session: no cookie")
    denied = surfaces.gateway(ctx, gw, "DELETE", f"/api/v1/datasets/{named}", cookie=jar)
    check(
        ctx,
        "datasets.member_gateway_delete",
        not envelope_problems(
            denied["status"], denied["body"], code="ROUTE_NOT_ALLOWED", status_expected=403
        ),
        status=denied["status"],
        code=denied["code"] or "",
    )

    def notes() -> int:
        with owner_engine.connect() as conn:
            return conn.execute(
                sa.text(
                    "SELECT count(*) FROM agents_memory.document_annotations"
                    " WHERE tenant = :t AND dataset_id = :d"
                ),
                {"t": team, "d": named},
            ).scalar_one()

    before = notes()
    resp = kit.http(
        ctx,
        "DELETE",
        f"{platform}/am/v1/workspaces/{team}/datasets/{named}",
        bearer=keys["owner"],
        json={"confirm_name": NAME},
    )
    after = notes()
    gone = surfaces.gateway(ctx, gw, "GET", f"/api/v1/datasets/{named}", cookie=jar)
    code = gone["body"].get("code")
    check(
        ctx,
        "datasets.owner_delete",
        note["code"] is None
        and before == 1
        and resp.status_code == 204
        and after == 0
        and code not in (0, None),
        annotate_status=note["status"],
        delete_status=resp.status_code,
        annotations_before=before,
        annotations_after=after,
        gateway_status=gone["status"],
        gateway_code=code if isinstance(code, int) else str(code or ""),
    )


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    platform = urls["platform"]
    owner_engine = cleanup.owner_engine(env)
    try:
        keys, users, team = _setup(ctx, env, platform)
        named = _create(ctx, platform, keys["owner"], team)
        default, named_doc, parsed = _upload_and_parse(ctx, platform, keys["member"], team, named)
        _search(ctx, platform, keys["member"], team, default, named)
        _foreign(ctx, platform, keys, team)
        _limit(ctx, platform, keys["owner"], owner_engine, team, users["owner"])
        _delete(ctx, urls, keys, owner_engine, team, named, named_doc)
        return {"team_id": team, "documents_parsed": parsed}
    finally:
        owner_engine.dispose()
