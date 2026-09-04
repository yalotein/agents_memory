# 2026-09-04 — M5 partial: ruling recorded + CI history-scan gate

Owner direction "proceed" executed for every M5 step that does not require the owner's
provider account or a shared-state change. Full brief:
[`../issues/2026-09-04-git-history-secrets.md`](../issues/2026-09-04-git-history-secrets.md).

## What changed

- **Scrub-vs-ruling decided: ruling.** Git history is retained (private, single-maintainer
  repository); the compensating control is **rotation of the exposed OpenRouter key**.
  Recorded and dated in `SECRETS.md` ("Known exposure — secrets in git history"), with the
  re-open condition (multi-maintainer/public sharing) stated.
- **CI history-scan gate wired** — new `history-secret-scan` job in
  `.github/workflows/ci.yml`: full-history checkout (`fetch-depth: 0`),
  `python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults`, in **advisory
  mode** (`continue-on-error: true`) so CI stays green while history is retained; comment
  documents how to flip it to a hard gate after any future scrub.

## Remaining (owner-only)

Rotate the OpenRouter key at the provider; update `secrets.env` (`RAGFLOW_LLM_API_KEY`) on
every machine; confirm with a provider call using the new key (never print it).

## Verification

- `ci.yml` parses (YAML load check).
- The refs scan itself was exercised locally; it reports the known pre-containment
  findings (nonzero exit) — the advisory job surfaces exactly this on every push.
