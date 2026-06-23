# Supabase Env Wiring

| | |
|---|---|
| **Date started** | 2026-06-21 |
| **Owner** | Codex |
| **Status** | `Done` |
| **Related** | [`../architecture/orchestrator.md`](../architecture/orchestrator.md) |

## Goal

Configure the app runtime to accept a user-provided Supabase URL and anon key without hardcoding machine-specific values in tracked scripts.

## Context

The orchestrator reads `SUPABASE_URL` and `SUPABASE_ANON_KEY` at runtime. `secrets.env` is git-ignored and is the repository-approved place for local secret/config values. `scripts/start_all.sh` currently hardcodes local Supabase placeholder values, which can override values loaded from `secrets.env` or exported by the user.

## Scope

- **In scope:** Make `scripts/start_all.sh` preserve values already supplied by the environment or `scripts/secrets.sh`; leave actual Supabase URL/key for the user to provide.
- **Out of scope / non-goals:** Database schema changes; Supabase service-role key wiring; user JWT minting.

## Plan (steps)

- [x] Step 1 — Inspect the runtime env names and startup path for Supabase config.
- [x] Step 2 — Leave `secrets.env` placeholders in place so the user can provide project-specific values.
- [x] Step 3 — Update `scripts/start_all.sh` so it sources `scripts/secrets.sh` when available and does not clobber existing Supabase env vars.
- [x] Step 4 — Run shell syntax checks and verify the configured env names are present.

## Risks & open questions

- User-provided `SUPABASE_URL` must be reachable from the process running the app.
- `SUPABASE_USER_JWT` is still an end-user access token and must be minted separately.

## Execution log

- **2026-06-21** — Created plan after inspecting the local Supabase config path; secret values intentionally omitted from this tracked file.
- **2026-06-21** — Adjusted `scripts/start_all.sh` to preserve sourced or exported Supabase env vars.
- **2026-06-21** — Removed temporary local Supabase values from `secrets.env`; the user will provide `SUPABASE_URL` and `SUPABASE_ANON_KEY`.
- **2026-06-21** — Verified `scripts/start_all.sh` with `bash -n` and confirmed `secrets.env` contains placeholders for user-provided Supabase values.

## Outcome

`scripts/start_all.sh` now preserves user-provided Supabase values from the environment or `secrets.env` instead of unconditionally clobbering them. `secrets.env` remains placeholder-based for the user to fill locally.
