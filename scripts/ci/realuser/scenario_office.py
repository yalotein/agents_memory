"""T3 office scenario — persona maria.office.<nonce> across all four surfaces.

End-to-end, live against the real stack:
  * identity minted ONLY via the documented bootstrap (``am keys mint``);
  * three REAL artifacts built with the harness builders into a tmp dir — a
    .docx quarterly business review (revenue, headcount, regional highlights),
    a .pptx board deck (5 slides of real titles/bullets), a .pdf budget
    summary (real line items and figures);
  * MCP corpus surface: ``corpus_upload`` (content_base64; the filename
    suffix picks RAGFlow's parser) -> ``corpus_parse`` polled to run=DONE for
    all three formats -> ``search_corpus`` finds one distinctive prose phrase
    from EACH file (three separate checks — per-format parsing proof), and
    ``corpus_documents`` lists the three uploads;
  * MCP memory surface: two realistic meeting notes (kind note, namespace
    ``meetings:q3-planning``), ``recall_latest`` surfaces them, ``forget``
    purges one (honest ``index_purged`` envelope) and a follow-up ``recall``
    shows it gone while the other note survives;
  * CLI surface: ``am remember --json`` stores a follow-up action item and
    ``am recall --cross-scope --json`` reads it back;
  * HTTP surface (:8009): GET /tenant with maria's key reports
    ``tenant_id == sub`` and ``provisioned: true``.

Assertion trap: recall/search responses can echo the request; every content
assertion below matches a substring that exists ONLY in stored content, never
in any parameter passed to the call.
"""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from scripts.ci.realuser import harness as H

SCENARIO = "office"

MEETING_NS = "meetings:q3-planning"

DOCX_NAME = "q3-2026-business-review.docx"
PPTX_NAME = "q3-2026-board-deck.pptx"
PDF_NAME = "q4-2026-budget-summary.pdf"

# Distinctive stored-only substrings (never sent as a query parameter, and
# each appears in exactly ONE artifact — a hit proves that format parsed).
DOCX_PHRASE = "Helvion"
PPTX_PHRASE = "Castellan"
PDF_PHRASE = "Aurelian"

DOCX_PARAGRAPHS = [
    "Northwind Traders — Q3 2026 Quarterly Business Review",
    "Prepared by the office of the COO for the executive staff meeting on 6 October 2026.",
    (
        "Consolidated revenue for Q3 2026 reached $14.2 million, up 9.4 percent year "
        "over year and 3.1 percent ahead of the July forecast. Growth came mainly from "
        "the Helvion product line and from enterprise renewals in the DACH region, "
        "where bookings increased 22 percent quarter over quarter."
    ),
    (
        "Headcount closed the quarter at 312 employees, a net increase of 18 from Q2 "
        "2026. Eleven of the additions were field engineers supporting the Nordics "
        "corridor, four were in customer success, and three were finance "
        "shared-services staff in Porto."
    ),
    (
        "Regional highlights: the Helvion corridor grew bookings 22 percent in the "
        "Nordics on the back of the Stavanger municipal contract. Iberia closed at 84 "
        "percent of plan after the Porto distributor transition, which is expected to "
        "recover through Q4. DACH renewals held at a 96 percent gross retention rate."
    ),
    (
        "Gross margin improved to 61.3 percent, up 110 basis points, helped by the "
        "shift from perpetual licenses to subscriptions across the Helvion install "
        "base."
    ),
    (
        "Risks called out for Q4: the Iberia attainment gap, currency exposure on the "
        "Nordics corridor, and the hiring pace for senior field engineers."
    ),
    (
        "The finance backup for these figures is the Q4 2026 budget summary "
        "circulated with the board pack."
    ),
]

