#!/usr/bin/env python3
"""Live gate — team corpus retention (2026-09-29 T2).

What this gate proves (live, against the real Postgres store + real RAGFlow):
a team retention policy now covers the team corpus, not just the memories
projection. An owner sets a 30-day window; the corpus document that outlives
it is REST-deleted from the team dataset BEFORE its audit event lands, one
``corpus_retention_purged`` ledger event is appended per purged document
(idempotency key ``retention:<dataset_id>:<document_id>``), the
``memory_retention_enforced`` summary carries ``corpus_purged`` /
``corpus_failures``, the dataset itself always survives, a fresh corpus
document survives a real-clock enforce, a rerun is a no-op (no duplicate
audit events), a team without a policy is a pure no-op that never even
enumerates the corpus (no dataset is minted as a side effect), and the
cleanup leaves ZERO residue in the store AND in RAGFlow.

The honest age mechanism (locked design, resolved against the real API):
  * Age basis is RAGFlow document ``create_time`` — the wedge holds no
    corpus-document table, so RAGFlow's ingest timestamp is the only
    truthful age basis (ingest time, not source-document time).
  * RAGFlow ``create_time`` is server-set at upload and NOT writable: the
    vendored v0.27.2 update endpoint (``PUT /datasets/{id}/documents/{doc_id}``,
    ``document_api.update_document`` / ``UpdateDocumentReq``) accepts only
    name / parser_config / chunk_method / enabled / meta_fields / pipeline_id.
    Faking timestamps in RAGFlow's own tables is forbidden by the locked
    design, and no wedge-side corpus timestamp exists to backdate.
  * Therefore the gate uses the lead-authorized threshold injection AT THE
    ENFORCE CALL: ``enforce_team_retention(..., reference_time=...)`` is a
    deterministic-clock seam (live gates only; the CLI never passes it).
    Document A, uploaded at real time T0 with a genuine RAGFlow create_time,
    is purged by an enforce run whose reference clock is T0 + 40 days: the
    age comparison runs for real against the genuine create_time — the
    document IS 40 days old relative to that reference, honestly past the
    30-day window. Every RAGFlow interaction (upload, create_time,
    enumeration, REST delete, live search) is REAL; only the clock is
    injected.
  * Document B is uploaded AFTER that run and must survive a REAL-CLOCK
    enforce driven through the production CLI surface — proving fresh
    survival and rerun idempotency with no injection at all. (Two documents
    uploaded within the same minute cannot be split by any single honest
    clock — their real create_times are seconds apart — so the gate proves
    "expired purged" and "fresh survives" as two enforce runs over a
    monotonically growing corpus; the final state has exactly the expired
    document gone and the fresh one present.)
  * Deviation from the M6 gate shape, recorded: the injected-clock run calls
    ``enforce_team_retention`` in-process (the exact function the CLI's
    ``teams retention enforce`` invokes, over the same Engine + live index)
    because the CLI deliberately exposes no clock seam — a synthetic-clock
    flag on an operator-facing compliance verb would be a footgun. Every
    other enforce leg below goes through the CLI.

Run it (from anywhere — the gate derives the repo root from its own path):

    source scripts/secrets.sh
    export RAGFLOW_API_KEY=$(psql ... api_token ...)   # see docs/usage
    .venv/bin/python scripts/ci/gate_team_corpus_retention.py

Requirements: AGENTS_MEMORY_DSN (local admin DML seam; the gate seeds and
cleans through the same store the CLI uses) and RAGFLOW_API_KEY (the corpus
legs run live and the dataset cleanup needs it), plus a reachable RAGFlow at
RAGFLOW_BASE_URL (default http://127.0.0.1:9380). A missing or unreachable
live stack prints one `SKIP: <reason>` line and exits 0; an HTTP/API rejection
from a configured RAGFlow target prints `FAIL` and exits 1. A failed check
also exits 1.

Cleanup contract: the harness's committed FK-safe sweep (projections first,
memberships BEFORE membership_events, team_policies to_regclass-guarded,
teams last; RAGFlow datasets deleted via the HTTP API) with a zero-residue
report covering the store AND RAGFlow.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import sqlalchemy as sa

from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
from scripts.ci.realuser import harness as H

GATE = "gate_team_corpus_retention"
DAYS = 30
# Stored-content-only phrases (never sent as the query itself): the search
# response echoes the query, so assertions key on phrases that can only
# appear inside stored chunks.
PHRASE_A = "anachronistic gearbox torque spec"
PHRASE_B = "brand-new sextant commissioning record"


def _key_mint_summary(value: str) -> str:
    """Describe a one-time minted key without putting the credential in logs."""
    return f"present={bool(value)} expected_prefix={isinstance(value, str) and value.startswith('sk_am_')}"

_parse_deadline_s = 240.0
_parse_poll_s = 3.0
_search_deadline_s = 90.0
_search_poll_s = 2.0


def _dataset_exists(tenant: str) -> bool:
    import httpx

    key = os.environ["RAGFLOW_API_KEY"]
    resp = httpx.get(
        f"{H.RF_BASE}/api/v1/datasets",
        headers={"Authorization": f"Bearer {key}"},
        params={"name": f"agent-memory::{tenant}"},
        timeout=30,
    )
    return bool(resp.json().get("data") or [])


def _ledger(engine: sa.Engine, tenant: str, verb: str) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text(
                "SELECT investigation_id, user_id, payload, idempotency_key "
                "FROM agents_memory.investigation_events "
                "WHERE tenant = :t AND verb = :v ORDER BY created_at"
            ),
            {"t": tenant, "v": verb},
        ).all()
    return [
        {
            "investigation_id": str(r[0]),
            "user_id": r[1],
            "payload": r[2],
            "idempotency_key": r[3],
        }
        for r in rows
    ]


async def _upload_parse_searchable(filename: str, prose: str, team_key: str) -> tuple[str, str]:
    """corpus_upload -> corpus_parse -> DONE -> searchable. Returns (document_id, dataset_id)."""
    async with H.mcp_session(team_key) as mcp:
        upload = await mcp.call(
            "corpus_upload",
            {
                "filename": filename,
                "content_base64": base64.b64encode(prose.encode("utf-8")).decode("ascii"),
            },
        )
        document = upload.get("document") or {}
        document_id = str(document.get("document_id", ""))
        dataset_id = str(upload.get("dataset_id", ""))
        H.check(
            GATE_CTX,
            f"corpus_upload {filename} -> team dataset (UNPARSED)",
            not upload.get("degraded") and bool(document_id) and bool(dataset_id),
            json.dumps(upload)[:200],
        )
        parsed = await mcp.call("corpus_parse", {"document_id": document_id})
        run = parsed.get("run")
        chunk_count = int(parsed.get("chunk_count") or 0)
        deadline = time.monotonic() + _parse_deadline_s
        while run not in ("DONE", "FAIL", "CANCEL") and time.monotonic() < deadline:
            await asyncio.sleep(_parse_poll_s)
            listing = await mcp.call(
                "corpus_documents", {"dataset_id": dataset_id, "page_size": 10}
            )
            row = next(
                (
                    d
                    for d in listing.get("documents", [])
                    if str(d.get("document_id")) == document_id
                ),
                None,
            )
            run = str((row or {}).get("run", "RUNNING"))
            chunk_count = int((row or {}).get("chunk_count") or chunk_count)
        H.check(
            GATE_CTX,
            f"corpus_parse {filename} -> DONE with real chunks",
            run == "DONE" and chunk_count >= 1,
            f"run={run} chunk_count={chunk_count}",
        )
    return document_id, dataset_id


async def _search_phrase(team_key: str, nonce: str) -> list[str]:
    """search_corpus for the nonce; returns normalized snippets (results only —
    never the response echo)."""
    async with H.mcp_session(team_key) as mcp:
        found = await mcp.call(
            "search_corpus", {"query": nonce, "top_k": 5}
        )
        results = found.get("results") or []
        return [" ".join(str(r.get("snippet") or "").split()) for r in results]


def _wait_phrase(team_key: str, phrase: str, nonce: str, *, expect: bool) -> bool:
    deadline = time.monotonic() + _search_deadline_s
    while time.monotonic() < deadline:
        snippets = H.run_async(_search_phrase(team_key, nonce))
        hit = any(phrase in s for s in snippets)
        if hit == expect:
            return True
        time.sleep(_search_poll_s)
    return False


def _workbench_verify_post_purge(team_key: str, nonce: str) -> dict[str, bool | int]:
    """Use the real Workbench UI to verify post-purge corpus search."""
    from playwright.sync_api import sync_playwright

    base = os.environ.get("WORKBENCH_BASE_URL", "http://127.0.0.1:18080").rstrip("/")
    chrome = os.environ.get("RAGFLOW_BROWSER_PATH", "/usr/bin/google-chrome")
    checks: dict[str, bool | int] = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=chrome, headless=True, args=["--no-sandbox"]
        )
        page = browser.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(type(error).__name__))
        page.goto(f"{base}/workbench", wait_until="domcontentloaded", timeout=60_000)
        page.locator("#access-key").fill(team_key)
        page.get_by_role("button", name="Connect").click()
        page.locator("#workspace").wait_for(state="visible", timeout=20_000)

        page.get_by_role("button", name="Documents").click()
        page.get_by_role("button", name="Search documents").click()
        page.locator('[name="query"]').fill(f"{PHRASE_A} {nonce}")
        page.get_by_role("button", name="Run").click()
        page.get_by_text("Completed.", exact=True).wait_for(timeout=90_000)
        result_text = page.locator("#result").inner_text()
        result_items = page.locator("#result ul li").all_inner_texts()
        checks["expired_marker_absent_from_workbench_search"] = all(
            PHRASE_A not in item for item in result_items
        )
        checks["search_results_were_empty"] = (
            not result_items and "No records found." in result_text
        )
        checks["page_errors"] = len(page_errors)
        browser.close()
    return checks


GATE_CTX: H.Ctx  # set in main(); module-level so async helpers can check()


def main() -> int:
    global GATE_CTX

    verdict, detail = H.preflight()
    if verdict != "ok":
        print(f"{verdict.upper()}: {detail}")
        return 0 if verdict == "skip" else 1

    engine = sa.create_engine(to_sqlalchemy_url(os.environ[APP_DSN_ENV]))
    GATE_CTX = H.Ctx(nonce=uuid.uuid4().hex[:8], engine=engine)
    ctx = GATE_CTX
    nonce = ctx.nonce
    print(f"{GATE}: nonce={nonce}")

    team_id: str | None = None
    team_nopolicy: str | None = None
    team_key: str | None = None
    owner_sub: str | None = None
    doc_a_id = ""
    ds_id = ""
    aborted = False

    try:
        # --- personas + teams via the documented bootstrap (CLI only) -------
        owner_sub, team_key = H.mint_personal(ctx, "t2gate")
        rc, out, err = H.cli(
            "teams", "create", "--local", "--name", f"T2Gate-{nonce}",
            "--created-by", owner_sub, "--json",
        )
        team_id = str((out or {}).get("team", ""))
        H.check(ctx, "teams create (owner) -> team id", rc == 0 and team_id.startswith("team_"), err[:200])
        H.register_team(ctx, team_id)

        rc, out, err = H.cli(
            "teams", "create", "--local", "--name", f"T2GateNoPol-{nonce}",
            "--created-by", owner_sub, "--json",
        )
        team_nopolicy = str((out or {}).get("team", ""))
        H.check(ctx, "teams create (no-policy) -> team id",
                rc == 0 and team_nopolicy.startswith("team_"), err[:200])
        H.register_team(ctx, team_nopolicy)

        rc, out, err = H.cli(
            "keys", "mint", "--local", "--identity", owner_sub, "--team", team_id, "--json"
        )
        team_key = str((out or {}).get("api_key", ""))
        H.check(
            ctx,
            "keys mint --team (owner team key)",
            rc == 0 and team_key.startswith("sk_am_"),
            _key_mint_summary(team_key),
        )

        # --- corpus document A: real upload + parse + searchable -------------
        prose_a = (
            f"Retention gate memorandum {nonce}: the {PHRASE_A} circulated in "
            "March is obsolete — discard it before the spring overhaul."
        )
        doc_a_id, ds_id = H.run_async(
            _upload_parse_searchable(f"t2gate-a-{nonce}.md", prose_a, team_key)
        )
        H.check(
            ctx, "document A searchable in the team corpus before enforce",
            _wait_phrase(team_key, PHRASE_A, nonce, expect=True),
            f"doc_a={doc_a_id} ds={ds_id}",
        )

        # --- owner sets the 30-day window AFTER the upload ------------------
        rc, out, err = H.cli(
            "teams", "retention", "set", team_id, "--days", str(DAYS),
            "--by", owner_sub, "--local", "--json",
        )
        H.check(
            ctx, "owner sets the 30-day retention window",
            rc == 0 and (out or {}).get("retention_days") == DAYS
            and (out or {}).get("set_by") == owner_sub,
            err[:200] + json.dumps(out)[:200],
        )

        # --- enforce run 1: injected reference clock purges document A ------
        # Honest mechanism, recorded in the module docstring: A's RAGFlow
        # create_time is genuine; the enforce call's reference clock is the
        # only injected input, and A is genuinely 40 days older than the
        # 30-day window relative to it.
        from extensions.memory import retention
        from extensions.memory.ragflow_index import RagflowIndex
        from extensions.memory.repo import MemoryRepo

        index = RagflowIndex.from_env(bindings=MemoryRepo(engine))
        H.check(ctx, "live RAGFlow index available (not no-op)", not index.is_noop, "")
        reference = datetime.now(UTC) + timedelta(days=DAYS + 10)
        summary1 = retention.enforce_team_retention(
            engine, index, team=team_id, actor=owner_sub, reference_time=reference
        )
        H.check(
            ctx,
            "enforce (reference clock) purges exactly the expired corpus document",
            summary1["retention_days"] == DAYS
            and summary1["corpus_purged"] == 1
            and summary1["corpus_failures"] == 0
            and summary1["purged"] == 0
            and summary1["index_noop"] is False,
            json.dumps(summary1)[:300],
        )
        H.check(
            ctx, "document A gone from live search_corpus after enforce",
            _wait_phrase(team_key, PHRASE_A, nonce, expect=False),
            f"doc_a={doc_a_id}",
        )
        H.check(
            ctx, "the team dataset itself SURVIVES the purge",
            _dataset_exists(team_id),
            f"ds={ds_id}",
        )

        purged_events = _ledger(engine, team_id, "corpus_retention_purged")
        ok_purged = (
            len(purged_events) == 1
            and purged_events[0]["idempotency_key"] == f"retention:{ds_id}:{doc_a_id}"
            and purged_events[0]["payload"].get("dataset_id") == ds_id
            and purged_events[0]["payload"].get("document_id") == doc_a_id
            and "create_time" in purged_events[0]["payload"]
        )
        H.check(
            ctx, "one corpus_retention_purged audit event (retention:<ds>:<doc> key)",
            ok_purged, json.dumps(purged_events)[:300],
        )
        summaries = _ledger(engine, team_id, "memory_retention_enforced")
        H.check(
            ctx, "summary event carries corpus_purged/corpus_failures",
            len(summaries) == 1
            and summaries[0]["payload"].get("corpus_purged") == 1
            and summaries[0]["payload"].get("corpus_failures") == 0
            and summaries[0]["payload"].get("actor") == owner_sub
            and summaries[0]["investigation_id"] == purged_events[0]["investigation_id"],
            json.dumps(summaries)[:300],
        )

        # --- the required post-purge browser leg ----------------------------
        ui_checks = _workbench_verify_post_purge(team_key, nonce)
        H.check(
            ctx, "Workbench search does not return the purged unique corpus marker",
            ui_checks.get("expired_marker_absent_from_workbench_search") is True
            and ui_checks.get("search_results_were_empty") is True
            and ui_checks.get("page_errors") == 0,
            json.dumps(ui_checks),
        )

        # --- corpus document B: uploaded after run 1 ------------------------
        prose_b = (
            f"Retention gate addendum {nonce}: the {PHRASE_B} was ratified "
            "this morning and must stay searchable for the whole season."
        )
        doc_b_id, ds_b = H.run_async(
            _upload_parse_searchable(f"t2gate-b-{nonce}.md", prose_b, team_key)
        )
        H.check(ctx, "document B lands in the SAME team dataset", ds_b == ds_id, f"{ds_b} vs {ds_id}")
        H.check(
            ctx, "document B searchable alongside the purged document's ghost",
            _wait_phrase(team_key, PHRASE_B, nonce, expect=True),
            f"doc_b={doc_b_id}",
        )

        # --- enforce run 2: REAL CLOCK via the production CLI ----------------
        rc, out, err = H.cli(
            "teams", "retention", "enforce", team_id,
            "--by", owner_sub, "--local", "--json",
        )
        H.check(
            ctx, "CLI rerun (real clock) purges 0 — fresh document survives",
            rc == 0 and (out or {}).get("corpus_purged") == 0
            and (out or {}).get("corpus_failures") == 0
            and (out or {}).get("purged") == 0,
            err[:200] + json.dumps(out)[:300],
        )
        H.check(
            ctx, "document B still searchable after the real-clock rerun",
            _wait_phrase(team_key, PHRASE_B, nonce, expect=True),
            f"doc_b={doc_b_id}",
        )
        H.check(
            ctx, "the team dataset still survives",
            _dataset_exists(team_id),
            f"ds={ds_id}",
        )
        purged_events_2 = _ledger(engine, team_id, "corpus_retention_purged")
        summaries_2 = _ledger(engine, team_id, "memory_retention_enforced")
        H.check(
            ctx, "rerun writes no duplicate corpus audit events",
            len(purged_events_2) == 1 and len(summaries_2) == 2,
            f"purged={len(purged_events_2)} summaries={len(summaries_2)}",
        )

        # --- no-policy team: pure no-op, no corpus enumeration ---------------
        rc, out, err = H.cli(
            "teams", "retention", "enforce", team_nopolicy,
            "--by", owner_sub, "--local", "--json",
        )
        H.check(
            ctx, "no-policy enforce via CLI is a pure no-op summary",
            rc == 0 and (out or {}).get("retention_days") is None
            and (out or {}).get("purged") == 0
            and (out or {}).get("corpus_purged") == 0,
            err[:200] + json.dumps(out)[:300],
        )
        H.check(
            ctx, "no-policy team: NOTHING written to the ledger",
            _ledger(engine, team_nopolicy, "memory_retention_enforced") == []
            and _ledger(engine, team_nopolicy, "corpus_retention_purged") == [],
            "",
        )
        H.check(
            ctx, "no-policy team: no corpus enumeration side effect (no dataset minted)",
            not _dataset_exists(team_nopolicy),
            f"team={team_nopolicy}",
        )

    except SystemExit:
        aborted = True  # a FAIL already recorded; the finally below still sweeps
    except Exception as exc:  # unexpected crash -> recorded FAIL, never a traceback
        aborted = True
        ctx.checks.append(
            {"check": "gate run (unexpected exception)", "ok": False,
             "detail": f"{type(exc).__name__}: {exc}"}
        )
        print(f"FAIL  gate run — {type(exc).__name__}: {exc}")
    finally:
        try:
            H.final_cleanup(ctx)
        except Exception as exc:  # cleanup failure is itself a FAIL
            ctx.checks.append(
                {"check": "final_cleanup", "ok": False,
                 "detail": f"{type(exc).__name__}: {exc}"}
            )
            print(f"FAIL  final_cleanup — {type(exc).__name__}: {exc}")
        residue_ok = H.residue_report(ctx)
        engine.dispose()

    bad = [c for c in ctx.checks if not c["ok"]]
    status = "failed" if (bad or not residue_ok or aborted) else "passed"
    report = {
        "gate": GATE,
        "status": status,
        "team": team_id,
        "team_nopolicy": team_nopolicy,
        "passed": len(ctx.checks) - len(bad),
        "total": len(ctx.checks),
        "checks": ctx.checks,
    }
    print("GATE REPORT: " + json.dumps(report, sort_keys=True))
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
