"""Live end-to-end smoke: drive the real `python -m extensions.memory mcp serve` MCP
server over genuine STDIO transport with the official mcp SDK client.

This deliberately does NOT import build_server in-process — it launches the
server as a subprocess and speaks MCP over stdio, exercising the real transport,
serialization, persistent API-key auth, and cross-session persistence.

SESSION 1 and SESSION 2 are two SEPARATE stdio_client/ClientSession contexts
(separate subprocess launches, separate connections) so SESSION 2 proves the
data persisted to Postgres, not to in-process state. SESSION 1 also asserts the
live tool list is EXACTLY the 26 canonical tools (memory verbs first,
`search_documents` last among the retrieval verbs) and fails loudly on drift;
it also remembers a note in `project-x`, finds it with `search_memory` (live
index only) and forgets it by `memory_id` alone, and calls the hidden alias
`list_my_teams`, which must answer with a `DEPRECATED_NAME` warning. A third
CORPUS session drives the four document tools (`upload_document` /
`parse_document` / `list_documents` / `search_documents`) in one of two modes:

- Degraded mode (default, the CI path — RAGFLOW_API_KEY UNSET): every corpus
  tool must answer with the honest degraded envelope (`degraded: true` + a
  human reason, no fabricated payload). Asserts the fabrication invariant.
- Live mode (opt-in): SMOKE_LIVE_CORPUS=1 plus RAGFLOW_API_KEY. Runs a real
  upload -> parse -> search -> documents round-trip against RAGFlow, then
  deletes the uploaded document via the RAGFlow REST API and verifies absence,
  so a green run leaves zero corpus residue. The corpus dataset is resolved
  server-side from the authenticated tenant (tenant<->dataset binding, landed
  2026-09-27 as stream 2 of the umbrella plan): the demo tenant's corpus
  dataset is auto-created on first use — the same convention as upsert_memory —
  and the smoke deletes only the uploaded document, never the dataset.

A fourth TWO-KEY section (M4, team shared memory — design
docs/architecture/team-shared-memory.md §9) seeds a team + owner membership +
team key over AGENTS_MEMORY_DSN — the same local-admin seam `am teams create`
and `am keys mint --team` use (extensions/memory/teams.py + keymint.py, one
transaction) — then drives the real server under TWO different keys over
separate stdio connections:

- TEAM session (the seeded team key): tools/list matches EXPECTED_TOOL_ORDER,
  then remember -> recall_memory returns the team memory, and
  start_investigation/record_finding -> recall_investigation returns the team
  finding — the shared team scope live end to end over real stdio.
- PERSONAL session (the demo personal key): recall_memory (all_threads) must NOT see
  the team-scope memory — tenant isolation across the two sessions.
- REMOVED session: after the membership row is deleted through the same
  seeding seam, the team key's next call must return the closed
  NOT_FOUND-shaped envelope — never a traceback (T4 request-time revocation).

Cleanup is airtight: the seeded rows are deleted in FK-safe order (every
projection before the event log; claim_content orphans only when unreferenced
by both claim_provenance and memories), and every dataset bound to the team in
agents_memory.scope_datasets (the documents dataset and the hidden memory
dataset the team writes create) is deleted via the RAGFlow REST API by its
bound id — never by name, which RAGFlow renames and deduplicates — before the
binding rows and the team row. A residue summary line prints either way.

The whole section SKIPS cleanly (printed reason, exit 0 for the rest of the
run) when the local admin DSN or RAGFlow is unavailable, so CI without the
live stack stays green.

RAGFLOW_API_KEY set WITHOUT SMOKE_LIVE_CORPUS is a hard fail: the degraded
assertions would be lies, and silently writing into a live corpus must never
happen by accident.

NOTE on credentials and the binding contract (P4-3): each stdio session runs
with one key in AGENTS_MEMORY_API_KEY; no tool takes api_key, key_alias or
dataset_id. The server resolves the authenticated tenant's own dataset; the
live round-trip passes a bogus dataset_id once and asserts it is ignored with
an IGNORED_ARGUMENT warning. Across both modes the corpus assertions check
envelope SHAPES (degraded / NOT_FOUND-shaped / success) and fabrication
absence — never one exact reason string.

Run requirements (source scripts/secrets.sh first):
- Always: AGENTS_MEMORY_DSN + a personal `sk_am_` key exported as
  AGENTS_MEMORY_API_KEY (nothing seeds one — mint it with
  `am keys mint --local --identity <name>`, README tier b). The legacy
  AGENTS_MEMORY_DEMO_KEY is still honored as a fallback because the M4 gate
  seeds the smoke that way (scripts/ci/gate_four_surface_matrix.py).
- Degraded mode: ensure RAGFLOW_API_KEY is NOT exported.
- Live mode: SMOKE_LIVE_CORPUS=1 and RAGFLOW_API_KEY exported. No dataset env
  — the binding resolves (and, on first use, auto-creates) the demo tenant's
  corpus dataset.
- Two-key section: needs AGENTS_MEMORY_DSN (seed/cleanup seam) AND a reachable
  RAGFlow under RAGFLOW_API_KEY; when either is missing it prints a skip
  reason and the run continues (exit 0).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.ci.ragflow_live_preflight import dataset_list_error
from scripts.ci.scope_dataset_cleanup import drop_scope_datasets, scope_dataset_residue

# investigation_id is a UUID column in agents_memory.investigation_events, so the
# client-supplied id MUST be a valid UUID (a human slug is rejected with a
# VALIDATION/INTERNAL envelope). Reuse one across both sessions via env so
# SESSION 2 recalls exactly what SESSION 1 wrote. Generate a fresh one per run
# unless SMOKE_INVESTIGATION_ID is provided.
INVESTIGATION_ID = os.environ.get("SMOKE_INVESTIGATION_ID") or str(uuid.uuid4())
DEMO_CLAIM = "US-1234567 claim 1 reads on our coupling"

# The canonical live tool surface. Keep in sync with TOOL_ORDER in
# extensions/memory/server.py — this assertion exists to fail LOUDLY when the
# surface drifts, so it deliberately does NOT import the server module.
EXPECTED_TOOL_ORDER = (
    "start_investigation",
    "record_finding",
    "record_ruled_out",
    "record_claim_provenance",
    "recall_investigation",
    "list_ruled_out",
    "get_provenance",
    "redact_quote",
    "list_investigations",
    "remember",
    "recall_memory",
    "forget",
    "list_memory_threads",
    "search_memory",
    "upload_document",
    "parse_document",
    "list_documents",
    "search_documents",
    "create_annotation",
    "list_annotations",
    "delete_annotation",
    "list_workspaces",
    "list_prompt_templates",
    "create_prompt_template",
    "update_prompt_template",
    "delete_prompt_template",
)

# The memory index projects asynchronously: poll search_memory this long before failing.
FORGET_SEARCH_POLLS = 20
FORGET_SEARCH_WAIT_S = 3

# Corpus-section env contract (mirrors extensions/memory/server.py).
RAGFLOW_KEY_ENV = "RAGFLOW_API_KEY"
RAGFLOW_BASE_ENV = "RAGFLOW_BASE_URL"
RAGFLOW_DEFAULT_BASE = "http://127.0.0.1:9380"
SMOKE_LIVE_CORPUS_ENV = "SMOKE_LIVE_CORPUS"

# Unique-per-run mini fixture: the random nonce makes the filename, the body,
# and the search phrase unique across runs, so a leftover document from an
# earlier (aborted) run can never satisfy the search assertion.
CORPUS_NONCE = uuid.uuid4().hex[:8]
CORPUS_FIXTURE_FILENAME = f"am_smoke_corpus_{CORPUS_NONCE}.md"
CORPUS_FIXTURE = (
    f"# agents_memory smoke fixture {CORPUS_NONCE}\n\n"
    "This markdown file is uploaded by scripts/ci/smoke_live_stdio.py to prove "
    "the corpus upload -> parse -> search -> documents round-trip against a "
    "live RAGFlow. The zephyr coupling on the qorvex manifold must stay within "
    f"the kelvin torque budget {CORPUS_NONCE}.\n"
)
CORPUS_QUERY = f"qorvex manifold kelvin torque budget {CORPUS_NONCE}"

# Unique-per-run team fixture for the M4 two-key section: the nonce makes the
# memory text, the finding summary, and every recall query unique across runs,
# so residue from an earlier (aborted) run can never satisfy the assertions.
TWO_KEY_NONCE = uuid.uuid4().hex[:8]
TWO_KEY_TEAM_NS = "smoke-team"
TWO_KEY_TEAM_THREAD = "smoke-team"
TWO_KEY_MEMORY_TEXT = (
    f"two-key smoke memory {TWO_KEY_NONCE}: the qorvex manifold torque budget "
    "is shared team knowledge"
)
TWO_KEY_INVESTIGATION_ID = str(uuid.uuid4())
TWO_KEY_FINDING_SUMMARY = (
    f"two-key smoke finding {TWO_KEY_NONCE}: the team approved the qorvex torque budget"
)
# The RAGFlow projection of remember/record_finding is best-effort on a worker
# thread INSIDE the team session's server process (repo._project_to_index):
# when the stdio session ends, the process — and the thread — dies. Settle
# briefly at the end of the team session so the team corpus dataset (created
# by the projection) actually lands in RAGFlow before cleanup tries to delete
# it. Without this the dataset creation is lost with the process on most runs.
TWO_KEY_INDEX_SETTLE_SECONDS = 5.0


def _server_params(api_key: str) -> StdioServerParameters:
    # Pass the full env through so AGENTS_MEMORY_DSN reaches the server; one
    # session per key, the key in the server env (never a tool argument). Force
    # the same interpreter that runs this script.
    env = dict(os.environ)
    env["AGENTS_MEMORY_API_KEY"] = api_key
    env.pop("AGENTS_MEMORY_KEY_ALIAS", None)
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "extensions.memory", "mcp", "serve"],
        env=env,
    )


def _content_to_obj(result):
    """Extract the structured dict a FastMCP tool returned.

    FastMCP returns structuredContent for dict-returning tools; fall back to
    parsing the first text content block as JSON.
    """
    sc = getattr(result, "structuredContent", None)
    if sc is not None:
        return sc
    for block in result.content:
        text = getattr(block, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"_raw_text": text}
    return None


def _check_no_error(label, obj):
    if isinstance(obj, dict) and "error" in obj:
        raise SystemExit(f"TOOL ERROR in {label}: {json.dumps(obj['error'])}")
    return obj


async def _assert_tool_order(session) -> list[str]:
    """tools/list must equal EXPECTED_TOOL_ORDER — fail loudly on drift."""
    tools = await session.list_tools()
    order = [t.name for t in tools.tools]
    if tuple(order) != EXPECTED_TOOL_ORDER:
        raise SystemExit(
            "MCP tool surface drifted!\n"
            f"  expected: {list(EXPECTED_TOOL_ORDER)}\n"
            f"  observed: {order}\n"
            "If this drift is intended, update EXPECTED_TOOL_ORDER in "
            "scripts/ci/smoke_live_stdio.py (and the citing docs)."
        )
    return order


async def _prompt_template_crud(session) -> dict:
    name = f"STDIO QA {uuid.uuid4().hex[:10]}"
    template_id = None
    try:
        result = _check_no_error(
            "create_prompt_template",
            _content_to_obj(
                await session.call_tool(
                    "create_prompt_template",
                    {"name": name, "prompt": "Use only supplied evidence."},
                )
            ),
        )
        template_id = result["template_id"]
        listed = _check_no_error(
            "list_prompt_templates",
            _content_to_obj(await session.call_tool("list_prompt_templates", {})),
        )
        if not any(row.get("template_id") == template_id for row in listed.get("templates", [])):
            raise SystemExit("MCP prompt template was not visible after create")
        updated = _check_no_error(
            "update_prompt_template",
            _content_to_obj(
                await session.call_tool(
                    "update_prompt_template",
                    {
                        "template_id": template_id,
                        "name": name + " updated",
                        "prompt": "Cite claims.",
                    },
                )
            ),
        )
        if updated.get("name") != name + " updated":
            raise SystemExit("MCP prompt template update did not persist")
        deleted = _check_no_error(
            "delete_prompt_template",
            _content_to_obj(
                await session.call_tool(
                    "delete_prompt_template", {"template_id": template_id}
                )
            ),
        )
        template_id = None
        if not deleted.get("deleted"):
            raise SystemExit("MCP prompt template delete did not succeed")
        return {"created_listed_updated_deleted": True, "template_id": result["template_id"]}
    finally:
        if template_id:
            await session.call_tool(
                "delete_prompt_template", {"template_id": template_id}
            )


def _is_not_found_shaped(obj) -> bool:
    """The binding rejection shape: an error envelope with code NOT_FOUND."""
    return (
        isinstance(obj, dict)
        and isinstance(obj.get("error"), dict)
        and obj["error"].get("code") == "NOT_FOUND"
    )


def _assert_degraded(label: str, obj, *, forbid_keys: tuple[str, ...]) -> None:
    """Assert the honest non-success envelope for a corpus call.

    Accepts the degraded shape, or the NOT_FOUND-shaped rejection from the
    tenant<->dataset binding. Shape only: `degraded: true` plus a non-empty
    human `reason`. The exact reason string is deliberately NOT asserted.
    `forbid_keys` guards the fabrication invariant: a degraded answer must
    never carry success-only payload keys (truthiness check, so an honest
    zero/empty value would still pass).
    """
    if _is_not_found_shaped(obj):
        return
    if not isinstance(obj, dict) or obj.get("degraded") is not True:
        raise SystemExit(
            f"{label}: expected the honest degraded envelope, got: {json.dumps(obj)[:400]}"
        )
    reason = obj.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise SystemExit(
            f"{label}: degraded envelope without a usable reason: {json.dumps(obj)[:400]}"
        )
    for key in forbid_keys:
        if obj.get(key):
            raise SystemExit(
                f"{label}: degraded envelope fabricates {key!r} (forbidden data): {json.dumps(obj)[:400]}"
            )


def _assert_search_honest(label: str, obj) -> None:
    """search_documents-specific degraded check: plus the empty-results invariant."""
    _assert_degraded(label, obj, forbid_keys=())
    if not _is_not_found_shaped(obj) and obj.get("results") != []:
        raise SystemExit(
            f"{label}: a degraded search must carry an empty results list, got: {json.dumps(obj)[:400]}"
        )


def _assert_corpus_success(label: str, obj):
    """Assert a live corpus call returned a success envelope.

    Translates the honest failure shapes into readable run failures — in
    particular the NOT_FOUND-shaped tenant<->dataset binding rejection.
    """
    if _is_not_found_shaped(obj):
        raise SystemExit(
            f"{label}: NOT_FOUND-shaped — the corpus dataset is not bound to the "
            "authenticated tenant (tenant<->dataset binding). Check the key's tenant."
        )
    if isinstance(obj, dict) and obj.get("degraded") is True:
        raise SystemExit(
            f"{label}: unexpected degraded envelope against live RAGFlow: reason={obj.get('reason')!r}"
        )
    return _check_no_error(label, obj)


def _delete_document_via_rest(dataset_id: str, document_id: str) -> dict:
    """Remove the smoke's document from the corpus dataset over the RAGFlow
    REST API, then verify it is gone. Runs client-side in the smoke process —
    the MCP corpus tools intentionally have no delete verb. The dataset
    itself is never touched (the smoke did not create it — the binding did)."""
    import httpx

    base = os.environ.get(RAGFLOW_BASE_ENV, RAGFLOW_DEFAULT_BASE).rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ[RAGFLOW_KEY_ENV]}"}

    resp = httpx.request(
        "DELETE",
        f"{base}/api/v1/datasets/{dataset_id}/documents",
        headers={**headers, "Content-Type": "application/json"},
        content=json.dumps({"ids": [document_id]}),
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise SystemExit(f"cleanup: RAGFlow document delete failed: {json.dumps(data)[:400]}")

    check = httpx.get(
        f"{base}/api/v1/datasets/{dataset_id}/documents",
        headers=headers,
        params={"id": document_id},
        timeout=30,
    )
    check.raise_for_status()
    remaining = (check.json().get("data") or {}).get("docs") or []
    if remaining:
        raise SystemExit(f"cleanup: document {document_id} still present after delete")
    return {
        "document_id": document_id,
        "dataset_id": dataset_id,
        "deleted": True,
        "verified_absent": True,
    }


async def session1(api_key: str) -> dict:
    out = {}
    async with (
        stdio_client(_server_params(api_key)) as (read, write),
        ClientSession(read, write) as session,
    ):
        init = await session.initialize()
        out["instructions"] = bool(init.instructions)
        tools = (await session.list_tools()).tools
        out["credential_args_in_schema"] = sum(
            len({"api_key", "key_alias", "dataset_id", "tenant"} & t.inputSchema.get("properties", {}).keys())
            for t in tools
        )
        out["tool_order"] = await _assert_tool_order(session)
        out["prompt_templates"] = await _prompt_template_crud(session)

        r = await session.call_tool(
            "start_investigation",
            {
                "investigation_id": INVESTIGATION_ID,
                "title": "FTO: competitor X widget — freedom-to-operate scan",
            },
        )
        out["start"] = _check_no_error("start_investigation", _content_to_obj(r))

        r = await session.call_tool(
            "record_finding",
            {
                "investigation_id": INVESTIGATION_ID,
                "summary": "Patent US-1234567 claim 1 covers the rotary coupling we use",
                "detail": {"risk": "high", "area": "rotary coupling"},
                "status": "open",
            },
        )
        out["finding1"] = _check_no_error("record_finding#1", _content_to_obj(r))

        r = await session.call_tool(
            "record_finding",
            {
                "investigation_id": INVESTIGATION_ID,
                "summary": "Competitor Y shipped a similar coupling in 2019 — possible prior art",
                "detail": {"year": 2019, "use": "prior_art_candidate"},
                "status": "open",
            },
        )
        out["finding2"] = _check_no_error("record_finding#2", _content_to_obj(r))

        r = await session.call_tool(
            "record_ruled_out",
            {
                "investigation_id": INVESTIGATION_ID,
                "direction": "Design-around via magnetic coupling",
                "reason": "fails the torque spec",
            },
        )
        out["ruled_out"] = _check_no_error("record_ruled_out", _content_to_obj(r))

        r = await session.call_tool(
            "record_claim_provenance",
            {
                "investigation_id": INVESTIGATION_ID,
                "claim": DEMO_CLAIM,
                "source_ref": "US-1234567",
                "quote": "a rotary coupling comprising a first and second member rotatable about a common axis...",
                "stance": "support",
                "locator": {"col": 4, "lines": "10-25"},
                "patent_claim_no": "1",
                "confidence": 0.85,
                "jurisdiction": "US",
            },
        )
        out["prov1"] = _check_no_error("record_claim_provenance#1", _content_to_obj(r))

        r = await session.call_tool(
            "record_claim_provenance",
            {
                "investigation_id": INVESTIGATION_ID,
                "claim": DEMO_CLAIM,
                "source_ref": "Competitor-Y-2019-product-manual",
                "quote": "the model Y19 employs a rotary coupling between drive and output stages",
                "stance": "uncertain",
                "locator": {"page": 12},
                "confidence": 0.5,
                "jurisdiction": "US",
            },
        )
        out["prov2"] = _check_no_error("record_claim_provenance#2", _content_to_obj(r))
        out["forget_by_id"] = await _forget_by_id_round_trip(session)
        out["alias_list_my_teams"] = await _alias_list_my_teams(session)
    return out


async def _forget_by_id_round_trip(session) -> dict:
    """remember in project-x -> search_memory finds it (live index) -> forget by id alone."""
    note = f"smoke forget-by-id note {CORPUS_NONCE}"
    mem = _check_no_error("remember(project-x)", _content_to_obj(
        await session.call_tool("remember", {"text": note, "namespace": "project-x"})))
    found = None  # None = search degraded (no RAGFlow index), so there is nothing to find
    for _ in range(FORGET_SEARCH_POLLS):
        hits = _check_no_error("search_memory", _content_to_obj(
            await session.call_tool("search_memory", {"query": note})))
        if hits.get("degraded"):
            break
        found = any(mem["event_id"] in json.dumps(h) or CORPUS_NONCE in json.dumps(h)
                    for h in hits.get("results") or [])
        if found:
            break
        await asyncio.sleep(FORGET_SEARCH_WAIT_S)
    if found is False:
        raise SystemExit(f"search_memory never returned the project-x note {mem['memory_id']}")
    out = _check_no_error("forget(memory_id)", _content_to_obj(
        await session.call_tool("forget", {"memory_id": mem["memory_id"]})))
    if out.get("deleted") is not True:
        raise SystemExit(f"forget by id did not delete: {json.dumps(out)[:400]}")
    return {"deleted": True, "found_by_search": found}


async def _alias_list_my_teams(session) -> dict:
    """A retired name stays callable for one release and answers DEPRECATED_NAME."""
    obj = _content_to_obj(await session.call_tool("list_my_teams", {}))
    codes = [w.get("code") for w in (obj or {}).get("warnings", [])]
    row = {"ok": "error" not in obj and "teams" in obj, "warning": codes[-1] if codes else None}
    if row != {"ok": True, "warning": "DEPRECATED_NAME"}:
        raise SystemExit(f"list_my_teams alias: {json.dumps(obj)[:400]}")
    return row


async def session2(api_key: str) -> dict:
    """A SEPARATE fresh connection (new subprocess) — proves cross-session
    persistence through Postgres."""
    out = {}
    async with (
        stdio_client(_server_params(api_key)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        r = await session.call_tool(
            "recall_investigation",
            {"investigation_id": INVESTIGATION_ID},
        )
        out["recall"] = _check_no_error("recall_investigation", _content_to_obj(r))

        r = await session.call_tool(
            "list_ruled_out",
            {"investigation_id": INVESTIGATION_ID},
        )
        out["ruled_out"] = _check_no_error("list_ruled_out", _content_to_obj(r))

        r = await session.call_tool(
            "get_provenance",
            {
                "investigation_id": INVESTIGATION_ID,
                "claim": DEMO_CLAIM,
            },
        )
        out["get_provenance"] = _check_no_error("get_provenance", _content_to_obj(r))
    return out


async def corpus_session_degraded(api_key: str) -> dict:
    """RAGFLOW_API_KEY unset (the CI path): every corpus tool must answer with
    the honest degraded envelope — the trust contract is that no path ever
    fabricates corpus data."""
    out = {}
    async with (
        stdio_client(_server_params(api_key)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        r = await session.call_tool(
            "upload_document",
            {
                "filename": CORPUS_FIXTURE_FILENAME,
                "content": CORPUS_FIXTURE,
            },
        )
        out["upload"] = _content_to_obj(r)
        _assert_degraded("upload_document", out["upload"], forbid_keys=("document",))

        r = await session.call_tool(
            "parse_document",
            {
                "document_id": f"smoke-{CORPUS_NONCE}",
            },
        )
        out["parse"] = _content_to_obj(r)
        _assert_degraded("parse_document", out["parse"], forbid_keys=("run", "chunk_count"))

        r = await session.call_tool(
            "list_documents",
            {},
        )
        out["documents"] = _content_to_obj(r)
        _assert_degraded("list_documents", out["documents"], forbid_keys=("documents", "total"))

        r = await session.call_tool(
            "search_documents",
            {"query": CORPUS_QUERY},
        )
        out["search"] = _content_to_obj(r)
        _assert_search_honest("search_documents", out["search"])
    return out


async def corpus_session_live(api_key: str) -> dict:
    """Opt-in live round-trip (SMOKE_LIVE_CORPUS=1): upload a unique fixture,
    parse it, search it, list it — then delete the document via RAGFlow REST
    so a green run leaves zero corpus residue. No call passes `dataset_id`:
    the tenant<->dataset binding (landed) resolves the demo tenant's corpus
    dataset server-side, auto-creating it on first use — the upsert_memory
    convention. The smoke deletes only the uploaded document, never the
    dataset."""
    out = {}
    document_id = None
    resolved_dataset_id = None
    try:
        async with (
            stdio_client(_server_params(api_key)) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()

            r = await session.call_tool(
                "upload_document",
                {
                    "filename": CORPUS_FIXTURE_FILENAME,
                    "content": CORPUS_FIXTURE,
                },
            )
            upload = _assert_corpus_success("upload_document", _content_to_obj(r))
            doc = upload.get("document") or {}
            document_id = doc.get("document_id")
            resolved_dataset_id = upload.get("dataset_id") or doc.get("dataset_id")
            if not document_id:
                raise SystemExit(
                    f"upload_document: success envelope without document.document_id: {json.dumps(upload)[:400]}"
                )
            if not resolved_dataset_id:
                raise SystemExit(
                    f"upload_document: success envelope without a resolved dataset_id: {json.dumps(upload)[:400]}"
                )
            if doc.get("run") != "UNSTART":
                raise SystemExit(
                    f"upload_document: expected run='UNSTART' right after upload, got {doc.get('run')!r}"
                )
            out["upload"] = upload
            out["resolved_dataset_id"] = resolved_dataset_id

            r = await session.call_tool(
                "parse_document",
                {"document_id": document_id},
            )
            parsed = _assert_corpus_success("parse_document", _content_to_obj(r))
            if parsed.get("run") != "DONE":
                raise SystemExit(
                    "parse_document: expected run='DONE' (chunks retrievable), got "
                    f"{parsed.get('run')!r} progress_msg={parsed.get('progress_msg')!r}"
                )
            if not parsed.get("chunk_count"):
                raise SystemExit("parse_document: run='DONE' but chunk_count is empty")
            out["parse"] = parsed

            r = await session.call_tool(
                "search_documents",
                {"query": CORPUS_QUERY, "top_k": 5},
            )
            search = _assert_corpus_success("search_documents", _content_to_obj(r))
            results = search.get("results") or []
            if not results:
                raise SystemExit(
                    "search_documents: live retrieval returned 0 results for the fixture phrase"
                )
            if not any(
                CORPUS_NONCE in str(hit.get("snippet") or "")
                or CORPUS_NONCE in str(hit.get("source_ref") or "")
                for hit in results
            ):
                raise SystemExit(
                    "search_documents: no hit mentions this run's nonce — "
                    f"suspicious results: {json.dumps(results)[:400]}"
                )
            out["search"] = search

            r = await session.call_tool(
                "list_documents",
                {},
            )
            listed = _assert_corpus_success("list_documents", _content_to_obj(r))
            docs = listed.get("documents") or []
            if not any(
                d.get("document_id") == document_id and d.get("run") == "DONE" for d in docs
            ):
                raise SystemExit(
                    f"list_documents: uploaded document {document_id} not listed as DONE: "
                    f"{json.dumps(docs)[:400]}"
                )
            out["documents"] = listed

            # Binding guard: a stray dataset_id is ignored with a warning and
            # the call still lists the tenant's own dataset — never the foreign id.
            bogus_dataset_id = uuid.uuid4().hex
            r = await session.call_tool(
                "list_documents",
                {"dataset_id": bogus_dataset_id},
            )
            guard = _content_to_obj(r)
            codes = [w.get("code") for w in (guard or {}).get("warnings", [])]
            if guard.get("dataset_id") != resolved_dataset_id or "IGNORED_ARGUMENT" not in codes:
                raise SystemExit(
                    "list_documents(bogus dataset_id): expected the own dataset plus an "
                    f"IGNORED_ARGUMENT warning, got: {json.dumps(guard)[:400]}"
                )
            out["binding_guard"] = {"dataset_id": guard["dataset_id"], "warnings": codes}
    finally:
        if document_id and resolved_dataset_id:
            out["cleanup"] = _delete_document_via_rest(resolved_dataset_id, document_id)
    return out


def _resolve_corpus_mode() -> str:
    """Pick degraded vs live for the corpus section. Fails fast (SystemExit)
    on ambiguous setups before any session touches Postgres or RAGFlow."""
    live_requested = os.environ.get(SMOKE_LIVE_CORPUS_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    key_set = bool(os.environ.get(RAGFLOW_KEY_ENV))
    if live_requested:
        if not key_set:
            raise SystemExit(
                f"{SMOKE_LIVE_CORPUS_ENV}=1 requires {RAGFLOW_KEY_ENV} to be exported "
                "(the live corpus round-trip writes to a real RAGFlow). "
                "No dataset env is needed — the binding resolves the tenant's dataset."
            )
        return "live"
    if key_set:
        raise SystemExit(
            f"{RAGFLOW_KEY_ENV} is set but {SMOKE_LIVE_CORPUS_ENV} is not — refusing to guess: "
            f"unset {RAGFLOW_KEY_ENV} for the degraded CI path, or opt into the live corpus "
            f"round-trip with {SMOKE_LIVE_CORPUS_ENV}=1."
        )
    return "degraded"


# ---------------------------------------------------------------------------
# Two-key section (M4, team shared memory): seed a team over the local admin
# DSN, then drive the real server under a team key AND the personal key over
# separate stdio connections — plus a third team-key session after membership
# revocation. Seeding mirrors `am teams create` + `am keys mint --local
# --team` (extensions/memory/teams.py + keymint.py over AGENTS_MEMORY_DSN, the
# CLI `_local_store` seam).
# ---------------------------------------------------------------------------

# FK-safe delete order for the cleanup: every projection references
# investigation_events(id); claim_provenance also references sources(id) and
# claim_content(id); memories references claim_content(id). Projections
# first, the event log last.
_TWO_KEY_TABLES = (
    "claim_provenance",
    "sources",
    "findings",
    "ruled_out",
    "memories",
    "investigation_events",
)


def _two_key_store():
    """The local-admin connection the `am teams` / `am keys mint` verbs use.

    Same seam as the CLI's ``_local_store``: AGENTS_MEMORY_DSN (environment or
    secrets.env fallback via resolve_dsn), pinned search_path, short connect
    timeout. The SQL below is still schema-qualified everywhere — the pinned
    search_path mirrors the CLI; the qualification is defence in depth.
    """
    import sqlalchemy as sa

    from extensions.memory._dsn import APP_DSN_ENV, resolve_dsn

    url = resolve_dsn(APP_DSN_ENV)
    return sa.create_engine(
        url,
        future=True,
        connect_args={"options": "-csearch_path=agents_memory", "connect_timeout": 5},
    )


def _ragflow_admin_request(
    method: str, path: str, *, require_dataset_list: bool = False, **kwargs
) -> dict:
    """One authenticated RAGFlow REST call for the smoke's own probes/cleanup.

    Client-side, same spirit as _delete_document_via_rest: the MCP corpus
    tools intentionally have no dataset delete verb.
    """
    import httpx

    base = os.environ.get(RAGFLOW_BASE_ENV, RAGFLOW_DEFAULT_BASE).rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ[RAGFLOW_KEY_ENV]}"}
    resp = httpx.request(method, f"{base}/api/v1{path}", headers=headers, timeout=30, **kwargs)
    resp.raise_for_status()
    if require_dataset_list and (error := dataset_list_error(resp)):
        raise RuntimeError(error)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(data.get("message") or f"RAGFlow {method} {path} failed")
    return data


def _two_key_skip_reason() -> str | None:
    """Why the two-key section must skip today, or None when it can run.

    The section needs the local admin DSN (seeding + the membership delete)
    and a reachable RAGFlow (the team writes auto-create the team corpus
    dataset, which the cleanup then deletes). Anything less => a printed skip
    reason, so CI without the live stack stays green.
    """
    from sqlalchemy import text

    try:
        engine = _two_key_store()
    except RuntimeError as exc:  # DSN unresolvable (env and secrets.env)
        return f"local admin DSN unavailable ({type(exc).__name__})"
    try:
        with engine.connect() as conn:
            # The 0005 team tables are the section's load-bearing schema; when
            # they are absent the stack was never provisioned for teams.
            conn.execute(text("SELECT 1 FROM agents_memory.teams WHERE false"))
    except Exception as exc:  # store down, or schema not migrated
        return f"local admin DSN unreachable or teams schema missing ({type(exc).__name__})"
    finally:
        engine.dispose()
    if not os.environ.get(RAGFLOW_KEY_ENV):
        return f"{RAGFLOW_KEY_ENV} is not exported"
    try:
        _ragflow_admin_request(
            "GET", "/datasets", params={"page": 1, "page_size": 1}, require_dataset_list=True
        )
    except Exception as exc:  # RAGFlow presence probe
        return f"RAGFlow unreachable ({type(exc).__name__})"
    return None


def _seed_two_key_team() -> dict:
    """Create the run's team: team + owner membership + team key in ONE
    transaction, mirroring `am teams create` + `am keys mint --local --team`.
    mint_key's per-sub cap and the 0005 trigger both apply — the seed is the
    honest mint path, not a raw INSERT. Returns the descriptor the sessions
    and the cleanup share.
    """
    from extensions.memory import keymint, teams

    member = str(uuid.uuid4())  # GoTrue-sub-shaped member identity
    engine = _two_key_store()
    try:
        with engine.begin() as conn:
            team_row = teams.create_team(
                conn,
                display_name=f"smoke-two-key {TWO_KEY_NONCE}",
                created_by=member,
            )
            plaintext, key_id = keymint.mint_key(
                conn,
                sub=member,
                tenant=team_row["tenant"],
                user=member,
                label=f"smoke-two-key-{TWO_KEY_NONCE}",
                tenant_origin="team",
            )
    finally:
        engine.dispose()
    return {
        "team": team_row["tenant"],
        "member": member,
        "key_id": key_id,
        "api_key": plaintext,
    }


def _remove_two_key_membership(seed: dict) -> None:
    """The T4 revocation step: delete the membership row through the same
    admin seam. Direct DELETE on purpose — `teams.remove_member` refuses a
    team's last owner (T12), but the smoke IS the admin here and must model
    a member being removed."""
    from sqlalchemy import text

    engine = _two_key_store()
    try:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM agents_memory.memberships WHERE tenant = :t AND user_id = :u"),
                {"t": seed["team"], "u": seed["member"]},
            )
            # The 0006 memberships-audit trigger writes a backstop
            # membership_events row on the memberships DELETE itself — sweep
            # it now (by tenant) so the run's residue stays 0.
            conn.execute(
                text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
                {"t": seed["team"]},
            )
    finally:
        engine.dispose()


def _cleanup_two_key(seed: dict) -> dict:
    """Airtight delete of everything the two-key section seeded, plus a
    best-effort delete of the team's bound datasets. Runs in finally:
    an assertion failure above must not strand rows. Returns a residue
    summary (per-table row counts for the team tenant, scope_datasets rows and
    bound datasets still in RAGFlow).
    """
    from sqlalchemy import text

    residue: dict = {"team": seed["team"]}
    engine = _two_key_store()
    try:
        with engine.begin() as conn:
            bound_ids = drop_scope_datasets(conn, [seed["team"]])
            # Capture the claim_content rows OUR tenant referenced BEFORE the
            # projections drop, so the orphan pass below can only touch ours.
            content_ids = [
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT content_id FROM agents_memory.memories "
                        "WHERE tenant = :t AND content_id IS NOT NULL "
                        "UNION "
                        "SELECT content_id FROM agents_memory.claim_provenance "
                        "WHERE tenant = :t AND content_id IS NOT NULL"
                    ),
                    {"t": seed["team"]},
                )
            ]
            for table in _TWO_KEY_TABLES:
                conn.execute(
                    text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                    {"t": seed["team"]},
                )
            if content_ids:
                # Orphans only: never touch a claim_content row that any
                # surviving claim_provenance or memories row still references.
                conn.execute(
                    text(
                        "DELETE FROM agents_memory.claim_content c "
                        "WHERE c.id = ANY(:ids) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
                        "                WHERE p.content_id = c.id) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
                        "                WHERE m.content_id = c.id)"
                    ),
                    {"ids": content_ids},
                )
            conn.execute(
                text("DELETE FROM agents_memory.api_keys WHERE tenant = :t"),
                {"t": seed["team"]},
            )
            conn.execute(
                text("DELETE FROM agents_memory.memberships WHERE tenant = :t"),
                {"t": seed["team"]},
            )
            # The 0006 memberships-audit trigger writes a backstop
            # membership_events row on the memberships DELETE itself, so the
            # events sweep must come AFTER it (and before the team row drops).
            conn.execute(
                text("DELETE FROM agents_memory.membership_events WHERE tenant = :t"),
                {"t": seed["team"]},
            )
            conn.execute(
                text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                {"t": seed["team"]},
            )
        with engine.connect() as conn:
            for table in (
                "teams",
                "memberships",
                "membership_events",
                "api_keys",
                *_TWO_KEY_TABLES,
            ):
                residue[table] = conn.execute(
                    text(f"SELECT COUNT(*) FROM agents_memory.{table} WHERE tenant = :t"),
                    {"t": seed["team"]},
                ).scalar()
            # RAGFlow is best effort inside the helpers; a dataset that could not
            # be deleted or checked shows up as bound_datasets_left.
            residue.update(scope_dataset_residue(conn, [seed["team"]], bound_ids))
    finally:
        engine.dispose()
    return residue


async def two_key_team_session(team_api_key: str) -> dict:
    """TEAM session: the seeded team key drives real team-scope writes over
    stdio — the shared team scope must be live end to end (tool surface,
    general memory, investigation round-trip)."""
    out = {}
    async with (
        stdio_client(_server_params(team_api_key)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        out["tool_order"] = await _assert_tool_order(session)

        r = await session.call_tool(
            "remember",
            {
                "text": TWO_KEY_MEMORY_TEXT,
                "kind": "fact",
                "namespace": TWO_KEY_TEAM_NS,
                "thread_id": TWO_KEY_TEAM_THREAD,
                "tags": {"smoke": "two-key", "nonce": TWO_KEY_NONCE},
            },
        )
        remembered = _check_no_error("two-key remember", _content_to_obj(r))
        out["remember"] = {
            "memory_id": remembered.get("memory_id"),
            "namespace": remembered.get("namespace"),
            "thread_id": remembered.get("thread_id"),
        }

        r = await session.call_tool(
            "recall_memory",
            {
                "contains": TWO_KEY_NONCE,
                "namespace": TWO_KEY_TEAM_NS,
                "thread_id": TWO_KEY_TEAM_THREAD,
            },
        )
        recall = _check_no_error("two-key recall", _content_to_obj(r))
        memories = recall.get("memories") or []
        if not any(TWO_KEY_NONCE in str(m.get("content") or "") for m in memories):
            raise SystemExit(
                "two-key: the team key's recall did not return the memory the "
                f"same key just remembered: {json.dumps(recall)[:400]}"
            )
        out["recall"] = {"returned": len(memories), "remembered_found": True}

        r = await session.call_tool(
            "start_investigation",
            {
                "investigation_id": TWO_KEY_INVESTIGATION_ID,
                "title": f"two-key smoke investigation {TWO_KEY_NONCE}",
            },
        )
        out["start_investigation"] = _check_no_error(
            "two-key start_investigation", _content_to_obj(r)
        )

        r = await session.call_tool(
            "record_finding",
            {
                "investigation_id": TWO_KEY_INVESTIGATION_ID,
                "summary": TWO_KEY_FINDING_SUMMARY,
                "detail": {"smoke": "two-key", "nonce": TWO_KEY_NONCE},
                "status": "open",
            },
        )
        out["record_finding"] = _check_no_error("two-key record_finding", _content_to_obj(r))

        r = await session.call_tool(
            "recall_investigation",
            {
                "investigation_id": TWO_KEY_INVESTIGATION_ID,
            },
        )
        recalled = _check_no_error("two-key recall_investigation", _content_to_obj(r))
        # The finding is open with no citations, so its summary must appear
        # verbatim in one of the compressed-envelope axes.
        if TWO_KEY_NONCE not in json.dumps(recalled):
            raise SystemExit(
                "two-key: recall_investigation lost the finding the team key "
                f"just recorded: {json.dumps(recalled)[:400]}"
            )
        out["recall_investigation"] = {"finding_found": True}

        # Let the best-effort RAGFlow projection (see
        # TWO_KEY_INDEX_SETTLE_SECONDS) finish creating the team corpus
        # dataset before this process — and its worker thread — exits.
        await asyncio.sleep(TWO_KEY_INDEX_SETTLE_SECONDS)
        out["index_settle_s"] = TWO_KEY_INDEX_SETTLE_SECONDS
    return out


async def two_key_personal_session(personal_api_key: str) -> dict:
    """PERSONAL session: the demo personal key — a SEPARATE stdio connection —
    must NOT see the team-scope memory the team key wrote. all_threads=true
    spans every namespace the personal identity owns; the boundary it must
    never cross is the team tenant."""
    out = {}
    async with (
        stdio_client(_server_params(personal_api_key)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        out["tool_order"] = await _assert_tool_order(session)

        r = await session.call_tool(
            "recall_memory",
            {"contains": TWO_KEY_NONCE, "all_threads": True},
        )
        recall = _check_no_error("two-key personal recall", _content_to_obj(r))
        memories = recall.get("memories") or []
        leaked = [m for m in memories if TWO_KEY_NONCE in json.dumps(m)]
        if leaked:
            raise SystemExit(
                "two-key ISOLATION LEAK: the personal key recalls the team-scope "
                f"memory: {json.dumps(leaked)[:400]}"
            )
        out["recall"] = {"returned": len(memories), "team_memory_visible": False}
    return out


async def two_key_removed_member_session(team_api_key: str) -> dict:
    """REMOVED session: after the membership row was deleted, the still-active
    team key's next call must collapse to the closed WORKSPACE_NOT_AVAILABLE
    envelope (the T4 request-time exchange) — never a traceback."""
    out = {}
    async with (
        stdio_client(_server_params(team_api_key)) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        r = await session.call_tool(
            "recall_memory",
            {"contains": TWO_KEY_NONCE},
        )
        obj = _content_to_obj(r)
        if (obj.get("error") or {}).get("code") != "WORKSPACE_NOT_AVAILABLE":
            raise SystemExit(
                "two-key: the removed member's team key expected the closed "
                f"WORKSPACE_NOT_AVAILABLE envelope, got: {json.dumps(obj)[:400]}"
            )
        if "Traceback" in json.dumps(obj):
            raise SystemExit(
                "two-key: the removed member's envelope carries a traceback: "
                f"{json.dumps(obj)[:400]}"
            )
        out["not_found_envelope"] = obj["error"]
    return out


async def two_key_scenario(personal_api_key: str) -> dict:
    """Run the M4 two-key pass. Returns {"status": "skipped", "reason": ...}
    when the live stack is unavailable; cleanup + the residue summary line run
    even when an assertion above fails."""
    skip = _two_key_skip_reason()
    if skip is not None:
        print(f"TWO-KEY SKIP: {skip}")
        return {"status": "skipped", "reason": skip}
    seed = _seed_two_key_team()
    print(
        f"TWO-KEY: seeded team {seed['team']} "
        f"(member {seed['member'][:8]}…, key {seed['key_id'][:8]}…)"
    )
    try:
        team_session = await two_key_team_session(seed["api_key"])
        personal_session = await two_key_personal_session(personal_api_key)
        _remove_two_key_membership(seed)
        removed_session = await two_key_removed_member_session(seed["api_key"])
        return {
            "status": "passed",
            "team": seed["team"],
            "team_session": team_session,
            "personal_session": personal_session,
            "removed_member_session": removed_session,
        }
    finally:
        residue = _cleanup_two_key(seed)
        print("TWO-KEY RESIDUE: " + json.dumps(residue, sort_keys=True))


async def main() -> None:
    # API_KEY is the documented variable (README tier b); DEMO_KEY is kept as a
    # legacy fallback solely for the M4 gate's seeding (gate_four_surface_matrix.py).
    api_key = os.environ.get("AGENTS_MEMORY_API_KEY") or os.environ.get("AGENTS_MEMORY_DEMO_KEY")
    if not api_key:
        # SystemExit text goes to stderr — stdout stays reserved for the JSON report.
        raise SystemExit(
            "AGENTS_MEMORY_API_KEY not set in env. Nothing seeds a key — mint one "
            "directly over AGENTS_MEMORY_DSN and export the plaintext as "
            "AGENTS_MEMORY_API_KEY:\n"
            "    set -a; . secrets.env; set +a\n"
            "    am keys mint --local --identity <name>   # plaintext prints once; "
            "paste it into secrets.env"
        )
    if not os.environ.get("AGENTS_MEMORY_DSN"):
        raise SystemExit("AGENTS_MEMORY_DSN not set in env (source secrets.env)")

    corpus_mode = _resolve_corpus_mode()

    s1 = await session1(api_key)
    s2 = await session2(api_key)
    if corpus_mode == "live":
        corpus = await corpus_session_live(api_key)
    else:
        corpus = await corpus_session_degraded(api_key)
    two_key = await two_key_scenario(api_key)

    print(
        json.dumps(
            {
                "investigation_id": INVESTIGATION_ID,
                "tenant": "pilot",
                "user": "owner",
                "corpus_mode": corpus_mode,
                "credential_args_in_schema": s1["credential_args_in_schema"],
                "instructions": s1["instructions"],
                "tools_list": s1["tool_order"],
                "forget_by_id": s1["forget_by_id"],
                "alias_list_my_teams": s1["alias_list_my_teams"],
                "session1": s1,
                "session2": s2,
                "corpus": corpus,
                "two_key": two_key,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
