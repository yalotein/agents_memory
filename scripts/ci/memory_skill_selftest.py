"""Live selftest for the agents-memory Skill driver (moved out of ``memory_client.py``).

Mints a throwaway ``sk_am_`` key, runs a write session and a separate read
session through the Skill's ``MemorySession`` (a real ``python -m agents_memory.memory
mcp serve`` subprocess) against the real Postgres, asserts each memory verb, then
removes its rows with clearly marked test-only direct SQL scoped to the run-unique
``selftest`` identity. The plaintext key only travels in the server's environment
and is never printed. Run: ``.venv/bin/python scripts/ci/memory_skill_selftest.py``.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the app root: ``scripts.ci`` imports

from scripts.ci.memory_skill_selftest_support import (
    MemorySession,
    _call_step,
    _honest_retrieval,
    _mint_selftest_key,
    _recall_text,
    _record,
    _resolve_app_dsn,
    _resolve_owner_dsn,
    _run_cleanup,
    _session_env,
)

SELFTEST_TITLE = "memory skill selftest (throwaway)"
SELFTEST_CLAIM = "selftest claim: the coupling reads on the 2019 manual"
SELFTEST_QUOTE = "the model Y19 employs a rotary coupling between drive and output stages"
SELFTEST_FINDING = "selftest finding: the 2019 manual is prior art for the claim"
SELFTEST_DIRECTION = "selftest direction: design-around via magnetic coupling"
SELFTEST_NOTE = "selftest note: prefer pytest for the wedge test suite"
SELFTEST_NOTE_NS = "selftest-ns"
SELFTEST_NOTE_THREAD = "selftest-thread"


async def _selftest_roundtrip(plaintext: str, steps: list[tuple[str, bool, str]]) -> str | None:
    """Write session, then a SEPARATE read session (a fresh server subprocess),
    so a green run proves the rows persisted to Postgres — not to process state.
    Returns the investigation id, or None if ``start`` never succeeded.
    """
    inv_id: str | None = None
    prov_id: str | None = None
    memory_id: str | None = None

    async with MemorySession(env=_session_env(plaintext)) as session:
        obj = await _call_step(
            steps, "list-baseline", session, "list_investigations", {}
        )
        if obj is not None:
            rows = obj.get("investigations") or []
            _record(
                steps,
                "list-baseline",
                len(rows) == 0,
                f"{len(rows)} investigations for the fresh throwaway identity",
            )

        obj = await _call_step(
            steps, "list-my-teams", session, "list_workspaces", {}
        )
        if obj is not None:
            rows = [w for w in obj.get("workspaces") or [] if w.get("kind") == "team"]
            _record(
                steps,
                "list-my-teams",
                len(rows) == 0,
                f"{len(rows)} team(s) for the fresh throwaway identity",
            )

        obj = await _call_step(
            steps,
            "start",
            session,
            "start_investigation",
            {"title": SELFTEST_TITLE},
        )
        if obj is not None:
            raw = str(obj.get("investigation_id") or "")
            try:
                inv_id = str(uuid.UUID(raw))
                started_ok = True
            except ValueError:
                started_ok = False
            _record(
                steps,
                "start",
                started_ok,
                f"server-minted investigation_id={raw or '<missing>'} title={obj.get('title')!r}",
            )
        if inv_id is None:
            return None

        args = {"investigation_id": inv_id}
        obj = await _call_step(
            steps,
            "record-finding",
            session,
            "record_finding",
            {**args, "summary": SELFTEST_FINDING, "status": "open"},
        )
        if obj is not None:
            _record(
                steps,
                "record-finding",
                obj.get("summary") == SELFTEST_FINDING and obj.get("status") == "open",
                f"summary echoed, status={obj.get('status')!r}",
            )

        obj = await _call_step(
            steps,
            "record-ruled-out",
            session,
            "record_ruled_out",
            {**args, "direction": SELFTEST_DIRECTION, "reason": "fails the torque spec"},
        )
        if obj is not None:
            _record(
                steps,
                "record-ruled-out",
                obj.get("direction") == SELFTEST_DIRECTION,
                f"direction echoed: {obj.get('direction')!r}",
            )

        obj = await _call_step(
            steps,
            "record-provenance",
            session,
            "record_claim_provenance",
            {
                **args,
                "claim": SELFTEST_CLAIM,
                "source_ref": "Y19-manual",
                "quote": SELFTEST_QUOTE,
                "stance": "support",
                "locator": {"page": 12},
                "confidence": 0.5,
            },
        )
        if obj is not None:
            raw = str(obj.get("provenance_id") or "")
            try:
                prov_id = str(uuid.UUID(raw))
                prov_ok = True
            except ValueError:
                prov_ok = False
            _record(steps, "record-provenance", prov_ok, f"provenance_id={raw or '<missing>'}")

        obj = await _call_step(
            steps,
            "remember",
            session,
            "remember",
            {
                "text": SELFTEST_NOTE,
                "kind": "note",
                "namespace": SELFTEST_NOTE_NS,
                "thread_id": SELFTEST_NOTE_THREAD,
                "tags": {"origin": "selftest"},
            },
        )
        if obj is not None:
            raw = str(obj.get("memory_id") or "")
            try:
                memory_id = str(uuid.UUID(raw))
                memory_ok = True
            except ValueError:
                memory_ok = False
            _record(steps, "remember", memory_ok, f"memory_id={raw or '<missing>'}")

    # ---- session B: a fresh subprocess; reads must come from Postgres ----
    async with MemorySession(env=_session_env(plaintext)) as session:
        base = {"investigation_id": inv_id}

        obj = await _call_step(steps, "recall", session, "recall_investigation", dict(base))
        if obj is not None:
            text_ = _recall_text(obj)
            _record(
                steps,
                "recall",
                SELFTEST_FINDING in text_,
                "finding present in the compressed recall state"
                if SELFTEST_FINDING in text_
                else "finding missing from the compressed recall state",
            )

        now = datetime.now(UTC)
        obj = await _call_step(
            steps,
            "recall-window",
            session,
            "recall_investigation",
            {
                **base,
                "since": (now - timedelta(hours=1)).isoformat(),
                "until": (now + timedelta(hours=1)).isoformat(),
            },
        )
        if obj is not None:
            _record(
                steps,
                "recall-window",
                SELFTEST_FINDING in _recall_text(obj),
                "finding present inside a since/until window covering now",
            )

        obj = await _call_step(
            steps,
            "provenance",
            session,
            "get_provenance",
            {**base, "claim": SELFTEST_CLAIM},
        )
        rows = (obj or {}).get("provenance") or []
        row = rows[0] if rows else {}
        _record(
            steps,
            "provenance",
            bool(rows) and row.get("quote") == SELFTEST_QUOTE and row.get("redacted") is False,
            f"{len(rows)} citation(s), quote stored unredacted"
            if rows
            else "no citations returned",
        )

        obj = await _call_step(
            steps,
            "redact-quote",
            session,
            "redact_quote",
            {**base, "provenance_id": prov_id or ""},
        )
        if obj is not None:
            _record(
                steps,
                "redact-quote",
                obj.get("redacted") is True,
                f"redacted={obj.get('redacted')!r}",
            )

        obj = await _call_step(
            steps,
            "provenance-after-redact",
            session,
            "get_provenance",
            {**base, "claim": SELFTEST_CLAIM},
        )
        rows = (obj or {}).get("provenance") or []
        row = rows[0] if rows else {}
        _record(
            steps,
            "provenance-after-redact",
            bool(rows) and row.get("redacted") is True and row.get("quote") is None,
            "structural citation survives, quote text gone" if rows else "citation disappeared",
        )

        obj = await _call_step(
            steps,
            "ruled-out",
            session,
            "list_ruled_out",
            dict(base),
        )
        rows = (obj or {}).get("ruled_out") or []
        _record(
            steps,
            "ruled-out",
            any(r.get("direction") == SELFTEST_DIRECTION for r in rows),
            f"{len(rows)} ruled-out direction(s) recalled"
            if rows
            else "no ruled-out directions recalled",
        )

        obj = await _call_step(
            steps, "list-after", session, "list_investigations", {}
        )
        if obj is not None:
            rows = obj.get("investigations") or []
            mine = next((r for r in rows if r.get("id") == inv_id), None)
            _record(
                steps,
                "list-after",
                mine is not None
                and mine.get("finding_count", 0) >= 1
                and mine.get("ruled_out_count", 0) >= 1
                and mine.get("provenance_count", 0) >= 1,
                f"investigation listed with counts "
                f"{(mine or {}).get('finding_count')}/{(mine or {}).get('ruled_out_count')}"
                f"/{(mine or {}).get('provenance_count')}"
                if mine
                else "investigation missing from the list",
            )

        # ---- general memory verbs (remember / recall / forget family) ----
        note_scope = {
            "namespace": SELFTEST_NOTE_NS,
            "thread_id": SELFTEST_NOTE_THREAD,
        }

        obj = await _call_step(steps, "recall-memories", session, "recall_memory", dict(note_scope))
        rows = (obj or {}).get("memories") or []
        _record(
            steps,
            "recall-memories",
            any(r.get("content") == SELFTEST_NOTE and r.get("kind") == "note" for r in rows),
            f"{len(rows)} memory(ies) in the exact namespace/thread"
            if rows
            else "no memories returned",
        )

        obj = await _call_step(
            steps,
            "recall-cross-scope",
            session,
            "recall_memory",
            {**note_scope, "all_threads": True, "contains": "pytest"},
        )
        rows = (obj or {}).get("memories") or []
        _record(
            steps,
            "recall-cross-scope",
            any(r.get("content") == SELFTEST_NOTE for r in rows),
            "note found across namespaces via opt-in cross_scope"
            if any(r.get("content") == SELFTEST_NOTE for r in rows)
            else "note missing under cross_scope",
        )

        obj = await _call_step(
            steps, "list-my-memory", session, "list_memory_threads", {}
        )
        rows = (obj or {}).get("summaries") or []
        mine = next((r for r in rows if r.get("namespace") == SELFTEST_NOTE_NS), None)
        _record(
            steps,
            "list-my-memory",
            mine is not None and mine.get("memory_count", 0) >= 1,
            f"namespace listed with memory_count={(mine or {}).get('memory_count')}"
            if mine
            else "namespace missing from the summaries",
        )

        obj = await _call_step(
            steps, "recall-latest", session, "recall_memory", {}
        )
        if obj is not None:
            latest_rows = obj.get("memories") or []
            _record(
                steps,
                "recall-latest",
                obj.get("namespace") == SELFTEST_NOTE_NS
                and obj.get("thread_id") == SELFTEST_NOTE_THREAD
                and any(r.get("content") == SELFTEST_NOTE for r in latest_rows),
                f"latest = {obj.get('namespace')!r}/{obj.get('thread_id')!r} "
                f"with {len(latest_rows)} memory(ies)",
            )

        obj = await _call_step(
            steps,
            "search-memory",
            session,
            "search_memory",
            {"query": "pytest"},
        )
        if obj is not None:
            ok, evidence = _honest_retrieval(obj)
            _record(steps, "search-memory", ok, evidence)

        obj = await _call_step(
            steps,
            "search-corpus",
            session,
            "search_documents",
            {"query": "coupling"},
        )
        if obj is not None:
            ok, evidence = _honest_retrieval(obj)
            _record(steps, "search-corpus", ok, evidence)

        obj = await _call_step(
            steps,
            "forget",
            session,
            "forget",
            {"memory_id": memory_id or ""},
        )
        if obj is not None:
            _record(
                steps,
                "forget",
                obj.get("status") == "forgotten",
                f"status={obj.get('status')!r}",
            )

        obj = await _call_step(steps, "recall-after-forget", session, "recall_memory", dict(note_scope))
        rows = (obj or {}).get("memories") or []
        _record(
            steps,
            "recall-after-forget",
            all(r.get("content") != SELFTEST_NOTE for r in rows),
            "forgotten note no longer recalled"
            if all(r.get("content") != SELFTEST_NOTE for r in rows)
            else "forgotten note still recalled",
        )

    return inv_id


def cmd_selftest() -> int:
    """Run the live round-trip; print PASS/FAIL per step; exit 0 only if all pass."""
    try:
        _resolve_app_dsn()
        _resolve_owner_dsn()
    except RuntimeError as exc:
        print(f"selftest cannot run: {exc}", file=sys.stderr)
        return 2

    steps: list[tuple[str, bool, str]] = []
    plaintext = key_id = tenant = user = None
    inv_id: str | None = None
    try:
        plaintext, key_id, tenant, user = _mint_selftest_key()
        print(
            f"selftest: minted throwaway identity tenant={tenant} user={user} "
            "(key material is never printed)"
        )
        inv_id = asyncio.run(_selftest_roundtrip(plaintext, steps))
    except Exception as exc:
        _record(steps, "selftest-run", False, f"unexpected {type(exc).__name__}: {exc}")
    finally:
        if key_id is not None:
            try:
                removed = _run_cleanup(tenant, user, inv_id, key_id)
            except Exception as exc:
                _record(steps, "cleanup", False, f"{type(exc).__name__}: {exc}")
            else:
                _record(
                    steps,
                    "cleanup",
                    removed >= 1,
                    f"test-only direct SQL removed {removed} row(s) for the throwaway identity",
                )

    passed = sum(1 for _, ok, _ in steps if ok)
    total = len(steps)
    verdict = "PASS" if passed == total else "FAIL"
    print(f"SELFTEST: {verdict} ({passed}/{total} steps)")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(cmd_selftest())
