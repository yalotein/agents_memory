"""T2 developer scenario — persona alex.dev.<nonce> across all four surfaces.

End-to-end, live against the real stack:
  * skill surface (memory_client.py subprocess): investigation
    "api-gateway timeout regression" — start -> record-finding ->
    record-ruled-out -> record-provenance quoting a REAL log file the
    scenario writes under its own tmp dir;
  * CLI surface (``am remember``): a durable fact into namespace
    ``repo:ml-pipeline``;
  * MCP surface (live stdio session): investigation recall (compressed state
    carries the finding + the verbatim quote), the 2026-09-27 recall
    token-budget behavior observed with a small ``budget_chars`` (self-reporting
    ``budget`` block, whole-item drops only, ``used <= limit``), and namespace
    isolation — ``repo:ml-pipeline`` is invisible from the
    ``repo:api-gateway`` scope by default and visible only via opt-in
    ``cross_scope`` (which never crosses the identity boundary);
  * HTTP surface (:8009): GET /tenant with alex's key reports
    ``tenant_id == sub`` and ``provisioned: true``.

Assertion trap: recall responses can echo the request; every content
assertion below matches a substring that exists ONLY in stored content, never
in any parameter passed to the call.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from pathlib import Path

from extensions.memory.recall import FindingRow, ProvenanceRow
from scripts.ci.realuser import harness as H
from scripts.ci.realuser import narrative as N

SCENARIO = "developer"

# Stored-content-only substrings (never sent as a query parameter).
FINDING_SUMMARY = (
    "api-gateway p99 checkout latency regression began after the "
    "connection-pool resize to 400 threads"
)
RULED_OUT_DIRECTION = "edge DNS misconfiguration at the prod resolver"
RULED_OUT_REASON = "resolver RTT stayed under 2ms across the incident window"
LOG_QUOTE = "upstream response deadline exceeded while awaiting headers"
ML_PIPELINE_FACT = (
    "ml-pipeline nightly training job fails with CUDA OOM whenever gradient "
    "checkpointing is disabled during mixed-precision runs"
)
ML_PIPELINE_PHRASE = "gradient checkpointing is disabled during mixed-precision runs"


def _write_gateway_log(tmp: Path, nonce: str) -> Path:
    """A real log file on disk; the provenance quote is a verbatim line from it."""
    log_dir = tmp / "api-gateway"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / "gateway.log"
    lines = [
        "2026-09-29T08:11:41Z INFO  api-gateway route=/v1/health upstream=health-svc:8080 elapsed_ms=3",
        "2026-09-29T08:12:02Z INFO  api-gateway route=/v1/catalog upstream=catalog-svc:8080 elapsed_ms=41",
        f"2026-09-29T08:13:17Z INFO  api-gateway route=/v1/orders trace=tr-{nonce} upstream=orders-svc:8080 elapsed_ms=120",
        "2026-09-29T08:13:58Z WARN  api-gateway connection-pool utilization=0.91 pool=checkout-egress",
        f"2026-09-29T08:14:03Z ERROR api-gateway route=/v1/checkout trace=tr-{nonce} upstream=orders-svc:8080 elapsed_ms=30012 \"{LOG_QUOTE}\"",
        "2026-09-29T08:14:03Z WARN  api-gateway circuit-breaker checkout-egress OPEN after 5 consecutive timeouts",
        "2026-09-29T08:14:09Z INFO  api-gateway route=/v1/checkout upstream=orders-svc:8080 elapsed_ms=118",
        "2026-09-29T08:15:30Z INFO  api-gateway pool=checkout-egress resized from 40 to 400 threads at 07:58Z",
    ]
    log.write_text("\n".join(lines) + "\n")
    return log


def _skill_investigation(ctx: H.Ctx, key: str, tmp: Path) -> str:
    """The skill surface: investigation verbs over a fresh stdio server each call."""
    log = _write_gateway_log(tmp, ctx.nonce)
    quote_line = next(
        i for i, line in enumerate(log.read_text().splitlines(), start=1) if LOG_QUOTE in line
    )

    rc, obj, err = H.skill_cli("start", "--title", "api-gateway timeout regression", api_key=key)
    inv = str((obj or {}).get("investigation_id", ""))
    try:
        uuid.UUID(inv)
        started = rc == 0
    except ValueError:
        started = False
    H.check(ctx, "skill start -> server-minted investigation id", started, f"rc={rc} {err[:160]}")

    rc, obj, err = H.skill_cli(
        "record-finding",
        "--investigation-id", inv,
        "--summary", FINDING_SUMMARY,
        "--status", "open",
        api_key=key,
    )
    H.check(
        ctx,
        "skill record-finding -> summary echoed, status open",
        rc == 0 and (obj or {}).get("summary") == FINDING_SUMMARY and (obj or {}).get("status") == "open",
        f"rc={rc} {err[:160]}",
    )

    rc, obj, err = H.skill_cli(
        "record-ruled-out",
        "--investigation-id", inv,
        "--direction", RULED_OUT_DIRECTION,
        "--reason", RULED_OUT_REASON,
        api_key=key,
    )
    H.check(
        ctx,
        "skill record-ruled-out -> direction echoed",
        rc == 0 and (obj or {}).get("direction") == RULED_OUT_DIRECTION,
        f"rc={rc} {err[:160]}",
    )

    rc, obj, err = H.skill_cli(
        "record-provenance",
        "--investigation-id", inv,
        "--claim", FINDING_SUMMARY,
        "--source", "gateway.log",
        "--quote", LOG_QUOTE,
        "--stance", "support",
        "--locator", json.dumps({"line": quote_line}),
        api_key=key,
    )
    prov_id = str((obj or {}).get("provenance_id", ""))
    H.check(
        ctx,
        "skill record-provenance -> provenance_id (verbatim log quote pinned)",
        rc == 0 and bool(prov_id),
        f"rc={rc} {err[:160]}",
    )

    rc, obj, err = H.skill_cli(
        "provenance", "--investigation-id", inv, "--claim", FINDING_SUMMARY, api_key=key
    )
    rows = (obj or {}).get("provenance") or []
    row = rows[0] if rows else {}
    H.check(
        ctx,
        "skill provenance -> verbatim quote readable, unredacted",
        rc == 0 and bool(rows) and row.get("quote") == LOG_QUOTE and row.get("redacted") is False,
        f"{len(rows)} citation(s)",
    )
    return inv


def _cli_memory(ctx: H.Ctx, key: str) -> None:
    """The CLI surface: `am remember` into a second namespace."""
    rc, out, err = H.cli(
        "remember",
        ML_PIPELINE_FACT,
        "--kind", "fact",
        "--namespace", "repo:ml-pipeline",
        "--api-key", key,
        "--json",
    )
    ok = rc == 0 and isinstance(out, dict) and bool(out.get("memory_id"))
    H.check(ctx, "CLI am remember -> memory_id in repo:ml-pipeline", ok, f"rc={rc} {err[:160]}")


def _axis_text(obj: dict, axis: str) -> str:
    return "\n".join(str(x) for x in (obj.get(axis) or []))


async def _mcp_legs(ctx: H.Ctx, key: str, inv: str) -> None:
    """The MCP surface: investigation recall + budgets + namespace isolation."""
    async with H.mcp_session(key) as mcp:
        # --- investigation compressed state, default budget (self-reporting) ---
        full = await mcp.call("recall_investigation", {"investigation_id": inv})
        budget = full.get("budget") or {}
        H.check(
            ctx,
            "MCP recall_investigation default budget block present (limit 6000)",
            budget.get("limit") == 6000 and "used" in budget and "dropped" in budget and "fetch" in budget,
            f"budget={json.dumps(budget)[:200]}",
        )
        wm = _axis_text(full, "what_matters_now")
        H.check(
            ctx,
            "MCP recall_investigation -> finding in what_matters_now (stored content only)",
            N.pick(
                ctx.narrative,
                "connection-pool resize to 400 threads" in wm,
                N.mentions(wm, "400", "latency"),  # LLM prose paraphrases the finding
            ),
            wm[:200],
        )
        index = N.citation_index(
            [FindingRow(FINDING_SUMMARY, "open")],
            [ProvenanceRow(FINDING_SUMMARY, "support", "gateway.log", LOG_QUOTE)],
        )
        why = str(full.get("why") or "")
        H.check(
            ctx,
            "MCP recall_investigation -> verbatim log quote in why receipts",
            N.why_ok(
                ctx.narrative,
                why,
                verbatim=LOG_QUOTE in why,
                index=index,
                wants=N.has_quote(LOG_QUOTE),
            ),
            why[:200],
        )

        # --- recall token budget: small budget drops whole items, reports honestly ---
        # The LLM path re-narrates per call and writes shorter briefs, so it gets a
        # tighter budget (something must still be dropped) and a cost-based proof.
        limit = 260 if ctx.narrative_path == "heuristic" else 120
        small = await mcp.call(
            "recall_investigation", {"investigation_id": inv, "budget_chars": limit}
        )
        sb = small.get("budget") or {}
        dropped = sb.get("dropped") or {}
        fetch = sb.get("fetch") or {}
        fetch_ok = all(
            isinstance(fetch.get(t), dict)
            and fetch[t].get("returned", 0) >= 1
            and fetch[t].get("returned", 0) <= fetch[t].get("limit", 0)
            for t in ("findings", "ruled_out", "provenance")
        )
        H.check(
            ctx,
            "MCP recall budget: self-reporting block (limit==asked, used<=limit, dropped+fetch)",
            sb.get("limit") == limit
            and isinstance(sb.get("used"), int)
            and sb["used"] <= limit
            and all(axis in dropped for axis in ("what_matters_now", "why", "still_open", "decided"))
            and fetch_ok,
            f"budget={json.dumps(sb)[:240]}",
        )
        small_why = set(str(small.get("why") or "").split(" | ")) - {""}
        full_why = set(str(full.get("why") or "").split(" | ")) - {""}
        whole_items = (
            set(small.get("what_matters_now") or []) <= set(full.get("what_matters_now") or [])
            and set(small.get("still_open") or []) <= set(full.get("still_open") or [])
            and set(small.get("decided") or []) <= set(full.get("decided") or [])
            and small_why <= full_why
        )
        kept_small = (
            len(small.get("what_matters_now") or [])
            + len(small.get("still_open") or [])
            + len(small.get("decided") or [])
            + (1 if small.get("why") else 0)
        )
        kept_full = (
            len(full.get("what_matters_now") or [])
            + len(full.get("still_open") or [])
            + len(full.get("decided") or [])
            + (1 if full.get("why") else 0)
        )
        if ctx.narrative_path == "heuristic":  # deterministic: small is a subset of full
            whole = whole_items and kept_small < kept_full
        else:  # two LLM calls differ: prove wholeness by the cost of what was kept
            whole = N.packed_cost(small) == sb.get("used")
        H.check(
            ctx,
            "MCP recall budget: items dropped WHOLE (kept items are exact full-envelope items)",
            whole and sum(dropped.values()) > 0,
            f"dropped={dropped} kept {kept_small}/{kept_full} used={sb.get('used')}",
        )

        # --- namespace isolation vs cross_scope (identity boundary never crossed) ---
        scoped = await mcp.call(
            "recall", {"namespace": "repo:api-gateway", "thread_id": "default"}
        )
        scoped_contents = [str(m.get("content") or "") for m in scoped.get("memories") or []]
        H.check(
            ctx,
            "MCP recall repo:api-gateway scope does NOT see repo:ml-pipeline memory",
            all(ML_PIPELINE_PHRASE not in c for c in scoped_contents),
            f"{len(scoped_contents)} memory(ies) in scope",
        )
        in_scope = await mcp.call(
            "recall", {"namespace": "repo:ml-pipeline", "thread_id": "default"}
        )
        in_contents = [str(m.get("content") or "") for m in in_scope.get("memories") or []]
        H.check(
            ctx,
            "MCP recall repo:ml-pipeline scope DOES see its own memory",
            any(ML_PIPELINE_PHRASE in c for c in in_contents),
            f"{len(in_contents)} memory(ies) in scope",
        )
        crossed = await mcp.call(
            "recall",
            {"namespace": "repo:api-gateway", "thread_id": "default", "cross_scope": True},
        )
        crossed_contents = [str(m.get("content") or "") for m in crossed.get("memories") or []]
        H.check(
            ctx,
            "MCP recall cross_scope=true bridges namespaces within the identity",
            any(ML_PIPELINE_PHRASE in c for c in crossed_contents),
            f"{len(crossed_contents)} memory(ies) cross-scope",
        )


def _http_leg(ctx: H.Ctx, sub: str, key: str) -> None:
    """The HTTP surface: the identity route reports tenant==user for a personal key."""
    status, body = H.http("GET", "/tenant", token=key)
    H.check(
        ctx,
        "HTTP GET /tenant with personal key -> tenant_id == sub, provisioned",
        status == 200
        and body.get("tenant_id") == sub
        and body.get("sub") == sub
        and body.get("provisioned") is True,
        f"{status} {json.dumps(body)[:160]}",
    )


def run(ctx: H.Ctx) -> None:
    print(f"\n=== scenario {SCENARIO}: persona alex.dev.{ctx.nonce} ===")
    sub, key = H.mint_personal(ctx, "alex.dev")
    tmp = Path(tempfile.mkdtemp(prefix=f"realuser-dev-{ctx.nonce}-"))
    try:
        inv = _skill_investigation(ctx, key, tmp)
        _cli_memory(ctx, key)
        H.run_async(_mcp_legs(ctx, key, inv))
        _http_leg(ctx, sub, key)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
