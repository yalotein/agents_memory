"""Documents scenario: team ingest, member search, input bounds and annotation guards (O5-F1, O5-F14).

Setup mints fresh keys for ``owner``, ``member`` and ``outsider`` and creates a second
team (its own ``Idempotency-Key``) with ``member`` in it, so this scenario does not
depend on the personas scenario's removals. The owner uploads and parses one DOCX and
one PDF in the team; every dataset is bound to a registered scope, so cleanup deletes
it. Check ids are ``documents.<row>``; facts are statuses, codes and counts.
"""

from __future__ import annotations

import base64
import re
import tempfile
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

from scripts.acceptance import kit, personas, surfaces
from scripts.acceptance.builders import build_docx, build_pdf
from scripts.acceptance.kit import Ctx, check, envelope_problems

REQUIRES = ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL")
LABELS = ("owner", "member", "outsider")
PARSE_DEADLINE_S = 180  # as datasets: one slow embedding call can take ~80 s from this host
PROJECTION_RE = re.compile(
    r"^[0-9a-f-]{36}\.txt$"
)  # memory projections stay out of documents (FEAT-09)
QUERY = "zebrafish cardiotoxicity assay exposure window"


def _setup(ctx: Ctx, env: Mapping[str, str], platform: str) -> tuple[dict[str, str], str]:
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
                "acc-docs",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    idem, owner = f"acc-{ctx.nonce}-documents", users["owner"]
    team = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team)
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc docs {ctx.nonce}"},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    personas.add_member(ctx, platform, team, keys["owner"], users["member"], keys["member"])
    return keys, team


def _files(ctx: Ctx) -> dict[str, str]:
    """File name -> base64 content of document A (DOCX) and B (PDF)."""
    a, b = f"acc-{ctx.nonce}-a.docx", f"acc-{ctx.nonce}-b.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        build_docx(
            Path(tmp, a),
            [
                "The zebrafish cardiotoxicity assay uses a 48 hour exposure window starting at 72 hpf.",
                "Heart rate and pericardial edema are scored blind by two readers.",
            ],
        )
        build_pdf(
            Path(tmp, b), ["Quarterly facilities report.", "The loading dock reopens in March."]
        )
        return {name: base64.b64encode(Path(tmp, name).read_bytes()).decode() for name in (a, b)}


def _upload(ctx: Ctx, platform: str, key: str, name: str, blob: str, workspace: str | None) -> str:
    args = {
        "filename": name,
        "content_base64": blob,
        **({"workspace_id": workspace} if workspace else {}),
    }
    answer = surfaces.rpc(ctx, platform, key, "upload_document", args)
    if surfaces.preparing(
        answer
    ):  # the first call provisions the tenant; a provider timeout parks it
        answer = surfaces.rpc(ctx, platform, key, "upload_document", args)
    body = personas._ok(f"upload {name}", answer, 200)
    doc = body.get("document") or {}
    if not doc.get("document_id"):
        raise personas.SetupFailed(
            f"upload {name}: warnings={[w.get('code') for w in body.get('warnings', [])]}"
        )
    ctx.registry.add_document(body["dataset_id"], doc["document_id"])
    return doc["document_id"]


def _parse_all(ctx: Ctx, platform: str, key: str, team: str, doc_ids: list[str]) -> int:
    for doc_id in doc_ids:
        surfaces.rpc(
            ctx, platform, key, "parse_document", {"document_id": doc_id, "workspace_id": team}
        )
    deadline = time.monotonic() + PARSE_DEADLINE_S
    retried: set[str] = set()
    while True:
        listed = surfaces.rpc(ctx, platform, key, "list_documents", {"workspace_id": team})["body"]
        runs = {d["document_id"]: d["run"] for d in listed.get("documents") or []}
        done = sum(runs.get(d) == "DONE" for d in doc_ids)
        failed = {d for d in doc_ids if runs.get(d) == "FAIL"}
        if done == len(doc_ids) or time.monotonic() > deadline or failed & retried:
            return done
        for doc_id in (
            failed
        ):  # one re-parse each, as datasets: the embedding provider drops a TLS read now and then
            retried.add(doc_id)
            surfaces.rpc(
                ctx, platform, key, "parse_document", {"document_id": doc_id, "workspace_id": team}
            )
        time.sleep(3)


