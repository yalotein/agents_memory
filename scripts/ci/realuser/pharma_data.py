"""Static content for the T4 pharma scenario (split out for the file-size cap).

Two literature-style papers that genuinely conflict on one factual axis, the
recorded claims/questions, and the CLI memory note. All strings are stored
content; the scenario asserts only on substrings that exist solely there.
"""

# --- corpus artifacts (filenames are the provenance source refs too) --------
PAPER1 = "YL204_KRASG12C_phase2_singlearm.pdf"
PAPER2 = "YL204_MERIDIAN_realworld_multicenter.pdf"
DECK = "YL204_internal_week41_update.pptx"

# Paper 1 — phase II single-arm (support). Lines are the real PDF text stream.
PAPER1_LINES = [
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
PAPER2_LINES = [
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
SUPPORT_QUOTE = PAPER1_LINES[5]
CONTRADICT_QUOTE = PAPER2_LINES[6]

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
