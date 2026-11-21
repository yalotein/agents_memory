# 2026-09-04 — Git history contains reachable secrets (M5)

**Status:** resolved 2026-11-21 by checking every live-shaped value and recording an owner
waiver for the rest. See [Resolution (2026-11-21)](#resolution-2026-11-21).

## What is wrong

The working tree passes the tracked-file scan
(`python scripts/security/scan_secrets.py --tracked --fail-on-defaults`, CI-gated), but the
same scan with `--refs HEAD` reports **65 findings** (at review time) *(both claims stale
since 2026-09-26 — see "Fresh scan (2026-09-29)": the tracked scan regressed (now FIXED
in that section) and the refs count is 73)*: a live-shaped
OpenRouter API key reachable from three blobs, and valid JWTs embedded in
`docs/plans/REAL_TESTING_SUMMARY.md`. Containment commit `8ec44ec` removed them from the
tree only.

Evidence: run `python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults`.

## Risk

Anyone with read access to this repository can extract the OpenRouter key and run up
provider spend; the JWTs are shorter-lived but identify users/sessions. The repo must be
treated as **not shareable** until rotation at minimum.

## Status (2026-09-04)

- [x] **Ruling recorded** — owner decision: history retained (private single-maintainer
      repo); rotation is the compensating control. Recorded in SECRETS.md "Known exposure".
- [x] **CI refs-scan gate wired** — new `history-secret-scan` job in `.github/workflows/ci.yml`
      runs `scan_secrets.py --refs HEAD --fail-on-defaults` with `fetch-depth: 0`, in
      **advisory** mode (`continue-on-error`) so CI stays green while history is retained.
- [ ] **Rotate the OpenRouter key at the provider** — the one remaining mandatory action;
      needs the owner's OpenRouter account (no API path exists without it). Update
      `secrets.env` (`RAGFLOW_LLM_API_KEY`) on every machine afterwards. Confirm with a
      provider call using the new key (never print it).
- [ ] *(conditional)* Scrub + flip the CI job to a hard gate — only if the repo goes
      multi-maintainer/public, or the owner chooses rewrite later (`git filter-repo`,
      force-push all remotes, re-clone everywhere).

## Fresh scan (2026-09-29, lane D verification)

- **Refs scan** (`python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults`):
  **73 findings** (exit 1) vs **65** at 2026-09-04 — **+8**.
- **Delta attribution:** all 8 new findings are curated known-defaults in
  `ragflow/conf/service_conf.yaml` (7 × the `ragflow.shared_password` default
  `infi…ow` (len=15), 1 × `ragflow.os_password.default`), introduced by the
  vendored RAGFlow v0.27.2
  sync commit `7afd3f2` (2026-09-26). The live-secret profile is **unchanged**:
  the OpenRouter key shape still appears in exactly 3 blobs, and the live JWTs in
  `docs/plans/REAL_TESTING_SUMMARY.md` remain reachable.
- **Tracked-file scan regression — FIXED (2026-09-29, same sweep).** Mechanism:
  scanner-side curation, no vendored edit. `ragflow/UPSTREAM.md` records the
  v0.27.2 tree as byte-identical to upstream ("Local modifications: None"), so
  `ragflow/conf/service_conf.yaml` is no longer a maintained local-mod and was
  removed from the scanner's `_VENDORED_KNOWN_DEFAULT_WHITELIST`; upstream's
  published loopback defaults there are now curated by the same vendored-scope
  suppression as every other `ragflow/` path, and live-secret checks remain
  global. Evidence: `python scripts/security/scan_secrets.py --tracked
  --fail-on-defaults` exits 0 (0 findings); `tests/security/test_scan_secrets.py`
  27/27 green. CI's "Secret scan (tracked files, fail on default sentinels)"
  step in `lint-test` is green again. (This doc's own label literals were also
  reworded to the redacted convention so the doc stops self-tripping the
  tracked scan.)
- **CI `history-secret-scan` job verified intact** in `.github/workflows/ci.yml`:
  job present, checkout `fetch-depth: 0`, runs
  `python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults`,
  `continue-on-error: true` (advisory). No drift; no edit needed.

Finder-type breakdown (2026-09-29; values redacted, paths only; `sha` = blob prefix):

| finder | count | locations (`sha:path:line`) |
|---|---|---|
| `live.openrouter.api_key` | 3 | `9bfc5d41:ragflow/docker/service_conf.yaml.template:44`; `1b9ac072:ragflow/test/compare_timeout_behavior.py:11`; `168ac00f:ragflow/test/test_embedding_api.py:7` |
| `live.jwt.token` | 7 | `e7d64e40:docs/plans/REAL_TESTING_SUMMARY.md:115,173`; `9d27b099:scripts/setup_provisioning.py:19`; `b66761b8:supabase-project/.env.example:8,9`; `fb5a9438:supabase-project/.env.old:8,9` |
| `live.supabase.publishable_or_secret_key` | 2 | `9d27b099:scripts/setup_provisioning.py:16`; `9c20ca07:scripts/supabase_login.py:15` |
| `a2a.api_key` (`sk_a2a_…` pattern) | 19 | `31ebb780:extensions/testing/test_demo_agent_auth.py:31,33,35,115,121`; `1cda8aaf:extensions/testing/test_demo_agent.py:23`; `d2483cf8:.env.a2a:12`; `d001c7a2:config/test_agents.yaml:17,29,41`; `a25934ae:docker-compose.test.yml:32,68,104`; `768499b7:scripts/interactive_test.py:51,52,53`; `b640073c:tests/test_real_a2a.py:31,32,33` |
| `ragflow.shared_password` default | 13 | `73d3b724:ragflow/conf/service_conf.yaml:12,20,27,31,45,51,60`; `352bb2a9:ragflow/conf/service_conf.yaml:15,23,30,34,40`; `05539a3e:docs/plans/2026-06-22-ragflow-ragflow-schema-config.md:88` |
| `ragflow.os_password.default` | 2 | `73d3b724:ragflow/conf/service_conf.yaml:31`; `352bb2a9:ragflow/conf/service_conf.yaml:34` |
| `ragflow.secret_key.default` | 2 | `352bb2a9:ragflow/conf/service_conf.yaml:8`; `c59d3894:docs/review/2026-06-17-production-readiness/security.md:57` |
| `scripts.hosted_supabase.project_url` | 6 | `c59d3894:docs/review/2026-06-17-production-readiness/security.md:89`; `ea853646:docs/plans/QUICK_START.md:159`; `1190b80c:docs/plans/RAGFLOW_AGENT_TEST_GUIDE.md:60,133`; `9d27b099:scripts/setup_provisioning.py:15`; `9c20ca07:scripts/supabase_login.py:14` |
| `scripts.hosted_supabase.publishable_key` | 2 | `9d27b099:scripts/setup_provisioning.py:16`; `9c20ca07:scripts/supabase_login.py:15` |
| `scripts.hosted_supabase.test_jwt` | 1 | `9d27b099:scripts/setup_provisioning.py:19` |
| `supabase.realtime.db_enc_key.default` | 5 | `0b55c138:docs/plans/2026-06-17-fix-and-improve-roadmap.md:173`; `c635f32a:docs/plans/2026-06-17-fix-and-improve-roadmap.md:173`; `ceac94da:docs/plans/2026-06-17-fix-and-improve-roadmap.md:173`; `c59d3894:docs/review/2026-06-17-production-readiness/security.md:114`; `32bb60e4:supabase-project/docker-compose.yml:231` |
| `supabase.postgres_password.envold_literal` | 2 | `c59d3894:docs/review/2026-06-17-production-readiness/security.md:63`; `fb5a9438:supabase-project/.env.old:6` |
| `supabase.jwt_secret.default` | 1 | `fb5a9438:supabase-project/.env.old:7` |
| `supabase.anon_key.demo_jwt` | 1 | `fb5a9438:supabase-project/.env.old:8` |
| `supabase.service_role_key.demo_jwt` | 1 | `fb5a9438:supabase-project/.env.old:9` |
| `supabase.dashboard_password.default` | 1 | `fb5a9438:supabase-project/.env.old:11` |
| `supabase.secret_key_base.default` | 1 | `fb5a9438:supabase-project/.env.old:12` |
| `supabase.vault_enc_key.default` | 1 | `fb5a9438:supabase-project/.env.old:13` |
| `supabase.pg_meta_crypto_key.default` | 1 | `fb5a9438:supabase-project/.env.old:14` |
| `supabase.logflare_public.default` | 1 | `fb5a9438:supabase-project/.env.old:122` |
| `supabase.logflare_private.default` | 1 | `fb5a9438:supabase-project/.env.old:123` |

### Owner rotation checklist (appended 2026-09-29)

1. **Rotate the OpenRouter key at the provider** — the key reachable from 3 blobs in
   history must be treated as live until revoked (owner account required; no API path).
2. **Update `RAGFLOW_LLM_API_KEY` in `secrets.env` on every machine** that runs
   agents_memory (never commit or quote the value).
3. **Confirm with a provider call using the new key** (e.g. a models-list request);
   never print the key.
4. *(optional)* **Flip the CI job from advisory to hard gate** — remove
   `continue-on-error` from `history-secret-scan` only after history is scrubbed
   (`git filter-repo`, force-push all remotes, re-clone everywhere) or the exposure
   is formally ruled acceptable.

Issue stays **OPEN** — owner action (rotation) remains outstanding.

## Acceptance checks (when done)

- Rotation confirmed by a call to the provider with the new key (never print it).
- CI `history-secret-scan` job runs on every push (advisory until any future scrub).
- SECRETS.md ruling stays current while the repo remains private/single-maintainer.

## Why recorded instead of fixed

Rotation needs the owner's provider account; history rewrite is destructive and
coordinated. Tracked as M5 in
[`../plans/2026-09-04-review-and-fix/`](../plans/2026-09-04-review-and-fix/2026-09-04-review-and-fix.md).

## Resolution (2026-11-21)

The owner asked to fix this ("fix them too"). Every value in history that could still grant
access was tested against its service. No value was printed; only HTTP codes and DNS results
were recorded.

**Scan.** `python scripts/security/scan_secrets.py --refs HEAD --fail-on-defaults` on `main`
(`2fd6cb6`) reports 74 findings. The values that could be live are the same as on
2026-09-29: one OpenRouter key (in three old blobs), seven JWTs, and two Supabase
publishable keys. The other findings are published defaults from upstream RAGFlow and
Supabase, or test-only A2A keys (`sk_a2a_..._test`). The extra A2A findings since 2026-09-29
are test fixtures added by the 0.2.x work.

| Value | Check | Result |
|---|---|---|
| OpenRouter key (3 blobs, 1 distinct key) | `GET https://openrouter.ai/api/v1/key` with the key | **401**: revoked |
| Hosted Supabase project (publishable keys, project URL, test JWT) | DNS lookup and `GET /rest/v1/` | **no DNS record**: the project no longer exists |
| Self-hosted Supabase JWTs (`anon`, `service_role`, `authenticated`; 6 tokens in `supabase-project/.env*` and `REAL_TESTING_SUMMARY.md`) | `GET /rest/v1/` on every host and port named in those files | no Supabase gateway answers. The one `authenticated` token expired on 2026-07-05. The others expire in 2027 and 2032 |
| Upstream defaults (RAGFlow, Supabase) and test A2A keys | not secrets | published sample values, not used by any deployment |

**Decision: waiver, no history rewrite.** No live credential remains in history.
agents-memory has not used Supabase since 0.1.3. Rewriting history would change every
commit id, break every clone and the release tags merged on 2026-11-21, and would not remove
the copies GitHub keeps for pull requests. The repository stays private.

**One condition.** The self-hosted Supabase tokens are signed with the JWT secret of the
Supabase instance they came from. If any Supabase instance still runs with that JWT secret,
for example a Pigsty Supabase set up from the 2026-06 `supabase-project` configuration,
rotate its JWT secret there. That instance is outside this repository.

**Reopen this issue if** the repository goes public or gains maintainers outside the
trusted circle. Then decide again whether to scrub history with `git filter-repo`.