PPTX_SLIDES = [
    [
        "Q3 2026 Board Update — Northwind Traders",
        "A growth quarter with margin discipline",
        "Presented by Marisol Vane, Chief Operating Officer",
    ],
    [
        "Financial Snapshot",
        "Revenue $14.2M, up 9.4% year over year",
        "Gross margin 61.3%, up 110 basis points",
        "Operating cash flow of $3.1M funded the Nordics hiring wave",
    ],
    [
        "Commercial Momentum",
        "Enterprise logo additions: 14, including Verano Foods and Ostara Logistics",
        "Net revenue retention reached 118%, led by DACH renewals",
        "Iberia closed at 84% of plan after the Porto distributor transition",
    ],
    [
        "Operational Highlights",
        "Field engineering hiring ran 11 heads ahead of the Q3 plan",
        "Customer NPS rose to 54 from 47 in Q2",
        "The Castellan analytics module entered closed beta with four design partners",
    ],
    [
        "Q4 2026 Priorities",
        "Close the Iberia attainment gap before the January price review",
        "Ship the Castellan analytics module to general availability",
        "Hold gross churn under 3.5% while raising prices in DACH",
    ],
]

PDF_LINES = [
    "Northwind Traders — Q4 2026 Budget Summary",
    "Issued by the office of the COO on 29 September 2026; figures in US dollars.",
    "Total operating budget: $4,860,000, an increase of 6.0% over Q3 actual spending.",
    "Payroll and benefits: $2,950,000 covering 312 employees, weighted toward field engineering.",
    "Marketing programs: $640,000 in total, including the Aurelian brand campaign at $180,000.",
    "Field operations: $520,000, with travel frozen in October while the Iberia reset completes.",
    "Capital expenditure: $450,000 for Porto warehouse racking and the customer-demo lab refresh.",
    "Contingency reserve: $300,000 held against distributor transitions and currency movement.",
    "Largest single increase: the Aurelian co-marketing commitment, up 40% from its Q3 level.",
]

# Two realistic meeting notes; NOTE_B is the one forgotten later.
NOTE_A = (
    "Q3 planning sync, 29 Sep: Marisol confirmed the Q4 revenue forecast holds at "
    "$15.1M; finance to model a 5% currency haircut on Nordics bookings before the "
    "board pre-read on Friday."
)
NOTE_B = (
    "Q3 planning sync, 29 Sep: the Porto distributor transition review moved to "
    "14 October; Ana from field ops will bring churn commentary for Iberia and the "
    "updated DACH renewal calendar."
)
NOTE_A_PHRASE = "currency haircut"
NOTE_B_PHRASE = "churn commentary for Iberia"

CLI_ACTION_ITEM = (
    "Follow-up action item: circulate the revised Q4 budget summary to the executive "
    "staff by 3 October and collect sign-off from Marisol before the board pre-read."
)
CLI_PHRASE = "collect sign-off from Marisol"


def _artifact_text(path: Path) -> str:
    """Extract the embedded text of a built artifact for the self-check."""
    if path.suffix == ".pdf":
        return path.read_bytes().decode("latin-1", errors="ignore")
    with zipfile.ZipFile(path) as zf:
        return "\n".join(
            zf.read(name).decode("utf-8", errors="ignore")
            for name in zf.namelist()
            if name.endswith(".xml")
        )


def _build_artifacts(ctx: H.Ctx, tmp: Path) -> dict[str, Path]:
    """Build the three real artifacts and verify each embeds its prose."""
    files: dict[str, Path] = {}
    docx_path = tmp / DOCX_NAME
    H.build_docx(docx_path, DOCX_PARAGRAPHS)
    files[DOCX_NAME] = docx_path
    pptx_path = tmp / PPTX_NAME
    H.build_pptx(pptx_path, PPTX_SLIDES)
    files[PPTX_NAME] = pptx_path
    pdf_path = tmp / PDF_NAME
    H.build_pdf(pdf_path, PDF_LINES)
    files[PDF_NAME] = pdf_path
    for name, phrase in ((DOCX_NAME, DOCX_PHRASE), (PPTX_NAME, PPTX_PHRASE), (PDF_NAME, PDF_PHRASE)):
        H.check(
            ctx,
            f"built {name} embeds its distinctive prose",
            phrase in _artifact_text(files[name]),
            f"phrase={phrase!r}",
        )
    return files


