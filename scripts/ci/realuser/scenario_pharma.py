"""T4 pharma scenario — persona wei.pharma.<nonce> across all four surfaces.

End-to-end, live against the real stack:
  * MCP corpus: two literature-style PDFs that GENUINELY CONFLICT on one
    factual axis (the real-world effectiveness of YL-204, a covalent KRAS G12C
    inhibitor, in previously treated NSCLC — phase II single-arm ORR 43.5% /
    mPFS 7.2 months vs a multicenter real-world cohort ORR 18.9% / mPFS 3.4
    months) plus an internal .pptx week-41 update deck -> corpus_upload ->
    corpus_parse to DONE -> search_corpus finds each paper's distinctive
    result figure (and the deck's go/no-go note);
  * MCP investigation "Drug-X Phase II readout": start -> record_finding
    (decided efficacy signal) -> record_finding (open safety question) ->
    record_claim_provenance TWICE on the same claim — stance=support quoting
    a verbatim line from paper 1, stance=contradict quoting the conflicting
    verbatim line from paper 2 -> recall_investigation asserts the
    contradiction is represented in the compressed state (the `why` block
    carries both receipts, contradict first) -> record_ruled_out on a dead-end
    direction -> what_have_we_ruled_out returns it -> a second recall shows
    the ruled-out door in the `decided` axis;
  * CLI surface: `am remember` a conference-lead note, read back via
    `am recall --cross-scope`;
  * HTTP surface (:8009 family): GET /tenant with wei's key reports
    ``tenant_id == sub`` and ``provisioned: true``.

Assertion trap: recall/search responses can echo the request; every content
assertion below matches a substring that exists ONLY in stored content, never
in any parameter passed to the call. RAGFlow's PDF extraction may glue or drop
spaces between words, so snippet assertions use a whitespace-squashed
containment test; the distinctive figures live in the abstract's opening
lines so they fall inside search_corpus's 400-char snippet window.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from scripts.ci.realuser import harness as H

SCENARIO = "pharma"

# --- corpus artifacts (filenames are the provenance source refs too) --------
PAPER1 = "YL204_KRASG12C_phase2_singlearm.pdf"
PAPER2 = "YL204_MERIDIAN_realworld_multicenter.pdf"
DECK = "YL204_internal_week41_update.pptx"

# Paper 1 — phase II single-arm (support). Lines are the real PDF text stream.
_PAPER1_LINES = [
    "YL-204, a covalent KRAS G12C inhibitor, in previously treated NSCLC",
    "A. Reuven, C. Whitfield, H. Tanaka, R. Osei",
    "J Thorac Oncol Rep 2026; 14(3): 211-219",
    "Abstract: YL-204 960 mg daily in 94 KRAS G12C-mutant NSCLC patients after",
    "platinum and anti-PD-L1 progression produced an objective",
    "response rate of 43.5% and a median progression-free survival of 7.2 months.",
    "Methods: Single-arm phase II; centrally confirmed mutation; RECIST 1.1.",
    "Results: Disease control 78.3%; median duration of response 8.9 months.",
    "Grade 3 or higher transaminase elevation occurred in 11.7% of patients.",
    "Interpretation: YL-204 shows clinically meaningful efficacy in pretreated",
    "KRAS G12C-mutant NSCLC and warrants confirmatory randomized evaluation.",
    "Funding: Yalotein Therapeutics Oncology; data cut 14 March 2026.",
]
# Paper 2 — multicenter real-world cohort (contradict): same target, opposite
# magnitude of benefit on the same factual axis (ORR / mPFS).
_PAPER2_LINES = [
    "Real-world multicenter effectiveness of YL-204 in KRAS G12C NSCLC",
    "I. Halvorsen, M. Boateng, F. Ricci, K. Sato",
    "Annals of Real-World Oncology 2026; 5(2): 88-97",
    "Abstract: Across 11 centers, 121 patients with KRAS G12C-mutant NSCLC",
    "receiving YL-204 through early access showed an objective",
    "response rate of 18.9% and a median progression-free survival of 3.4 months,",
    "far below the single-arm phase II estimate in routine practice.",
    "Methods: Retrospective chart abstraction; outcomes per local investigator.",
    "Results: Median overall survival was 6.1 months; 40.5% needed dose reduction.",
    "Hepatotoxicity led to discontinuation in 9.9% of the cohort.",
    "Interpretation: Real-world benefit appears markedly lower than the phase II",
    "estimate; selection bias and crossover may inflate single-arm results.",
    "Funding: MERIDIAN collaborative group; data cut 02 June 2026.",
]

# Verbatim provenance quotes — full lines copied by index from the arrays above,
# so they are verbatim from the stored PDFs by construction.
SUPPORT_QUOTE = _PAPER1_LINES[5]
CONTRADICT_QUOTE = _PAPER2_LINES[6]

# Distinctive stored-content-only figure phrases (never sent as queries).
PAPER1_FIGURE = "43.5%"
PAPER1_FIGURE_2 = "7.2 months"
PAPER2_FIGURE = "18.9%"
PAPER2_FIGURE_2 = "3.4 months"
DECK_PHRASE = "go/no-go"

# --- investigation content ---------------------------------------------------
INVESTIGATION_TITLE = "Drug-X Phase II readout"
# The decided finding summary doubles as the provenance claim: identical
# strings give the exact-match tier, so BOTH citations attach to this one
# finding and the recall `why` axis must carry both receipts.
EFFICACY_CLAIM = (
    "YL-204 (Drug-X) shows clinically meaningful efficacy in KRAS G12C-mutant "
    "NSCLC after platinum and anti-PD-L1 progression"
)
SAFETY_QUESTION = (
    "Whether the Grade 3 transaminase elevation signal caps YL-204 dosing in "
    "broader real-world populations"
)
RULED_OUT_DIRECTION = "YL-204 dose escalation to 1200 mg to close the real-world PFS gap"
RULED_OUT_REASON = (
    "transaminase elevation is already 11.7% at 960 mg and the exposure model "
    "shows no AUC gain above 960 mg"
)

# --- CLI memory content -------------------------------------------------------
CONFERENCE_NOTE = (
    "Conference lead: Dr. Ines Halvorsen, senior author of the MERIDIAN "
    "real-world cohort — met at ESMO 2026, open to collaborating on the YL-204 "
    "external-control analysis before the ASCO abstract deadline"
)
CONFERENCE_PHRASE = "Ines Halvorsen"


def _write_artifacts(tmp: Path) -> dict[str, Path]:
    files = {}
    pdf1 = tmp / PAPER1
    H.build_pdf(pdf1, _PAPER1_LINES)
    files[PAPER1] = pdf1
    pdf2 = tmp / PAPER2
    H.build_pdf(pdf2, _PAPER2_LINES)
    files[PAPER2] = pdf2
    deck = tmp / DECK
    H.build_pptx(
        deck,
        [
            [
                "YL-204 (Drug-X) KRAS G12C — week 41 internal update",
                "Single-arm ph2 is the efficacy anchor for the combo go/no-go",
            ],
            [
                "Tox watch",
                "G3 ALT/AST 11.7% single-arm vs 9.9% discontinuation real-world",
            ],
            [
                "Evidence tension",
                "MERIDIAN RWE PFS 3.4 months vs ph2 7.2 months; bias memo requested",
            ],
            [
                "Next steps",
                "Stats re-cut of KM curve by 15 Oct; med affairs drafting ASCO abstract",
            ],
        ],
    )
    files[DECK] = deck
    return files


def _squash(text: str) -> str:
    """Whitespace-squashed form: RAGFlow extraction glues/splits words."""
    return re.sub(r"\s+", "", text or "")


def _hit(results: list, phrase: str) -> dict | None:
    """First result whose snippet contains the phrase (loose whitespace match)."""
    needle = _squash(phrase).lower()
    for r in results:
        if needle and needle in _squash(str(r.get("snippet") or "")).lower():
            return r
    return None


def _has(snippet: str, phrase: str) -> bool:
    """Raw or whitespace-squashed containment (extraction glues/splits words)."""
    return phrase in snippet or _squash(phrase) in _squash(snippet)


async def _parse_to_done(mcp, ctx: H.Ctx, label: str, doc_id: str) -> None:
    """corpus_parse (bounded internal poll), then corpus_documents re-polls."""
    res = await mcp.call("corpus_parse", {"document_id": doc_id})
    run = str(res.get("run") or "")
    chunks = int(res.get("chunk_count") or 0)
    deadline = time.monotonic() + 240.0
    while run not in ("DONE", "FAIL", "CANCEL") and time.monotonic() < deadline:
        await asyncio.sleep(5)
        listing = await mcp.call("corpus_documents", {})
        docs = listing.get("documents") or []
        mine = [d for d in docs if d.get("document_id") == doc_id]
        if mine:
            run = str(mine[0].get("run") or run)
            chunks = int(mine[0].get("chunk_count") or 0)
    ok = run == "DONE" and chunks >= 1
    H.check(
        ctx,
        f"MCP corpus_parse {label} -> DONE with chunks",
        ok,
        f"run={run} chunks={chunks} msg={str(res.get('progress_msg'))[:120]}",
    )


async def _mcp_corpus_legs(ctx: H.Ctx, key: str, files: dict[str, Path]) -> None:
    """Upload -> parse -> search round-trip for the three real artifacts."""
    async with H.mcp_session(key) as mcp:
        dataset_id = None
        doc_ids: dict[str, str] = {}
        for label, path in files.items():
            b64 = base64.b64encode(path.read_bytes()).decode()
            up = await mcp.call(
                "corpus_upload", {"filename": label, "content_base64": b64}
            )
            doc = up.get("document") or {}
            doc_ids[label] = str(doc.get("document_id") or "")
            if dataset_id is None:
                dataset_id = up.get("dataset_id")
            ok = (
                not up.get("degraded")
                and bool(doc_ids[label])
                and doc.get("run") == "UNSTART"
                and up.get("dataset_id") == dataset_id
            )
            H.check(
                ctx,
                f"MCP corpus_upload {label} -> UNSTART doc on the tenant dataset",
                ok,
                json.dumps(up)[:200],
            )

        for label, doc_id in doc_ids.items():
            await _parse_to_done(mcp, ctx, label, doc_id)

        # search: query paraphrases only — the asserted figures are stored-only.
        s1 = await mcp.call(
            "search_corpus",
            {
                "query": (
                    "how long did the single-arm trial patients remain free of "
                    "progression on the study drug"
                ),
                "top_k": 5,
            },
        )
        hit1 = None if s1.get("degraded") else _hit(s1.get("results") or [], PAPER1_FIGURE)
        ok1 = (
            bool(hit1)
            and hit1.get("source_ref") == PAPER1
            and _has(str(hit1.get("snippet") or ""), PAPER1_FIGURE_2)
        )
        H.check(
            ctx,
            "MCP search_corpus -> paper 1 snippet carries the ph2 ORR/PFS figure",
            ok1,
            f"results={json.dumps(s1.get('results'))[:240]}",
        )

        s2 = await mcp.call(
            "search_corpus",
            {
                "query": (
                    "routine practice early access cohort progression outcomes "
                    "for the same compound"
                ),
                "top_k": 5,
            },
        )
        hit2 = None if s2.get("degraded") else _hit(s2.get("results") or [], PAPER2_FIGURE)
        ok2 = (
            bool(hit2)
            and hit2.get("source_ref") == PAPER2
            and _has(str(hit2.get("snippet") or ""), PAPER2_FIGURE_2)
        )
        H.check(
            ctx,
            "MCP search_corpus -> paper 2 snippet carries the conflicting RWE figure",
            ok2,
            f"results={json.dumps(s2.get('results'))[:240]}",
        )

        s3 = await mcp.call(
            "search_corpus",
            {
                "query": "what decision does the week forty-one project review gate",
                "top_k": 5,
            },
        )
        hit3 = None if s3.get("degraded") else _hit(s3.get("results") or [], DECK_PHRASE)
        H.check(
            ctx,
            "MCP search_corpus -> internal deck snippet carries the go/no-go note",
            bool(hit3) and hit3.get("source_ref") == DECK,
            f"results={json.dumps(s3.get('results'))[:240]}",
        )


async def _mcp_investigation_legs(ctx: H.Ctx, key: str) -> None:
    """The Drug-X readout: findings, a genuine two-sided citation, recall, ruled-out."""
    async with H.mcp_session(key) as mcp:
        started = await mcp.call("start_investigation", {"title": INVESTIGATION_TITLE})
        inv = str(started.get("investigation_id") or "")
        try:
            uuid.UUID(inv)
            ok = True
        except ValueError:
            ok = False
        H.check(
            ctx,
            f"MCP start_investigation -> server-minted id ({INVESTIGATION_TITLE})",
            ok,
            json.dumps(started)[:160],
        )

        f1 = await mcp.call(
            "record_finding",
            {
                "investigation_id": inv,
                "summary": EFFICACY_CLAIM,
                "status": "decided",
                "detail": {
                    "orr": "43.5%",
                    "median_pfs_months": 7.2,
                    "evidence": "single-arm phase II, n=94",
                    "risk": "high",
                },
            },
        )
        H.check(
            ctx,
            "MCP record_finding (decided) -> efficacy signal settled",
            f1.get("summary") == EFFICACY_CLAIM and f1.get("status") == "decided",
            json.dumps(f1)[:160],
        )

        f2 = await mcp.call(
            "record_finding",
            {
                "investigation_id": inv,
                "summary": SAFETY_QUESTION,
                "status": "open",
                "detail": {"risk": "medium"},
            },
        )
        H.check(
            ctx,
            "MCP record_finding (open) -> safety question stays open",
            f2.get("summary") == SAFETY_QUESTION and f2.get("status") == "open",
            json.dumps(f2)[:160],
        )

        p1 = await mcp.call(
            "record_claim_provenance",
            {
                "investigation_id": inv,
                "claim": EFFICACY_CLAIM,
                "source": PAPER1,
                "source_title": _PAPER1_LINES[0],
                "quote": SUPPORT_QUOTE,
                "stance": "support",
                "locator": {"section": "Abstract", "page": 1},
                "confidence": 0.9,
            },
        )
        H.check(
            ctx,
            "MCP record_claim_provenance (support) -> paper 1 verbatim quote pinned",
            bool(p1.get("provenance_id")) and p1.get("stance") == "support",
            json.dumps(p1)[:160],
        )

        p2 = await mcp.call(
            "record_claim_provenance",
            {
                "investigation_id": inv,
                "claim": EFFICACY_CLAIM,
                "source": PAPER2,
                "source_title": _PAPER2_LINES[0],
                "quote": CONTRADICT_QUOTE,
                "stance": "contradict",
                "locator": {"section": "Abstract", "page": 1},
                "confidence": 0.85,
            },
        )
        H.check(
            ctx,
            "MCP record_claim_provenance (contradict) -> paper 2 conflicting quote pinned",
            bool(p2.get("provenance_id")) and p2.get("stance") == "contradict",
            json.dumps(p2)[:160],
        )

        full = await mcp.call("recall_investigation", {"investigation_id": inv})
        budget = full.get("budget") or {}
        H.check(
            ctx,
            "MCP recall_investigation -> budget block honest (limit 6000, used<=limit)",
            budget.get("limit") == 6000
            and isinstance(budget.get("used"), int)
            and budget["used"] <= 6000
            and "dropped" in budget,
            f"budget={json.dumps(budget)[:200]}",
        )

        why = str(full.get("why") or "")
        H.check(
            ctx,
            "MCP recall_investigation -> why carries BOTH stances (support + contradict)",
            f"support via {PAPER1}" in why
            and f"contradict via {PAPER2}" in why
            and SUPPORT_QUOTE in why
            and CONTRADICT_QUOTE in why,
            f"why={why[:280]}",
        )
        decided = [str(x) for x in (full.get("decided") or [])]
        H.check(
            ctx,
            "MCP recall_investigation -> decided carries the settled efficacy claim",
            EFFICACY_CLAIM in decided,
            f"decided={json.dumps(decided)[:240]}",
        )
        still_open = [str(x) for x in (full.get("still_open") or [])]
        H.check(
            ctx,
            "MCP recall_investigation -> still_open flags the safety gap (no provenance)",
            any(s.startswith(SAFETY_QUESTION) and "no provenance recorded yet" in s for s in still_open),
            f"still_open={json.dumps(still_open)[:240]}",
        )
        wmn = [str(x) for x in (full.get("what_matters_now") or [])]
        H.check(
            ctx,
            "MCP recall_investigation -> what_matters_now ranks the open safety question",
            SAFETY_QUESTION in wmn,
            f"what_matters_now={json.dumps(wmn)[:240]}",
        )

        ro = await mcp.call(
            "record_ruled_out",
            {
                "investigation_id": inv,
                "direction": RULED_OUT_DIRECTION,
                "reason": RULED_OUT_REASON,
            },
        )
        H.check(
            ctx,
            "MCP record_ruled_out -> dead-end direction recorded with reason",
            ro.get("direction") == RULED_OUT_DIRECTION and ro.get("reason") == RULED_OUT_REASON,
            json.dumps(ro)[:160],
        )

        listed = await mcp.call("what_have_we_ruled_out", {"investigation_id": inv})
        rows = listed.get("ruled_out") or []
        H.check(
            ctx,
            "MCP what_have_we_ruled_out -> returns the direction with its reason",
            any(r.get("direction") == RULED_OUT_DIRECTION and r.get("reason") == RULED_OUT_REASON for r in rows),
            f"ruled_out={json.dumps(rows)[:240]}",
        )

        again = await mcp.call("recall_investigation", {"investigation_id": inv})
        decided2 = [str(x) for x in (again.get("decided") or [])]
        H.check(
            ctx,
            "MCP recall_investigation -> decided axis now carries the ruled-out door",
            any(RULED_OUT_DIRECTION in d for d in decided2),
            f"decided={json.dumps(decided2)[:280]}",
        )


def _cli_memory_legs(ctx: H.Ctx, key: str) -> None:
    """The CLI surface: remember a conference lead, read it back cross-scope."""
    rc, out, err = H.cli(
        "remember",
        CONFERENCE_NOTE,
        "--kind",
        "note",
        "--namespace",
        "conferences",
        "--api-key",
        key,
        "--json",
    )
    ok = rc == 0 and isinstance(out, dict) and bool(out.get("memory_id"))
    H.check(ctx, "CLI am remember -> memory_id for the conference lead note", ok, f"rc={rc} {err[:160]}")

    rc, out, err = H.cli("recall", "--cross-scope", "--api-key", key, "--json")
    memories = out if isinstance(out, list) else []
    contents = [str(m.get("content") or "") for m in memories]
    H.check(
        ctx,
        "CLI am recall --cross-scope -> note content read back (stored content only)",
        rc == 0 and any(CONFERENCE_PHRASE in c for c in contents),
        f"{len(contents)} memory(ies) cross-scope",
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
    print(f"\n=== scenario {SCENARIO}: persona wei.pharma.{ctx.nonce} ===")
    sub, key = H.mint_personal(ctx, "wei.pharma")
    tmp = Path(tempfile.mkdtemp(prefix=f"realuser-pharma-{ctx.nonce}-"))
    try:
        files = _write_artifacts(tmp)
        H.run_async(_mcp_corpus_legs(ctx, key, files))
        H.run_async(_mcp_investigation_legs(ctx, key))
        _cli_memory_legs(ctx, key)
        _http_leg(ctx, sub, key)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