def _viewer_outsider(
    ctx: Ctx, urls: Mapping[str, str], keys: Mapping[str, str], team: str, doc_id: str
) -> None:
    """The viewer's three doors stay shut to a non-member: the tool RPC, create, and the gateway preview."""
    from agents_memory.platform.gateway.sessions import WORKSPACE_COOKIE

    platform, gateway, outsider = urls["platform"], urls["gateway"], keys["outsider"]
    args = {"workspace_id": team, "document_id": doc_id}
    listed = surfaces.rpc(ctx, platform, outsider, "list_annotations", args)
    check(
        ctx,
        "documents.viewer_outsider_list",
        not envelope_problems(
            listed["status"], listed["body"], code="WORKSPACE_NOT_AVAILABLE", status_expected=404
        )
        and "annotations" not in listed["body"],
        status=listed["status"],
        code=listed["code"] or "",
    )

    def owner_count() -> int:
        return len(
            surfaces.rpc(ctx, platform, keys["owner"], "list_annotations", args)["body"].get(
                "annotations"
            )
            or []
        )

    before = owner_count()
    made = surfaces.rpc(
        ctx, platform, outsider, "create_annotation", {**args, "body": "outsider note"}
    )
    after = owner_count()
    check(
        ctx,
        "documents.viewer_outsider_create",
        not envelope_problems(
            made["status"], made["body"], code="WORKSPACE_NOT_AVAILABLE", status_expected=404
        )
        and after == before,
        status=made["status"],
        code=made["code"] or "",
        before=before,
        after=after,
    )

    opened = surfaces.gateway(ctx, gateway, "PUT", "/workbench/session", bearer=outsider, json={})
    cookie = opened["cookie"] and personas._secret(ctx, opened["cookie"])
    jar = {WORKSPACE_COOKIE: cookie} if cookie else None
    preview = kit.http(ctx, "GET", f"{gateway}/api/v1/documents/{doc_id}/preview", cookies=jar)
    lent = surfaces.from_response(
        kit.http(
            ctx,
            "POST",
            f"{gateway}/am/v1/tools/list_annotations",
            cookies=jar,
            json=args,
            headers={"X-AM-Workbench": "1"},
        )
    )
    check(
        ctx,
        "documents.viewer_outsider_preview",
        opened["status"] == 200
        and bool(cookie)
        and preview.status_code == 403
        and "json" in preview.headers.get("content-type", "")  # an error envelope, never file bytes
        and not envelope_problems(
            lent["status"], lent["body"], code="WORKSPACE_NOT_AVAILABLE", status_expected=404
        ),
        session=opened["status"],
        preview=preview.status_code,
        lent=lent["status"],
        code=lent["code"] or "",
    )


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    platform = urls["platform"]
    keys, team = _setup(ctx, env, platform)
    owner, member, outsider = keys["owner"], keys["member"], keys["outsider"]

    noted = surfaces.rpc(
        ctx,
        platform,
        owner,
        "remember",
        {"text": f"Acceptance note {ctx.nonce}: assay readers are blinded.", "workspace_id": team},
    )
    check(
        ctx,
        "documents.owner.remember",
        noted["status"] == 200 and noted["code"] is None,
        status=noted["status"],
        code=noted["code"] or "",
    )
    files = _files(ctx)
    doc_ids = [_upload(ctx, platform, owner, name, blob, team) for name, blob in files.items()]
    parsed = _parse_all(ctx, platform, owner, team, doc_ids)
    check(ctx, "documents.owner.parsed", parsed == len(doc_ids), parsed=parsed)

    found = surfaces.rpc(
        ctx, platform, member, "search_documents", {"query": QUERY, "workspace_id": team}
    )
    hits = found["body"].get("results") or []
    refs = [h.get("source_ref", "") for h in hits]
    check(
        ctx,
        "documents.member.search",
        found["status"] == 200
        and len(hits) >= 1
        and all(r in files for r in refs)
        and not any(PROJECTION_RE.match(r) for r in refs),
        status=found["status"],
        results=len(hits),
        projections=sum(bool(PROJECTION_RE.match(r)) for r in refs),
    )

    bounded = surfaces.rpc(
        ctx, platform, member, "search_documents", {"query": "x", "top_k": 21, "workspace_id": team}
    )
    fields = ((bounded["body"].get("error") or {}).get("details") or {}).get("fields") or [{}]
    check(
        ctx,
        "documents.member.top_k_bound",
        not envelope_problems(
            bounded["status"], bounded["body"], code="VALIDATION_ERROR", status_expected=400
        )
        and fields[0].get("field") == "top_k",
        status=bounded["status"],
        code=bounded["code"] or "",
    )

    personal = _upload(
        ctx,
        platform,
        owner,
        f"acc-{ctx.nonce}-personal.txt",
        base64.b64encode(f"{QUERY} personal copy".encode()).decode(),
        None,
    )
    crossed = surfaces.rpc(
        ctx,
        platform,
        member,
        "search_documents",
        {"query": QUERY, "document_ids": [personal], "workspace_id": team},
    )
    leaked = sum(h.get("document_id") == personal for h in crossed["body"].get("results") or [])
    check(
        ctx,
        "documents.member.foreign_document_ids",
        crossed["code"] is None and leaked == 0,
        status=crossed["status"],
        leaked=leaked,
    )

    noted_a = surfaces.rpc(
        ctx,
        platform,
        member,
        "create_annotation",
        {"document_id": doc_ids[0], "body": "acceptance annotation", "workspace_id": team},
    )
    check(
        ctx,
        "documents.member.annotate",
        noted_a["status"] == 200 and noted_a["code"] is None,
        status=noted_a["status"],
        code=noted_a["code"] or "",
    )
    missing = surfaces.rpc(
        ctx,
        platform,
        member,
        "create_annotation",
        {"document_id": uuid.uuid4().hex, "body": "x", "workspace_id": team},
    )
    obj = ((missing["body"].get("error") or {}).get("details") or {}).get("object")
    check(
        ctx,
        "documents.member.annotate_unknown",
        missing["code"] == "NOT_FOUND" and obj == "document",
        status=missing["status"],
        code=missing["code"] or "",
    )

    _viewer_outsider(ctx, urls, keys, team, doc_ids[0])  # it carries the member's note

    denied = surfaces.rpc(
        ctx, platform, outsider, "search_documents", {"query": QUERY, "workspace_id": team}
    )
    check(
        ctx,
        "documents.outsider.search",
        not envelope_problems(
            denied["status"], denied["body"], code="WORKSPACE_NOT_AVAILABLE", status_expected=404
        ),
        status=denied["status"],
        code=denied["code"] or "",
    )
    return {"team_id": team, "documents_parsed": parsed, "results": len(hits)}
