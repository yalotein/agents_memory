"""Live end-to-end smoke: drive the real `python -m extensions.memory` MCP
server over genuine STDIO transport with the official mcp SDK client.

This deliberately does NOT import build_server in-process — it launches the
server as a subprocess and speaks MCP over stdio, exercising the real transport,
serialization, persistent API-key auth, and cross-session persistence.

SESSION 1 and SESSION 2 are two SEPARATE stdio_client/ClientSession contexts
(separate subprocess launches, separate connections) so SESSION 2 proves the
data persisted to Postgres, not to in-process state.

Run with AGENTS_MEMORY_DSN + AGENTS_MEMORY_DEMO_KEY exported (source secrets.env).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# investigation_id is a UUID column in agents_memory.investigation_events, so the
# client-supplied id MUST be a valid UUID (a human slug is rejected with a
# VALIDATION/INTERNAL envelope). Reuse one across both sessions via env so
# SESSION 2 recalls exactly what SESSION 1 wrote. Generate a fresh one per run
# unless SMOKE_INVESTIGATION_ID is provided.
INVESTIGATION_ID = os.environ.get("SMOKE_INVESTIGATION_ID") or str(__import__("uuid").uuid4())
DEMO_CLAIM = "US-1234567 claim 1 reads on our coupling"


def _server_params() -> StdioServerParameters:
    # Pass the full env through so AGENTS_MEMORY_DSN reaches the server. Force
    # the same interpreter that runs this script.
    env = dict(os.environ)
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "extensions.memory"],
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


async def session1(api_key: str) -> dict:
    out = {}
    async with stdio_client(_server_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            out["tool_order"] = [t.name for t in tools.tools]

            r = await session.call_tool(
                "start_investigation",
                {
                    "investigation_id": INVESTIGATION_ID,
                    "title": "FTO: competitor X widget — freedom-to-operate scan",
                    "api_key": api_key,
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
                    "api_key": api_key,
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
                    "api_key": api_key,
                },
            )
            out["finding2"] = _check_no_error("record_finding#2", _content_to_obj(r))

            r = await session.call_tool(
                "record_ruled_out",
                {
                    "investigation_id": INVESTIGATION_ID,
                    "direction": "Design-around via magnetic coupling",
                    "reason": "fails the torque spec",
                    "api_key": api_key,
                },
            )
            out["ruled_out"] = _check_no_error("record_ruled_out", _content_to_obj(r))

            r = await session.call_tool(
                "record_claim_provenance",
                {
                    "investigation_id": INVESTIGATION_ID,
                    "claim": DEMO_CLAIM,
                    "source": "US-1234567",
                    "quote": "a rotary coupling comprising a first and second member rotatable about a common axis...",
                    "stance": "support",
                    "locator": {"col": 4, "lines": "10-25"},
                    "patent_claim_no": "1",
                    "confidence": 0.85,
                    "jurisdiction": "US",
                    "api_key": api_key,
                },
            )
            out["prov1"] = _check_no_error("record_claim_provenance#1", _content_to_obj(r))

            r = await session.call_tool(
                "record_claim_provenance",
                {
                    "investigation_id": INVESTIGATION_ID,
                    "claim": DEMO_CLAIM,
                    "source": "Competitor-Y-2019-product-manual",
                    "quote": "the model Y19 employs a rotary coupling between drive and output stages",
                    "stance": "uncertain",
                    "locator": {"page": 12},
                    "confidence": 0.5,
                    "jurisdiction": "US",
                    "api_key": api_key,
                },
            )
            out["prov2"] = _check_no_error("record_claim_provenance#2", _content_to_obj(r))
    return out


async def session2(api_key: str) -> dict:
    """A SEPARATE fresh connection (new subprocess) — proves cross-session
    persistence through Postgres."""
    out = {}
    async with stdio_client(_server_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            r = await session.call_tool(
                "recall_investigation",
                {"investigation_id": INVESTIGATION_ID, "api_key": api_key},
            )
            out["recall"] = _check_no_error("recall_investigation", _content_to_obj(r))

            r = await session.call_tool(
                "what_have_we_ruled_out",
                {"investigation_id": INVESTIGATION_ID, "api_key": api_key},
            )
            out["ruled_out"] = _check_no_error("what_have_we_ruled_out", _content_to_obj(r))

            r = await session.call_tool(
                "provenance_for",
                {
                    "investigation_id": INVESTIGATION_ID,
                    "claim": DEMO_CLAIM,
                    "api_key": api_key,
                },
            )
            out["provenance_for"] = _check_no_error("provenance_for", _content_to_obj(r))
    return out


async def main() -> None:
    api_key = os.environ.get("AGENTS_MEMORY_DEMO_KEY")
    if not api_key:
        raise SystemExit("AGENTS_MEMORY_DEMO_KEY not set in env (source secrets.env)")
    if not os.environ.get("AGENTS_MEMORY_DSN"):
        raise SystemExit("AGENTS_MEMORY_DSN not set in env (source secrets.env)")

    s1 = await session1(api_key)
    s2 = await session2(api_key)

    print(
        json.dumps(
            {
                "investigation_id": INVESTIGATION_ID,
                "tenant": "pilot",
                "user": "owner",
                "session1": s1,
                "session2": s2,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