async def _parse_to_done(mcp, document_id: str, name: str) -> dict:
    """Trigger a parse and wait (generously) for run=DONE, via corpus_documents."""
    res = await mcp.call("corpus_parse", {"document_id": document_id})
    run = (res or {}).get("run")
    if run not in {"DONE", "RUNNING", "FAIL", "CANCEL"}:
        return {"run": f"NO_ENVELOPE:{json.dumps(res)[:160]}"}
    deadline = time.monotonic() + 420.0  # deepdoc PDF parsing can be slow on first run
    while run not in {"DONE", "FAIL", "CANCEL"} and time.monotonic() < deadline:
        await asyncio.sleep(4)
        listing = await mcp.call("corpus_documents", {"page_size": 50})
        for doc in (listing or {}).get("documents") or []:
            if doc.get("document_id") == document_id:
                run = doc.get("run")
                break
    return {"run": run, "envelope": res}


async def _mcp_legs(ctx: H.Ctx, key: str, files: dict[str, Path]) -> None:
    """The MCP surface: corpus ingest of three real formats + note memory legs."""
    async with H.mcp_session(key) as mcp:
        # --- corpus upload: three real files, bytes as content_base64 ----------
        document_ids: dict[str, str] = {}
        for name, path in files.items():
            blob = base64.b64encode(path.read_bytes()).decode("ascii")
            up = await mcp.call("corpus_upload", {"filename": name, "content_base64": blob})
            doc = (up or {}).get("document") or {}
            document_ids[name] = str(doc.get("document_id") or "")
            H.check(
                ctx,
                f"MCP corpus_upload {name} -> document landed UNPARSED",
                bool(document_ids[name]) and (up or {}).get("degraded") is not True,
                json.dumps(up)[:200],
            )

        # --- corpus parse: every format reaches run=DONE -----------------------
        for name, document_id in document_ids.items():
            outcome = await _parse_to_done(mcp, document_id, name)
            run = outcome["run"]
            chunk_count = ((outcome.get("envelope") or {}).get("chunk_count")) or 0
            H.check(
                ctx,
                f"MCP corpus_parse {name} -> run DONE (parsed chunks retrievable)",
                run == "DONE",
                f"run={run} chunks={chunk_count}",
            )

        # --- corpus search: one distinctive phrase from EACH file --------------
        searches = (
            (DOCX_NAME, "regional bookings growth and retention", DOCX_PHRASE),
            (PPTX_NAME, "Q4 roadmap analytics beta priorities", PPTX_PHRASE),
            (PDF_NAME, "marketing spend brand campaign allocation", PDF_PHRASE),
        )
        for name, query, phrase in searches:
            res = await mcp.call("search_corpus", {"query": query, "top_k": 5})
            results = (res or {}).get("results") or []
            haystack = " ".join(str(r.get("snippet") or "") for r in results)
            H.check(
                ctx,
                f"MCP search_corpus finds {name} prose ('{phrase}' — stored only)",
                (res or {}).get("degraded") is not True and phrase in haystack,
                f"results={len(results)} top_score={results[0].get('score') if results else None}",
            )

        # --- corpus documents: the operator listing shows all three ------------
        listing = await mcp.call("corpus_documents", {"page_size": 50})
        listed = {d.get("name"): d.get("run") for d in (listing or {}).get("documents") or []}
        H.check(
            ctx,
            "MCP corpus_documents lists all three uploads, all DONE",
            all(listed.get(n) == "DONE" for n in files) and (listing or {}).get("total") == 3,
            json.dumps(listed)[:240],
        )

        # --- meeting-note memory: remember two, recall_latest surfaces them ----
        memory_ids: list[str] = []
        for note in (NOTE_A, NOTE_B):
            remembered = await mcp.call(
                "remember",
                {"text": note, "kind": "note", "namespace": MEETING_NS, "thread_id": "default"},
            )
            memory_ids.append(str((remembered or {}).get("memory_id") or ""))
            H.check(
                ctx,
                "MCP remember meeting note -> memory_id",
                bool(memory_ids[-1]),
                json.dumps(remembered)[:200],
            )
        latest = await mcp.call("recall_latest", {})
        latest_contents = [str(m.get("content") or "") for m in (latest or {}).get("memories") or []]
        H.check(
            ctx,
            "MCP recall_latest surfaces meetings:q3-planning with both notes",
            (latest or {}).get("namespace") == MEETING_NS
            and any(NOTE_A_PHRASE in c for c in latest_contents)
            and any(NOTE_B_PHRASE in c for c in latest_contents),
            f"namespace={(latest or {}).get('namespace')} memories={len(latest_contents)}",
        )

        # --- forget one note: honest purge envelope + recall visibility ----------
        forgotten = await mcp.call(
            "forget",
            {"memory_id": memory_ids[1], "namespace": MEETING_NS, "thread_id": "default"},
        )
        H.check(
            ctx,
            "MCP forget -> envelope reports index_purged true (RAGFlow copy purged)",
            (forgotten or {}).get("index_purged") is True,
            json.dumps(forgotten)[:240],
        )
        recalled = await mcp.call("recall", {"namespace": MEETING_NS, "thread_id": "default"})
        recalled_contents = [str(m.get("content") or "") for m in (recalled or {}).get("memories") or []]
        H.check(
            ctx,
            "MCP recall after forget: the forgotten note is gone",
            all(NOTE_B_PHRASE not in c for c in recalled_contents),
            f"{len(recalled_contents)} active memory(ies)",
        )
        H.check(
            ctx,
            "MCP recall after forget: the other note survives",
            any(NOTE_A_PHRASE in c for c in recalled_contents),
            f"{len(recalled_contents)} active memory(ies)",
        )


def _cli_leg(ctx: H.Ctx, key: str) -> None:
    """The CLI surface: am remember --json stores, am recall --json reads back."""
    rc, out, err = H.cli(
        "remember",
        CLI_ACTION_ITEM,
        "--kind",
        "note",
        "--namespace",
        MEETING_NS,
        "--api-key",
        key,
        "--json",
    )
    H.check(
        ctx,
        "CLI am remember --json -> memory_id for the follow-up action item",
        rc == 0 and isinstance(out, dict) and bool(out.get("memory_id")),
        f"rc={rc} {err[:160]}",
    )
    rc, out, err = H.cli("recall", "--cross-scope", "--api-key", key, "--json")
    memories = out if isinstance(out, list) else []
    H.check(
        ctx,
        "CLI am recall --cross-scope reads the action item back",
        rc == 0 and any(CLI_PHRASE in str(m.get("content") or "") for m in memories),
        f"rc={rc} memories={len(memories)} {err[:120]}",
    )


def _http_leg(ctx: H.Ctx, sub: str, key: str) -> None:
    """The HTTP surface: the identity route reports tenant==user for maria's key."""
    status, body = H.http("GET", "/tenant", token=key)
    H.check(
        ctx,
        "HTTP GET /tenant with maria's key -> tenant_id == sub, provisioned",
        status == 200
        and body.get("tenant_id") == sub
        and body.get("sub") == sub
        and body.get("provisioned") is True,
        f"{status} {json.dumps(body)[:160]}",
    )


def run(ctx: H.Ctx) -> None:
    print(f"\n=== scenario {SCENARIO}: persona maria.office.{ctx.nonce} ===")
    sub, key = H.mint_personal(ctx, "maria.office")
    tmp = Path(tempfile.mkdtemp(prefix=f"realuser-office-{ctx.nonce}-"))
    try:
        files = _build_artifacts(ctx, tmp)
        H.run_async(_mcp_legs(ctx, key, files))
        _cli_leg(ctx, key)
        _http_leg(ctx, sub, key)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
