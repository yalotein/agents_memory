# Deep-test execution and private deployment

Status: In progress. Owner: Codex. Started: 2026-10-13.

## Authorization and outcome

The owner authorized execution of the [reviewed plan](../../in-depth%20test/plan.md),
including fixes, isolated live testing, and private deployment. Scope is all README
features and browser/CLI/MCP/Skill entry points. The owner performs only the final
Web review, after the agent completes technical acceptance. Deliver a stable
website URL and browser checklist at that point. Public release/history rewrites
are not implied by permission to prepare and privately deploy.

## Environment

Linux x86_64 server with Docker is the technical build/test/deployment host.
Owner clarified on 2026-10-14 that no Mac-local rebuild or installation is
required. Validate both server-local self-hosting and remote lightweight access
profiles on Linux; the owner performs the final Web review from Mac only after
all technical gates pass. A temporary SSH key considered for Mac build access
was deleted before installation and was never added to the Mac. Existing
services and untracked data must be preserved.

## Live checklist

- [ ] M0: Complete feature/dependency/credential/cost inventory and concrete Web coverage.
- [ ] M1: Python 3.13 environment, lint, complete collection, unit and isolated DB gates, packaging.
- [ ] M2: Reproducible local/remote deployment, secure private access, persistent data.
- [ ] M3: Real dependencies and all four entry points; real browser functional tests.
- [ ] M4: Faults, isolation, retention, recovery, resource limits, and stability.
- [ ] M5: Candidate-version repeat acceptance and public-artifact hygiene.
- [ ] Handoff: Technically release-ready website URL and owner Web-only checklist.

## Verification rules

Required skips/blockers are not passes; historical evidence is not current evidence.
Missing product features must be implemented rather than silently scoped out.
The final owner review comes after technical acceptance, not in the middle of QA.
Ask only for concrete missing access/cost decisions; continue independent work.

## Execution log

- 2026-10-19 current-tree checks: Ruff passed across `scripts`, `tests`, and
  `extensions`, plus the Wikipedia and new R24/REST runner files. Fixed one
  `re.MULTILINE` style violation in the platform deployment helper. The
  Python 3.13 targeted ledger/inventory pytest set passed 16/16; ledger and
  queue reconciled at 105 cases / 12 open IDs, and all 327 matrix evidence
  references resolved. The fail-closed acceptance gate correctly remains
  `93 PASS / 10 PARTIAL / 2 NOT_RUN / 0 FAIL` until open cases close.

- 2026-10-19 D07 follow-up: the canonical tracked-tree secret sentinel scan
  passed on the current working tree. This does not scan untracked files,
  history/remote refs, release archives, or image layers and does not resolve
  credential-owner disposition. D07 remains NOT_RUN. Evidence:
  [`in-depth test/results/2026-10-19-d07-current-tracked-secret-scan.md`](../../in-depth%20test/results/2026-10-19-d07-current-tracked-secret-scan.md).
- 2026-10-19 D07 follow-up also scanned current non-ignored untracked regular
  text files under the canonical scanner policy: 1,300 files / 6,329,605 bytes,
  zero findings and zero read errors. Ignored credentials, Git history, images,
  and final package/image artifacts remain outside this scan. Evidence:
  [`in-depth test/results/2026-10-19-d07-current-untracked-secret-scan.md`](../../in-depth%20test/results/2026-10-19-d07-current-untracked-secret-scan.md).

- 2026-10-19 R28/R29 REST follow-up: the production REST connector rebuilt a
  one-record JSONPlaceholder dataset successfully; the new sync log completed,
  the document stayed DONE, and connector deletion blocked future access. An
  object-shaped endpoint response was not treated as a successful sync because
  it produced zero items. Evidence:
  [`in-depth test/results/2026-10-19-rest-api-rebuild-live.md`](../../in-depth%20test/results/2026-10-19-rest-api-rebuild-live.md).

- 2026-10-19 R24: the production Retrieval Canvas component retrieved a unique
  marker from a disposable self-hosted dataset and returned its source reference;
  the one-chunk dataset was deleted afterward. This closes only the current-tree
  `tool:Retrieval` leaf. R24 aggregate and candidate replay remain open. Evidence:
  [`in-depth test/results/2026-10-19-r24-retrieval-live.md`](../../in-depth%20test/results/2026-10-19-r24-retrieval-live.md).

- 2026-10-19 R28/R29 local-source progress: production IMAP connector API passed
  TLS connection test, connector create/link, one-message sync/index, rebuild,
  and deletion/revocation against a disposable, resource-limited Dovecot fixture
  on the isolated QA Docker network. Fixture, connector, dataset, ephemeral trust
  certificate, and host-side certificate were removed. Remaining sources and
  frozen-candidate replay remain open. Evidence:
  [`in-depth test/results/2026-10-19-imap-self-hosted-live.md`](../../in-depth%20test/results/2026-10-19-imap-self-hosted-live.md).
- 2026-10-19 R28/R29 follow-up: production WebDAV connector API also passed
  connection test, create/link, one-file sync/index, rebuild, and delete/revoke
  against an isolated, resource-limited WsgiDAV fixture. The fixture, temporary
  connector, and dataset were removed. Remaining source coverage and candidate
  replay stay open. Evidence:
  [`in-depth test/results/2026-10-19-webdav-self-hosted-live.md`](../../in-depth%20test/results/2026-10-19-webdav-self-hosted-live.md).

- Baseline progress: isolated DB gates 573 passed; non-e2e full run 912 passed,
  4 skipped/6 deselected (not accepted as full release evidence); coverage 82.05%.
  Scoped real RAGFlow parser/fresh-tenant diagnostics 10 passed. Product/package
  lint and tracked secrets scan passed; packaging outside source checkout verified.
- Fixed omitted frontend library sources and ignored-source drift using pinned,
  hash-verified upstream blobs; production build passed after Less-worker/minify
  improvements. Type check has 219 diagnostics/94 files and remains a blocker.
- Added platform memory workbench/HTTP transport and strict live-gate enforcement;
  transport/deployment tests and real Chromium/HTTP flows passed on isolated DB.
- Built and started the isolated, loopback-only platform/DB Compose foundation;
  non-root runtime, DDL/DML separation, packaged migrations, readiness, secrets
  preservation and hashed dependency pins. This is not full-stack acceptance.
- Model spending cap requested asynchronously; no paid model/OCR calls made.
  Mac reverse SSH unavailable; local ARM64/cross-machine validation still pending.
- Owner Web-only final review is ordered after all technical gates. No website
  handoff/public release until technically release-ready; current state is NOT READY.

- Initial inspection: gstack browse skill is referenced by repository guidance but
  absent at documented paths; searching installed skill roots also found no copy.
  Existing RAGFlow API and infrastructure are running; don't replace them blindly.
  Sites hosting runs Workers and cannot host this existing TCP/Postgres/Docker stack;
  use the authorized server deployment rather than migrating to Sites.

- Subsequent frontend QA: all 69 Jest suites/388 tests passed, including the real
  Markdown raw-HTML/sanitization chain. Added a matrix-line-break regression and
  continued strict type repairs; latest completed type check has 180 diagnostics.
  Fresh production build passed in 57.26 seconds before subsequent form fixes.
- Skill genuine STDIO/Postgres selftest: 23/23 steps passed, 15 scoped rows
  removed. Retrieval was honestly degraded and does not count as live corpus
  acceptance. Independent MCP probe exited zero with memory/cross-process
  persistence checks, but two-key/live corpus gates skipped; 16 scoped rows removed.
- Gateway security/routing plus graph/HTTP transport selection: 16 tests passed.
  Tests preserve repeated cookies and caller credentials without operator fallback.

- Added [concrete browser cases](../../in-depth%20test/web-cases.md): platform
  operations, RAGFlow features and deployment/recovery checks. Operator/tool
  groups require every catalog item, not one representative sample. Latest
  completed Jest run: 69 suites/389 tests passed; later changes need revalidation.
- Frontend regressions since that run were exercised in a later full Jest pass:
  70 suites/390 tests passed. A bounded strict TypeScript check still reports 88
  diagnostics; the latest pass fixed the memory-detail hook to call the actual
  authenticated detail endpoint and corrected its request ID guard. Production
  build was then killed by host OOM pressure; it is not a passing build result.
  Do not stop shared RAGFlow or infrastructure processes to create headroom.
- The A2A fleet acceptance script has a broken ACL-fleet launcher path and a
  broad process-name cleanup trap. It is not safe to run until rewritten to use
  owned process IDs or an isolated Compose project. Existing A2A unit tests pass,
  but this script cannot currently count as live fleet evidence.
- Rewrote the A2A ACL case to start a private, temporary three-agent HTTP fleet
  with random per-run keys and PID-scoped cleanup. The full live script now
  passes 30 checks: all six directed peer pairs, chat/session memory, per-agent
  key rejection, trace propagation, chained calls, and allowed/denied ACL paths.
  Existing Compose fleet on 8010-8012 remained healthy; temporary 8030-8032
  processes were stopped by their recorded PIDs.
- Frontend strict TypeScript check now passes with all checks enabled. The latest
  full Jest run passes 70 suites/390 tests. Fixes include real memory detail API
  routing, graph deletion return narrowing, query-variable option groups, upload
  payload typing (including folder-relative paths), dataset status normalization,
  wiki topic links, and parsing result format narrowing.
- Current-source production builds still do not complete on this shared host.
  With a 2.4 or 2.8 GiB V8 heap cap, Vite exits with JavaScript OOM; disabling JS
  minification and reducing Rollup parallel file operations to 100 did not lower
  the required peak below that cap. The host has other active RAGFlow services;
  no higher unbounded build was attempted. Build evidence remains FAIL/BLOCKED,
  and no private URL is ready for owner review.
- Owner clarified that acceptance does not require building or testing on Mac.
  Continue resolving the production build on the Linux target or an isolated
  Linux build environment; the final Mac Web review remains the last step.
- Build diagnostic follow-up: removing vendor `manualChunks` did not materially
  reduce the Vite build's memory requirement and was reverted. Production builds
  now skip the React Dev Inspector Babel/server plugins because they only serve
  editor instrumentation. Even with that optimization and the 2.8 GiB Node heap
  cap, the process approached 3 GiB RSS while host available memory fell to
  1.03 GiB; it was stopped before risking shared services. This is not a build
  pass, and no larger heap retry was made.
- Vite configuration type-check passes with `tsc --noEmit -p tsconfig.node.json
  --types node`; the unmodified project type list also names an empty stub
  `@types/testing-library__jest-dom` package and fails when checking the config
  project alone. No application source changed in this diagnostic.
- Owner authorized a temporary stop of the `/opt/supabase/docker-compose.yml`
  Compose project for the memory-bounded build. Used `docker compose stop` only;
  no containers or volumes were removed. All 11 containers have since restarted,
  9 report healthy checks, and the `supabase_deno-cache` volume remains. After
  restart, authenticated gateway smoke checks returned HTTP 200 for Auth health,
  PostgREST OpenAPI, and Storage version. These are health checks only; signup/
  login, RLS/tenant isolation, object CRUD, Realtime delivery, Edge Functions,
  Studio administration, and analytics behavior remain NOT_RUN.
- With Supabase stopped, the current production frontend build completed:
  14,329 modules, 55.98 seconds, 4.6 GiB Node heap cap; a memory watchdog
  stopped the build if host MemAvailable fell below 1.5 GiB. Observed minimum
  was 1.66 GiB. `dist` is 50 MiB. A temporary Vite preview returned HTTP 200 for
  `/`, `/login` SPA fallback, `conf.json`, and all 42 HTML-linked assets. This
  validates static artifact generation/serving, not the full application.
- The successful build still reports upstream PDF.js `eval` and several large
  vendor chunk warnings (>1 MiB, up to 2.17 MiB). Their runtime/security and
  first-use performance impact must be assessed before release; no warning was
  hidden or counted as acceptance.
- Production preview was also opened in headless Chromium using the installed
  system browser: the page title was `RAGFlow`, visible UI text rendered, and
  the browser reported zero page errors. The PDF.js worker, Chinese CMap, and
  Liberation Sans standard font each returned HTTP 200 with non-empty content.
  This checks browser startup and delivery of PDF support assets; it does not
  exercise PDF rendering, authenticated workflows, or the full feature matrix.
- Supabase was stopped only temporarily to create safe headroom for the bounded
  frontend build, then all 11 containers were started again. No Supabase
  container or volume was removed. While it was stopped, no Supabase-dependent
  acceptance test ran. After restart, only Auth health, PostgREST OpenAPI,
  Storage version, and platform readiness endpoints were probed. Still NOT_RUN:
  signup/login and session persistence, tenant/RLS isolation, database CRUD and
  migrations, Storage upload/download/delete and access policies, Realtime
  delivery, Edge Function invocation, Studio administration, analytics behavior,
  and integrated app flows that rely on those features.
- Latest 2026-10-14 regression run used the repository's Python 3.13.15
  environment and the isolated platform Postgres runtime DSN, with model/API
  key variables removed from the test process. The memory/auth suites first
  reported 572 passed / 1 failed: a source-contract test caught literal
  `agents_memory.*` schema names in the agent readiness SQL. Updated the
  readiness queries to use the shared `db.SCHEMA`; the focused `test_db.py`
  then passed 6/6 and the complete real-Postgres memory/auth suites passed
  573/573 in 16.37 seconds. Ruff 0.16.9 passed for the full `extensions`,
  `tests`, and `scripts` trees, and passed again on the readiness fix.
- The isolated platform deployment helper's `check` and `status` actions both
  pass; platform and private Postgres containers are healthy and `/ready`
  returns HTTP 200 on loopback. A separate diagnostic invocation of raw
  `docker compose` omitted the documented `--env-file`; its interpolation
  error was a command-usage mistake, not a deployment failure. No service was
  restarted or data changed by that diagnostic.
- The passing DB suite is scoped evidence, not M1/M3 completion: all 148
  feature-inventory rows remain without candidate-version functional PASS;
  remote-client acceptance, full RAGFlow workflows, Supabase behavior,
  fault/recovery and open-source hygiene still block release. The tracked
  worktree is not a frozen candidate, so relevant gates must be repeated after
  candidate freeze.

### 2026-10-14 Supabase paused by owner request

- Executed `docker compose -f /opt/supabase/docker-compose.yml -p supabase
  stop`. Docker Compose reported the Supabase services stopped. This is a
  reversible stop: containers and persistent volumes were not removed; no
  `down`, volume prune, or data deletion was run. Other projects, including
  the platform API/Postgres, were left running.
- Follow-up inspect found all 11 exited. Edge Functions and Analytics had exit
  137, Meta 1, REST 255; all four report `OOMKilled=false`. Inspect these
  components' logs and require a fresh health check before resuming acceptance.
- Supabase components paused: Kong, Auth, REST, Realtime, Storage, Studio,
  Meta, Edge Functions, Vector, Imgproxy, and Analytics (11 containers).
- Resume with `docker compose -f /opt/supabase/docker-compose.yml -p supabase
  start`, then verify all relevant services before testing.
- **Not tested while paused / still release blockers:** successful signup,
  login, refresh/logout and session persistence; user provisioning/magic-link;
  RLS and cross-tenant database isolation; Storage upload/download/delete and
  access policies; Realtime delivery; Edge Function invocation; Studio admin
  flows; Analytics behavior; and integrated Supabase-backed application
  workflows. Prior negative-only login/JWT probes and endpoint health/version
  probes do not count as acceptance for these behaviors.

### 2026-10-14 Python suite and shared-database isolation correction

- `pytest --collect-only -q` collected 942 tests before the cleanup-scope
  regression was added. The first broad run used the then-current `not e2e`
  selection and ended **4 failed, 928 passed, 5 skipped, 6 deselected** with
  82.10% coverage. Failures were imports from RAGFlow integration tests:
  missing `filelock`, `Cryptodome`, and `quart_auth`. Those tests had connected
  using `secrets.env` to `127.0.0.1:5432/postgres` as `ragflow`; that endpoint
  is the server's shared Pigsty PostgreSQL, not a disposable QA DB.
- Code-path review found that the four failures occurred before their intended
  writes/HTTP calls. `test_mineru_env_retired` was skipped before connecting
  because `peewee` is unavailable. The model-checker tests used a transaction
  and rolled it back. A read-only follow-up found zero current MinerU provider,
  instance, and legacy rows, but there was no pre-run snapshot, so this is not
  proof of historical state. No restoration or corrective DB write was made.
- Review found a pre-existing test teardown bug: MinerU cleanup compared a
  single-tenant baseline with a global provider query. Scoped the cleanup query
  to the tested tenant and added a regression test proving another tenant's
  provider is not selected for deletion.
- Added `tests/ragflow_qa_support.py` and changed mutating RAGFlow tests to
  require explicit opt-in, a loopback QA database named with `qa`/`test`, an
  external `RAG_PROJECT_BASE` config whose PostgreSQL fields match the explicit
  QA DSN, and a loopback QA API for fresh-registration coverage. Live Docmind
  parsing requires a separate paid-call opt-in. CI now excludes both `e2e`
  and `ragflow` markers from its default unit suite; all tests remain
  collectable and dedicated live acceptance remains required.
- RAGFlow selection without QA opt-in: **14 skipped** with explicit reasons
  (including the A2A case blocked by absent dedicated fleet keys); it made no
  API/database connection. Safe source/unit tests around those guarded modules:
  **3 passed**, plus the 3 QA-guard unit tests all passed separately.
  Subsequent default CI-style run:
  `pytest -q -m 'not e2e and not ragflow' --cov=extensions --cov-report=term
  --cov-fail-under=46` → **927 passed, 1 skipped, 19 deselected**, 82.10%
  coverage, above the 46% floor. Two existing async-test RuntimeWarnings were
  emitted. Ruff 0.16.9 across `extensions tests scripts` passed after fixes.
- Full clean-RAGFlow QA integration, full-stack remote access, provider-backed
  parsing, and candidate-version re-run remain NOT_RUN; the first unisolated
  attempt is explicitly not counted as acceptance evidence. See
  [local acceptance report](../../in-depth%20test/results/2026-10-14-local-acceptance.md).
- Tailscale follow-up: server `yalotein-remote` (`100.77.136.33`) and the
  owner's Mac peer `100.65.149.76` were both online; `tailscale ping` reached
  the Mac via DERP in 111 ms. `tailscale serve status --json` returned `{}`.
  This confirms node reachability only: no HTTPS/Web/API/remote-client request
  was sent, no Serve config was changed, and remote acceptance remains NOT_RUN.
- Gateway deployment gap found during M2 review: the prior Compose stack only
  started the platform API and Postgres, while its image omitted the built
  RAGFlow frontend. Added a pinned-image Web gateway service, ASGI entry point,
  and Docker build-context inclusion for `ragflow/web/dist`; updated deployment
  steps to build and package the UI. These changes have not replaced/restarted
  the existing long-running platform project.
- Fresh isolated local deployment verification for the updated Compose stack:
  generated three random temporary DB passwords, used a unique project and
  empty volume, capped Postgres at 768 MiB/1 CPU, platform API at 768 MiB/1 CPU,
  gateway at 512 MiB/0.5 CPU, and migration at 512 MiB/0.5 CPU. Compose built
  the image, applied migrations, and all three long-running services reached
  healthy. API `/ready`, gateway `/ready`, `/`, `/login`, and `/workbench` all
  returned HTTP 200. Headless Chromium opened gateway `/login`: title `RAGFlow`,
  visible UI text, zero page errors. The exact test project containers, image,
  network, and fresh data volume were removed afterward (cleanup exit 0).
  This is local foundation/UI shell evidence only; authenticated user actions,
  RAGFlow API workflows, Supabase-backed behavior and remote-client access were
  not exercised. Current production project remains the previous instance.
- Follow-up checks after gateway wiring: gateway/deploy/strict-gate unit suites
  passed 10/10; Ruff 0.16.9 passed across `extensions tests scripts`;
  `platform_deploy.py check` passed with its documented secret-file loading;
  `git diff --check` passed. No billable model/OCR requests were made.
- Actual backend proxy checks on a fresh isolated gateway: invalid `sk_am_`
  caller credential to `/tenant` returned HTTP 401; a server-derived RAGFlow
  API token was used only for `GET /api/v1/datasets?page=1&page_size=1`, which
  returned HTTP 200/API code 0; an in-memory scan confirmed that supplied token
  was absent from gateway logs. No corpus or user data was written. An earlier
  generic malformed Bearer probe returned HTTP 503 because the test stack had
  no Supabase JWT config and arbitrary Bearer strings select that optional
  auth plane; this was recorded as a configuration boundary, not an API-key
  failure.
- Wired optional Supabase URL and anon-key settings into the platform Compose
  service, with the URL blank by default and explicit documentation for a
  host-reachable gateway URL. In a fresh isolated stack configured to reach the
  existing host Supabase gateway, POST `/login` with a random nonexistent test
  address returned HTTP 401 and `/tenant` with a malformed JWT returned 401.
  Both checks were negative-only and created no Supabase account; the test
  Compose project/volume was removed. Successful login, refresh, signup,
  session persistence, RLS, and other Supabase behavior remain NOT_RUN.
- After the Supabase Compose wiring change, targeted gateway/deployment/strict
  gate tests passed 10/10; deployment Compose config check, full Ruff scan, and
  diff whitespace check passed again. No test containers/volumes with the
  `agents-memory-qa-*`, `agents-memory-gw-proxy-*`, or
  `agents-memory-supa-auth-*` prefixes remain.
- Fresh-Postgres MCP/Skill acceptance on the updated image: ran the Skill's real
  `memory_client.py selftest` over genuine MCP stdio and Postgres: **23/23
  steps passed**, including investigation, provenance/redaction, memory
  remember/recall/forget and scoped cleanup. Then created a random throwaway
  `sk_am_` key and ran `smoke_live_stdio.py` in separate stdio subprocesses:
  **21 tools discovered**, investigation/finding/ruled-out/provenance survived
  across sessions, and all corpus tools returned the expected honest degraded
  behavior. The two-key section correctly skipped because no RAGFlow API key
  was passed. No model/API key was present in either child process. All writes
  were confined to the fresh temporary database volume, removed with the
  Compose project (cleanup exit 0); no records were left in existing data.
- M3 remains incomplete: this run does not prove live corpus/embedding, team
  shared scope, remote MCP/CLI/Skill clients, Supabase positive account flows,
  RAGFlow parsing/retrieval, or all 148 inventory items. It is intermediate
  worktree evidence, not final candidate signoff.
- Direct CLI live checks on another fresh temporary Postgres volume passed:
  mint a throwaway key; start/list/recall an investigation; remember, cross-scope
  recall, forget and verify absence; create a team, add a member, and list team
  membership. A first harness display used the wrong list field name; source
  contract/tests show the documented field is `id`, and the complete scenario
  was rerun with an assertion on `id` (all assertions passed). All test records
  were inside the temporary volume, removed with the Compose project (exit 0).
  No model/RAGFlow credential was provided, so semantic indexing and corpus
  operations were not exercised.
- Built a Python wheel and sdist; the wheel contains the new gateway ASGI entry.
  Installed the wheel into an isolated target outside the checkout, then
  verified `extensions.memory.cli --help` and the installed gateway module
  import both exit 0. Temporary package artifacts were removed. UI assets are
  packaged by the Docker image, not the Python wheel.
- HTTP live flow against a third fresh DB volume passed through the isolated
  gateway: a temporary `sk_am_` key resolved `/tenant` (200); memory-only
  `/agent` accepted and persisted a message, and the next request in the same
  session recalled it (both 200, `memory-slice`); an omitted session was
  rejected with 400. No model API was configured, and the temporary DB volume
  and containers were removed with exit 0.

- Live memory-tools HTTP acceptance on 2026-10-14: created a fresh project-specific
  Compose/Postgres stack with random temporary credentials and loopback-only
  bindings. Through its real gateway, bearer auth and 21-tool catalog passed;
  unauthenticated/invalid keys, unknown operation, malformed JSON, and body key
  injection were rejected as expected. Investigation finding/ruled-out recall
  and memory remember/recall/forget with post-forget absence passed. Cleanup of
  temporary containers, volume, and project images succeeded. This is scoped to
  exercised verbs; all other tools, corpus features, Supabase flows, browser
  workflows, and remote clients remain outstanding. Evidence:
  [live HTTP report](../../in-depth%20test/results/2026-10-14-http-memory-tools.md).

- Extended isolated live tests on 2026-10-14 through the gateway: team create,
  member list, retention GET/PUT, invitation accept/decline and wrong-invitee
  rejection, role changes, sole-owner demote/remove guards, and member removal
  passed. Local-DSN CLI key list/revoke passed, and the revoked key was rejected
  immediately over HTTP. The CLI retention set path passed; enforce with an
  aged QA record and no RAGFlow index kept the source row and emitted the honest
  degradation warning (`index_noop`, 1 index failure, 0 purged). The positive
  index-backed purge remains BLOCKED. A first test harness placed its sole-owner
  assertion after granting a second owner and had an incorrect expectation; the
  disposable project was cleaned and the corrected full run passed. Evidence:
  [team/key/retention report](../../in-depth%20test/results/2026-10-14-team-and-keys-http.md).

- Isolated CLI memory checks on 2026-10-14 passed: `am start`, `am ruled-out`,
  `am redact-quote`, and `am investigations` ran as real CLI processes against a
  disposable Postgres volume. HTTP/FastMCP calls created the ruled-out and
  provenance records; CLI output was checked against them, and quote redaction
  was verified on a subsequent provenance read. All temporary resources were
  removed. `login`/`logout` and broker-backed auth remain untested while
  Supabase is paused. Evidence: [CLI memory report]
  (../../in-depth%20test/results/2026-10-14-cli-memory-acceptance.md).

- Revalidated the current frontend worktree on 2026-10-14: strict TypeScript
  passed and Jest passed 73/394. Oxlint exited 0 with 108 warnings, none in
  modified/untracked frontend paths; unchanged-path findings remain to review.
  Final current-source build passed in 55.11 s at a 3.5 GiB Node heap cap; the
  memory watchdog observed a 1.73 GiB minimum. A 4.3 GiB attempt crossed the
  1.5 GiB guard; the Vite child survived its npm wrapper, was identified, and
  was killed with its exact process group before the lower-heap rerun; no other
  service/process was stopped. Fresh preview served four routes and all 42
  HTML-linked assets with HTTP 200; headless Chrome rendered anonymous login with no JS exception or
  console error. Build warnings (PDF.js eval, Tailwind line-clamp duplication,
  up to 2.17 MiB chunks) and lint warning disposition remain for release review.
  Evidence: [frontend report](../../in-depth%20test/results/2026-10-14-frontend-revalidation.md).

- 2026-10-14: the current loopback A2A test fleet passed all 30 scripted HTTP
  assertions. The run confirmed health, directed chat/opinion calls, per-agent
  key rejection, session memory, multi-hop trace propagation, and isolated ACL
  allow/deny behavior. Model mode was disabled and no chat model configured.
  Temporary ACL fleet processes/files were cleaned; existing demo fleet stayed
  running. This is not integrated product A2A acceptance, so `advertised:a2a`
  remains NOT_RUN. Evidence: [A2A report]
  (../../in-depth%20test/results/2026-10-14-a2a-fleet.md).

- 2026-10-14: selected Workbench paths passed in headless Chrome against a
  fresh local Compose/Postgres stack: bad key was rejected; a temporary key
  created an investigation/finding; the finding was recalled after refresh and
  reconnect; disconnect cleared the screen; one HTML-like summary stayed inert
  text. The expected 401 was the only console error; no page exceptions occurred.
  This surfaced and fixed a Workbench favicon 404; the SVG route passes its
  security-focused asset test. Compose down removed its volume and the random
  credential directory; no full W-case is accepted. Evidence: [Workbench browser
  report](../../in-depth%20test/results/2026-10-14-workbench-browser.md).

- 2026-10-14: isolated PostgreSQL backup/restore subcheck passed. After
  writing a unique record through the real gateway, a custom-format dump was
  made, the disposable app/gateway were stopped, only its database was dropped
  and recreated, then `pg_restore --exit-on-error` succeeded. The restarted app
  became ready; the same temporary key authenticated and recalled the record.
  Compose teardown removed the test volume and private dump/credential files.
  This does not pass full D05 (files/indexes/off-host encryption/RPO/RTO remain).
  Evidence: [DB restore report]
  (../../in-depth%20test/results/2026-10-14-platform-db-restore.md).

- Strengthened the database restore check on 2026-10-14 using two distinct
  clean Compose projects and fresh volumes with different random DB-role
  passwords. A custom-format source dump restored into the clean target DB;
  after starting migrations/API/gateway, the original temporary key authenticated
  and the exact finding was recalled through the target gateway. Both projects
  and the private dump/credential files were removed. Files/indexes, encrypted
  off-host backup, RPO/RTO, and full clean-host recovery remain untested; D05 is
  still partial. See [DB restore evidence]
  (../../in-depth%20test/results/2026-10-14-platform-db-restore.md).

- 2026-10-14: added the Workbench SVG favicon to setuptools package data after
  the browser test exposed that new static assets also need to ship in wheels.
  Rebuilt the wheel and sdist; verified both contain the icon, installed the
  wheel outside the checkout, and read the SVG through `importlib.resources`.
  This current-worktree check does not replace final candidate packaging tests.

- 2026-10-14: isolated PostgreSQL fault/recovery subcheck passed on a fresh
  Compose project and volume. During a database stop, API liveness remained
  HTTP 200 and readiness returned HTTP 503; after database restart, readiness
  returned HTTP 200 and a QA sentinel row survived. A first harness attempt
  tried to create the sentinel with the restricted app role and was correctly
  denied before fault injection; that isolated project was cleaned. The
  corrected run used the disposable DB administrator and passed. Final project
  cleanup returned 0, and no QA container/volume/network/listener remained.
  This does not test gateway requests, in-flight operation semantics, retries,
  RAGFlow/Redis/model failures, or soak; D04 remains partial. Evidence:
  [Postgres fault/recovery report]
  (../../in-depth%20test/results/2026-10-14-postgres-fault-recovery.md).

- 2026-10-14: reran secret scanning. The current tracked-file scan passed with
  zero findings; the `HEAD` history scan returned 67 matches and exit 1. Values
  are not recorded here. This count does not establish how many are active
  credentials: each historical match still needs classification, and account
  owners must rotate any real provider credential. Other refs, release packages,
  and image layers were not scanned; release hygiene remains blocked. Evidence:
  [secret scan report]
  (../../in-depth%20test/results/2026-10-14-secret-scan.md).

- 2026-10-14: a fresh Compose project passed a container-recreation subcheck.
  After writing an isolated Postgres sentinel and recording the three service
  container IDs, `down` without `-v` retained the named volume; `up -d --build`
  recreated every service with new IDs, API readiness returned, and the sentinel
  survived. `down -v --remove-orphans` then returned 0 and removed the QA data.
  This does not simulate host/Docker daemon restart or a clean-host recovery;
  D03 remains partial. Evidence: [container recreation report]
  (../../in-depth%20test/results/2026-10-14-container-recreation.md).

- 2026-10-14: replayed the documented platform deployment in a clean temporary
  source copy. `npm ci`/production build, two idempotent `init` calls, config
  check, `up`/`status`, API/gateway readiness, and gateway `/`/`login` passed;
  documented `down` retained the named volume before final isolated cleanup.
  The first replay found `up` returned before gateway health was ready. The
  helper now uses Compose `--wait` with a 180 s timeout, and accepts a validated
  project-name override so QA/parallel installs cannot collide with the default
  project. A subsequent clean replay reached all healthy states before `up`
  returned. `tests/test_platform_deploy.py` now passes 10/10 and Ruff is clean.
  During cleanup audit, 36 stale QA image tags from prior disposable projects
  were found unreferenced by any container and removed; no running service image
  or container was touched. Evidence: [clean deployment replay]
  (../../in-depth%20test/results/2026-10-14-clean-deployment-replay.md).

- 2026-10-14: reviewed the current Oxlint list and fixed one actual stale-URL
  dependency in shared-chat session initialization. URL-derived `data_*`
  parameters are now memoized until the router params change and included in
  the session callback dependencies; a regression test confirms identity
  stability across rerenders. Full frontend Jest passed 74/395, strict TS passed,
  and a guarded production build passed in 57.45 s (minimum MemAvailable 1.81
  GiB). The full lint rerun is 106 warnings / 0 errors, zero warnings on changed
  frontend paths; the finding inventory was refreshed. Existing build warnings
  remain. Evidence: [frontend revalidation]
  (../../in-depth%20test/results/2026-10-14-frontend-revalidation.md).

- 2026-10-14: reviewed the shared `Input` component's two ineffective memo
  warnings. Its memo invalidated every render because `handleChange` and
  `restProps` were newly created while other props were omitted. Removed the
  memo and added a test for controlled values, updated event handler, and
  password visibility. Full Jest passed 75/396, strict TS passed, and the
  guarded production build passed in 54.27 s with minimum MemAvailable 1.92
  GiB. Full Oxlint is now 104 warnings / 0 errors, no warning on changed
  frontend paths. Updated the inventory and M1 summary.

- 2026-10-14: rendered the latest production preview login route in headless
  Chrome via CDP. The password input toggled from hidden to visible and back;
  there were no browser console errors or JavaScript exceptions. The temporary
  Vite preview and Chrome profile were stopped/removed. See [frontend evidence]
  (../../in-depth%20test/results/2026-10-14-frontend-revalidation.md).

- 2026-10-14: fixed the dataset file-log table's missing route/data-source memo
  dependencies; a stable callback now supplies current row detail, and an
  unnecessary debug log was removed. Focused Oxlint and strict TS passed; full
  Jest remained 75/396. Latest full lint is 102 warnings / 0 errors, with no
  warning on changed paths. The guarded production build passed in 55.64 s with
  minimum MemAvailable 1.90 GiB.

- 2026-10-14: on that newest production build, a fresh loopback preview served
  `/`, `/login`, `/conf.json`, and `/workbench`; headless Chrome CDP observed no
  HTTP error responses, failed resource requests, console errors, or JavaScript
  exceptions, and password visibility toggled and restored. The preview and
  isolated browser profile were removed. Evidence: [frontend report]
  (../../in-depth%20test/results/2026-10-14-frontend-revalidation.md).

- 2026-10-14: ran the six `/agent` deterministic memory-slice end-to-end tests
  against a newly provisioned disposable PostgreSQL 16 container. Provisioned
  the two test roles and schema, applied migrations 0001–0008, and explicitly
  bound both app/migration DSNs to the loopback QA port. All six tests passed
  (0.83 s); the container was removed by the command's exit trap. This does not
  exercise model-backed orchestration, Supabase JWT/session behavior, RAGFlow,
  or remote clients. See [isolated `/agent` E2E report]
  (../../in-depth%20test/results/2026-10-14-agent-slice-e2e.md).

- 2026-10-14: executed the repository's marked A2A pytest suite against the
  existing loopback demo fleet after loading only the three A2A keys from the
  ignored `secrets.env` (no values logged). `tests/test_real_a2a.py` passed 7/7
  in 0.37 s. The fleet's model-backed mode was disabled; no paid call occurred.
  This complements, but does not expand beyond, the 30/30 assertion A2A demo
  report. Product-level Skill/MCP/CLI integration, remote A2A, model-backed
  replies, and fault/load coverage remain untested.

- 2026-10-14: audited and repaired React Hook dependency warnings across agent
  form watchers, dataset filtering/source metadata, memory message actions,
  Langfuse configuration, avatar dragging, document previews, prompt variables,
  and the global-variable modal. The modal now submits through its actual submit
  handler instead of logging submitted data. JSON editor initialization reads
  latest props from a ref without recreating the editor for each render. Full
  TypeScript and Jest passed (75 suites / 396 tests). Oxlint fell from 102 to
  73 warnings / 0 errors; there are no React Hook dependency findings and no
  findings in 151 changed/untracked frontend paths. The guarded production build
  passed in 55.27 s with minimum MemAvailable 1,647,788 KiB (~1.57 GiB), just
  above the 1.5 GiB stop threshold. Production preview routes and all 42
  root-linked assets returned HTTP 200; the preview was shut down. See
  [frontend revalidation]
  (../../in-depth%20test/results/2026-10-14-frontend-revalidation.md).

- 2026-10-14: completed a second independent clean-copy platform deployment
  replay. The 744 MiB source copy excluded local virtualenvs, model/language
  caches, credentials, generated UI output, and runtime logs. `npm ci` and the
  guarded production build passed (54.79 s; minimum MemAvailable 1,712,668 KiB,
  ~1.63 GiB). A fresh Compose project/volume migrated successfully and reached
  healthy Postgres, API, and gateway. API health/readiness, gateway readiness,
  `/`, `/login`, and `/workbench` all returned HTTP 200. The project-scoped
  `down --rmi local -v` cleanup removed containers/images/network/volume; audits
  found no scoped resources, listening ports, Compose project, or temp copy.
  npm still reports six packages with install scripts outside its allowlist;
  runtime impact is not yet classified. See [second clean deployment replay]
  (../../in-depth%20test/results/2026-10-14-clean-deployment-replay-2.md).
- 2026-10-14: refreshed current-worktree frontend gates after resolving the
  remaining Oxlint findings. Strict TypeScript passes; Oxlint scanned 1438
  files with zero diagnostics; Jest passed 75/396; a guarded production build
  passed in 55.66 s with minimum MemAvailable 1,706,192 KiB (~1.63 GiB); a
  fresh preview returned 200 for four routes and all 42 linked assets. Full
  release-candidate and authenticated browser acceptance remain outstanding.
  See [frontend revalidation](../../in-depth%20test/results/2026-10-14-frontend-revalidation.md).
- 2026-10-14: read-only server inventory found eight running containers across
  the platform, A2A demo fleet, and standalone deep-test Postgres; Supabase's
  eleven containers remain stopped and retained. Host MemAvailable was 6.2
  GiB and running-container memory totaled about 303 MiB at sampling time.
  No services or data were removed. See [service inventory]
  (../../in-depth%20test/results/2026-10-14-server-services.md).
- 2026-10-14: tested MCP `index_projection_stats` through the genuine SDK stdio
  client on a fresh tmpfs PostgreSQL 16 container with a 512 MiB limit, real
  migrations, and a one-time key. The 21-tool list was exact, valid auth returned
  the expected integer counters, invalid auth returned `UNAUTHORIZED`, and the
  disposable container was removed without creating persistent storage. The
  local leaf is interim PASS; remote access and corpus/index consistency remain
  NOT_RUN. See [focused evidence]
  (../../in-depth%20test/results/2026-10-14-mcp-index-stats.md).
- 2026-10-14: the vendored RAGFlow Python SDK package had a missing declared
  README and deprecated license metadata. Added installation/use/cost guidance,
  changed metadata to SPDX `Apache-2.0`, then built sdist+wheel with zero
  warnings and installed/imported the wheel outside the checkout. A read-only
  live API attempt did not run because the current platform's RAGFlow key/base
  URL values are empty. No service data changed and `advertised:sdk` remains
  NOT_RUN. See [SDK package evidence]
  (../../in-depth%20test/results/2026-10-14-python-sdk-package.md).
- 2026-10-14: reran the default CI-style Python gate on the current worktree:
  934 passed, 1 skipped, 19 deselected in 35.10 s; coverage 82.12% against the
  46% floor. The first run had two fake-Redis `scan_iter` warnings, later fixed
  and revalidated without warnings in 34.55 s (see the following entry). The
  deselected live E2E/RAGFlow cases are not acceptance passes, and this does not
  sign off a frozen release candidate. See [revalidation evidence]
  (../../in-depth%20test/results/2026-10-14-local-acceptance.md#current-worktree-python-gate-revalidation-2026-10-14).

- 2026-10-14: a focused headless-Chrome check rendered a controlled one-page
  PDF through the production UI `/document/:id?ext=pdf` route. Both intercepted
  preview requests returned 200; the actual PDF.js viewer produced a 770×997
  canvas, visible text-layer content, and sampled non-white pixels, with no
  page exception, console error, or HTTP response >=400. The fixture and browser
  profile were temporary; no backend data or external service was used. This
  does not cover authenticated document loading, multipage/CJK/zoom/highlights,
  nor mark aggregate W07/R07 PASS. See [PDF browser evidence]
  (../../in-depth%20test/results/2026-10-14-pdf-preview-browser.md).

- 2026-10-14: fixed two cache-test RuntimeWarnings by making the failing
  `scan_iter` double return a raising async generator, matching the real
  `redis.asyncio` iterator contract. Focused reliability tests passed 11/11;
  the then-default Python gate reported 934/1/19 (34.55 s, 82.12% coverage)
  with no warnings. This historical result is **superseded and unaccepted**:
  later review found that tests could fall back to a shared PostgreSQL target,
  and no pre-run snapshot proves isolation. The current safe default and isolated
  database evidence are recorded in the later CI revalidation entry. This is
  mutable-worktree evidence; E2E/RAGFlow tests remained excluded.
  See [acceptance report]
  (../../in-depth%20test/results/2026-10-14-local-acceptance.md#cache-reliability-warning-follow-up-2026-10-14).

- 2026-10-14: deployed a fresh memory-only Compose project with a new database
  volume and credentials; bound its gateway only to server Tailscale IP
  `100.77.136.33:18443` and kept API on loopback. Server-originated requests to
  `/ready`, `/`, `/login`, and `/workbench` returned 200; this is not remote
  acceptance because same-host Tailscale-IP traffic is locally routed. The one
  authorized SSH attempt to the online Mac peer timed out on TCP/22, so no
  remote HTTP request was sent. Tailscale Serve was not configured. The isolated
  containers, local images, network, volume, and env file were removed; existing
  services were not targeted. All 148 remote feature rows remain NOT_RUN. See
  [remote probe report]
  (../../in-depth%20test/results/2026-10-14-remote-tailnet-probe.md).

- 2026-10-14: a read-only provider prerequisite check found platform API
  `/ready` and RAGFlow `/api/v1/system/version` returned 200; RAGFlow hybrid
  ports 9381/9384 refused connections. A presence-only scan (no credential
  values read/printed) found Agent/OpenRouter/RAGFlow/embed/OCR/Tavily/DeepL/
  QWeather test settings unset or placeholders. No provider/model request was
  made. Live SDK/corpus/Agent/parser/tool acceptance therefore remains NOT_RUN
  or BLOCKED. See [provider access inventory]
  (../../in-depth%20test/results/2026-10-14-provider-access-inventory.md).

- 2026-10-14: the live local RAGFlow dataset-list route returned HTTP 401 to a
  no-credential read-only request. This proves missing-credential rejection
  only; no dataset response was read and no authenticated SDK/corpus acceptance
  was earned. See [provider access inventory]
  (../../in-depth%20test/results/2026-10-14-provider-access-inventory.md).

- 2026-10-14: a bounded attempt to initialize upstream Wikipedia/arXiv/
  DuckDuckGo tools stopped before any public query because importing the
  RAGFlow Agent registry requires runtime modules absent from the test
  environment (`json_repair`, `peewee`, `filelock`, among others). Only small
  client wheels were staged under `/tmp` and then removed; repo and `.venv`
  remained unchanged, and no third-party query was sent. Real tool workflows
  remain NOT_RUN pending the full matching RAGFlow Agent runtime.
  See [provider/runtime inventory]
  (../../in-depth%20test/results/2026-10-14-provider-access-inventory.md).

- 2026-10-14: removed the duplicate Tailwind line-clamp plugin registration and
  unused package/lock entry (Tailwind 3 already emits those utilities). Guarded
  production build passed in 56.55 s; minimum MemAvailable was 1,884,092 KiB
  (~1.80 GiB) over the 1.5 GiB stop threshold. Built CSS still includes
  line-clamp-1/2 and the duplicate-plugin warning is gone. Upstream PDF.js eval
  and chunks up to ~2.17 MiB remain warnings. See [frontend report]
  (../../in-depth%20test/results/2026-10-14-frontend-revalidation.md#sixth-same-day-addendum-duplicate-tailwind-plugin-cleanup).

- 2026-10-14: served the just-built UI from a fresh loopback Vite preview after
  the line-clamp plugin removal. `/`, `/login`, `/conf.json`, and `/workbench`
  returned 200; all 42 root-linked assets returned 200. The preview process was
  stopped and port 4176 was released.

- 2026-10-14: classified the ~2.17 MiB AntV warning from the current build.
  The generated root HTML directly links 42 assets and none is the AntV bundle;
  graph/visualization route chunks reference it for on-demand loading. This
  build-graph observation is not runtime performance evidence; no chunking code
  was changed and graph-route timing remains NOT_RUN. See [frontend report]
  (../../in-depth%20test/results/2026-10-14-frontend-revalidation.md#chunk-loading-classification-2026-10-14).

- 2026-10-14: at the owner's request, temporarily stopped the five `am-deep-test-fleet` containers (three demo agents, Redis, pgvector Postgres), retaining all containers and data. Platform API/Postgres and standalone deep-test Postgres remain running. A2A demo-fleet scenarios cannot be rerun until the stack is restarted and healthy; prior 30/30 and 7/7 results remain historical run evidence, not current-candidate acceptance. Product `advertised:a2a` integration remains NOT_RUN. The stopped fleet used about 159 MiB in the prior sample; host MemAvailable after stop was 6.3 GiB, so this modest reduction does not establish memory as the root cause. See [server services record](../../in-depth%20test/results/2026-10-14-server-services.md#temporary-pause-2026-10-14).

- 2026-10-14: current-worktree read-only CI revalidation passed `.venv/bin/ruff check .`, tracked insecure-default secret scan (0 findings), and pytest collection (initially 953 tests; later collection was 954). The old 934/1/19 default result was later superseded for DB isolation. The current safe default result is 450 passed, **485 DB skips plus 1 A2A-key-guard skip**, 19 deselected, at 63.12%. The A2A demo fleet remains deliberately stopped; no live service or Compose image build was started in this read-only substep. See [CI revalidation report](../../in-depth%20test/results/2026-10-14-ci-revalidation.md).

- 2026-10-14: initial replay of CI's Postgres-backed steps against a fresh loopback-only disposable PostgreSQL 16 container: memory/auth 573/573, credential endpoint tests 24/24, and `pytest -q -m e2e` 6 passed with 1 A2A-key-guard skip (947 deselected). These credential/E2E figures were superseded by the later replay after adding the real HTTP key lifecycle test: 25 credential tests passed and E2E had 948 deselected. The one-shot container was removed and verified absent. The A2A skip is not acceptance; the fleet remains intentionally stopped. Full release gates remain outstanding. See [CI service-job evidence](../../in-depth%20test/results/2026-10-14-ci-revalidation.md#disposable-postgres-ci-service-job-replay-same-day).

- 2026-10-14: CI Compose config and agent image build passed using a temporary override and unique temporary tags; no services were started, and the three temporary tags were removed/verified absent. All Dockerfile steps were cache hits, so cold-cache and fresh registry behavior remain untested. Paused fleet containers and original tags were untouched. See [CI revalidation](../../in-depth%20test/results/2026-10-14-ci-revalidation.md#compose-image-build-ci-step-same-day).

- 2026-10-14: repeated the isolated CI agent image build with `--no-cache`; Debian and direct Python dependencies were downloaded/installed and all three images exported. The standard pip root-user build warning appeared before the runtime user switch; direct requirements are pinned but transitive versions are not hash-locked. Unique image tags were removed/verified absent, no service started, and the paused fleet was untouched. See [CI revalidation](../../in-depth%20test/results/2026-10-14-ci-revalidation.md#cold-application-layer-compose-build-same-day).

- 2026-10-14: added a real-Postgres HTTP key lifecycle integration regression and reran the credential endpoint suite: 25/25 passed. It proves mint/list-without-plaintext/revoke/list-as-revoked/resolver-deny using committed DB rows. JWT verification is stubbed; no Supabase login/GoTrue call ran. Updated only the three supported feature-matrix rows (`POST /provision-key`, `GET /keys`, `DELETE /keys/{key_id}`) to interim local PASS; overall status is now 52 PASS/7 BLOCKED/89 NOT_RUN, remote 148 NOT_RUN. See [HTTP lifecycle evidence](../../in-depth%20test/results/2026-10-14-ci-revalidation.md#http-key-endpoint-lifecycle-follow-up).

- 2026-10-14: DB test safety audit found the historical root pytest policy allowed `secrets.env` fallback to `127.0.0.1:5432/postgres` for write-capable DB tests. Added a root pytest guard requiring explicit loopback QA DSN/database naming and constrained migration DSN; changed the CI memory job database to `agents_memory_qa`. The old 934/1/19 default-suite results are superseded because isolation cannot be proved (no pre-run snapshot), and no historical residual claim is made. New safe default run: 450 passed, 485 DB tests skipped without QA opt-in plus 1 A2A-key-guard skip, 19 deselected, 63.12% coverage; explicit fresh QA DB jobs passed 573 memory/auth, 25 credential, 6 E2E with only the A2A-key guard skipped. See [isolation correction](../../in-depth%20test/results/2026-10-14-ci-revalidation.md#test-database-isolation-correction).

- 2026-10-14: feature-matrix structural audit regenerated the 148 source/advertised IDs and matched the matrix exactly, verified 71 unique W/R/D browser/deployment cases, validated statuses and all evidence paths, and confirmed 52 local PASS / 7 BLOCKED / 89 NOT_RUN with all remote rows NOT_RUN. This is catalog integrity evidence only; grouped README claims still need leaf-level coverage and execution. See [matrix audit](../../in-depth%20test/results/2026-10-14-feature-matrix-audit.md).

- 2026-10-14: audited frontend install-script warnings using npm 11.19.0 dry-run, locked package metadata and script contents. No script was executed. The six scripts are unapproved under this npm policy; the exact `less@4.5.1` tarball matches lock integrity and its postinstall may call `pnpm exec playwright install` only in a qualifying non-CI monorepo. The clean Linux x86_64 `npm ci` + production build already passed under the warning policy; older npm and other architectures remain unverified. See [install-script audit](../../in-depth%20test/results/2026-10-14-npm-install-scripts-audit.md).

- 2026-10-14: reran the isolated deployment/Gateway/memory HTTP/Agent graph/strict release-gate regression subset on the current worktree: 29/29 passed. No database, Supabase, RAGFlow, external provider, or paused A2A fleet was used; no matrix row was promoted to live PASS. See [regression evidence](../../in-depth%20test/results/2026-10-14-platform-safety-regressions.md).

- 2026-10-14: rechecked the local RAGFlow version endpoint (HTTP 200) and tried to load its upstream tools in the Python 3.13 QA interpreter with selected locked dependencies in `/tmp`. The registry/Canvas import pulled in the shared vector/database runtime; installing the locked Infinity SDK required a NumPy source build, and later Canvas construction failed in the incomplete dependency target with a SQLGlot incompatibility. The repo-local RAGFlow environment is Python 3.10 while current metadata requires 3.13. No tool query was sent and all temporary dependencies/logs were removed. Live public-tool acceptance remains NOT_RUN; see [provider inventory follow-up](../../in-depth%20test/results/2026-10-14-provider-access-inventory.md#python-313-runtime-follow-up-2026-10-14).

- 2026-10-14: corrected `feature_inventory.py` to count only classes declaring `component_name`; added a regression test. This removes three non-callable helper-class false positives from the tool category. The generated inventory and matrix now contain 145 rows (21 component classes, 28 tool-folder component classes); local statuses are 52 PASS / 7 BLOCKED / 86 NOT_RUN, and all 145 remote rows are NOT_RUN. All removed rows were NOT_RUN without evidence. Targeted inventory test passed 1/1. The prior 148-row audit is retained as a pre-correction snapshot; see [audit addendum](../../in-depth%20test/results/2026-10-14-feature-matrix-audit.md#same-day-correction-helper-classes-removed-from-the-denominator).


### 2026-10-14 README claim traceability

Expanded `in-depth test/web-cases.md` with compressed investigation recall/provenance/idempotent ruled-out checks (W31–W33), independent cases for all 15 dataset chunking templates plus DeepDoc/model/chat/embed/admin cases (R35–R61), real Claude Code/Cursor MCP cases, and an installed Python SDK HTTP lifecycle case. `in-depth test/readme-feature-coverage.md` maps README feature claims to these cases and feature-matrix rows. This changes the test specification only; statuses and release decision do not change. Current spec: 104 unique cases; current matrix: 52 local PASS, 7 BLOCKED, 86 NOT_RUN; remote 145 NOT_RUN; NOT_RELEASE_READY. README explicitly says its single-agent RAG path is not runnable in this snapshot, which remains an implementation/release blocker under the owner's full-README scope.

- 2026-10-14: reran the Memory Skill's live `selftest` on a fresh PostgreSQL 16
  container (512 MiB/1 CPU, tmpfs data, loopback-only dynamic port). Applied all
  eight current migrations; real MCP stdio with a throwaway API key passed 23/23
  steps, including cross-process recall, provenance redaction, forget, and cleanup
  of 15 scoped rows. The test honestly returned degraded for corpus/search because
  no RAGFlow credentials were configured. The container was removed; platform DB,
  Supabase, RAGFlow, and external providers were untouched. `advertised:skill` is
  now interim local PASS; Claude Code/Cursor client acceptance and remote remain
  NOT_RUN. Overall matrix is 82 PASS / 14 BLOCKED / 52 NOT_RUN (148 rows),
  NOT_RELEASE_READY. See [Skill live E2E](../../in-depth%20test/results/2026-10-14-memory-skill-live-postgres-e2e.md).

- 2026-10-14: ran production Canvas `ExeSQL` against a fresh PostgreSQL 16 container (512 MiB/1 CPU, tmpfs, loopback-only random port). SELECT returned the expected one-row limited result with Decimal/date serialization. A data-modifying CTE bypassed the prefix DML check and returned the deleted row; PostgreSQL rolled the uncommitted transaction back when the connection closed, so the disposable table retained both rows. This is a safety/correctness gap; `tool:ExeSQL` is BLOCKED pending read-only policy coverage. The test-only host-validator override allowed exactly loopback in this harness; existing SSRF tests separately cover rejection and public-IP pinning. Container removed, existing services untouched. See [ExeSQL live PostgreSQL report](../../in-depth%20test/results/2026-10-14-ragflow-exesql-live-databases.md).

- 2026-10-14 follow-up: repaired the ExeSQL CTE bypass found by the live Postgres run. Added an explicit SQLGlot dependency and fail-closed AST policy that permits query roots only, rejects nested DML/DDL, SELECT INTO, and locking clauses before DB connection; added dialect query contracts and write rejection regressions. The disposable PostgreSQL Canvas replay now passes SELECT and rejects the same modifying CTE while preserving both rows. Targeted tests 21/21 and full tool-directory tests 168/168 passed; changed-file Ruff import checks and `git diff --check` passed. Other database backends still need live driver acceptance, so the feature row stays BLOCKED. See [ExeSQL live test and fix evidence](../../in-depth%20test/results/2026-10-14-ragflow-exesql-live-databases.md).

- 2026-10-14 ExeSQL backend follow-up: repeated the production Canvas positive SELECT and CTE/DML rejection against a disposable MySQL 8.0.39 container (768 MiB/1 CPU, tmpfs, loopback-only random port). SELECT serialization and max-record limit passed; MySQL `WITH ... DELETE` was rejected before connecting and both rows remained. Container removed and existing services untouched. PostgreSQL and MySQL now have live driver evidence; MariaDB, OceanBase, MSSQL, DB2, and Trino remain untested, so `tool:ExeSQL` stays BLOCKED. Evidence is in [ExeSQL live database report](../../in-depth%20test/results/2026-10-14-ragflow-exesql-live-databases.md).

- 2026-10-14: expanded the ExeSQL SQLGlot policy regression matrix to test DML/DDL rejection for all seven configured DB type dialects, including CTE-prefixed DELETE forms. The full tools directory now passes 204/204 (the earlier 168 count is superseded); the changed-file Ruff import check and lockfile consistency check pass. Live SELECT and CTE rejection were verified only on PostgreSQL and MySQL; remaining five DB drivers stay outstanding.

- 2026-10-14: reviewed the missing advertised Bing integration against current Microsoft primary documentation. The legacy direct Bing Search API UI is not an appropriate new implementation target. Current Foundry Grounding with Bing Search needs a Foundry project/model deployment, connected Bing resource, Entra auth and an explicit spend allowance; Microsoft documents extra usage costs and data flowing outside the Azure compliance boundary. No resource or credential was accessed and no request was made. `tool:Bing` remains BLOCKED. Owner decision/resource prerequisites are recorded in [Bing integration requirements](../../in-depth%20test/results/2026-10-14-bing-grounding-provider-requirements.md).

- 2026-10-14 ExeSQL MariaDB follow-up: exercised the production Canvas against a disposable MariaDB 11.4 container (512 MiB/1 CPU, tmpfs, loopback-only random port). SELECT result/limit/Decimal conversion passed; a CTE-prefixed DELETE was rejected before DB connection and both rows remained. Container and the newly pulled image were removed. PostgreSQL, MySQL and MariaDB now have live evidence; OceanBase, MSSQL, DB2 and Trino remain untested. See [ExeSQL live database report](../../in-depth%20test/results/2026-10-14-ragflow-exesql-live-databases.md).

- 2026-10-14: current-state matrix audit found a stale inventory test and category summary after adding `RewriteQuestion`, `WaitingDialogue`, and the still-missing UI-only Bing row. Updated regression expectations to 23 operator/29 tool rows and explicitly assert those entries; refreshed category counts and README traceability. `tests/test_feature_inventory.py` + `tests/test_strict_live_gate.py`: 4/4 passed. Regenerated inventory exactly matches all 148 matrix IDs/categories (18 advertised, 19 CLI, 23 HTTP, 21 MCP, 23 operator, 15 parser, 29 tool); all statuses/evidence remain independently checked. This is audit/test correctness, not product acceptance.

- 2026-10-14: expanded the provider-free parser template runner with Book TXT, Laws TXT, One TXT, QA TSV, and Manual DOCX fixtures. The production parser chunk functions retained the unique fixture marker in all five runs; combined with the previous Naive TXT, Tag, Email, and Table cases, nine template functions now have reproducible local evidence. No RAGFlow API/database/index/provider was called. The parser matrix rows remain NOT_RUN pending upload/task/persistence/index/retrieval acceptance. `run_ragflow_parser_template_smoke.py` exited 0; see [parser smoke report](../../in-depth%20test/results/2026-10-14-parser-template-chunk-smoke.md).

- 2026-10-14 follow-up: reproduced the nine-template RAGFlow chunk smoke in the locked Python 3.13 runtime; all assertions passed with `provider_calls=0` and `persistence=none`. Re-ran the deterministic production Canvas operator runner (15 registered deterministic components in its report) and the two-round `WaitingDialogue` pause/resume runner; both passed with no external-service calls. Ruff check, formatting, `py_compile`, and `git diff --check` passed after formatting two QA runners. No matrix status changed: 82 local PASS / 15 BLOCKED / 51 NOT_RUN; all 148 remote rows remain NOT_RUN, and acceptance is `NOT_RELEASE_READY`. The parser report records exact scope and dependency warnings; Canvas evidence remains local deterministic subtests, not full UI/provider acceptance.
- 2026-10-14 inventory integrity recheck: regenerated the source inventory and asserted exact `(id, category)` equality with `feature-matrix.json` (148/148 unique rows); `tests/test_feature_inventory.py` and `tests/test_strict_live_gate.py` passed 4/4. The current matrix remains 82 local PASS / 15 BLOCKED / 51 NOT_RUN, 148 remote NOT_RUN, `NOT_RELEASE_READY`.
- 2026-10-15 Workbench memory browser follow-up: extended the real Chromium acceptance runner to exercise the actual memory forms and API for W10–W14 on a fresh disposable Compose/PostgreSQL project. Exact thread scope, same-identity opt-in cross-scope, other-identity isolation, namespace/thread/count summaries, latest-thread recall, forget followed by empty recall, and honest semantic-search degradation all passed. The complete runner also repeated W01–W09 and W31–W33: 0 page errors, 0 unexpected console errors, invalid-key 401 and foreign-investigation 404 expected; disposable containers/images/networks/volumes all cleaned (0 remain). Two earlier attempts found only harness issues (checkbox setting and returning to the Investigation UI group); after correction the complete run passed. No Supabase, RAGFlow, LLM/provider, or existing database was contacted. Matrix aggregate remains NOT_RUN because full Workbench and positive index/corpus/team flows are still open; new evidence: [Workbench memory browser report](../../in-depth%20test/results/2026-10-15-workbench-memory-browser.md).
- 2026-10-14 WaitingDialogue UI/runtime contract follow-up: added a regression test using the real form persistence hook and agent graph store. It verifies input array → keyed Canvas object conversion, outputs matching inputs, and prompt edits persisting without losing the input contract. Targeted Jest 1/1, TypeScript, Oxlint, Oxfmt, and `git diff --check` passed. Evidence: [WaitingDialogue UI form report](../../in-depth%20test/results/2026-10-14-waiting-dialogue-ui-form.md). The feature row's interim local PASS is unchanged; full browser workflow and remote acceptance remain NOT_RUN.
- 2026-10-14 parser-template follow-up: added an in-memory PPTX fixture to the production `presentation.chunk` path. The generated slide's unique marker survived `RAGFlowPptParser` and chunk tokenization; the expanded ten-template runner passed with no provider calls or persistence. The smoke report and matrix overview now describe ten formats. The 15 end-to-end parser acceptance rows remain NOT_RUN because this does not exercise RAGFlow upload/task/index/retrieval lifecycle.
- 2026-10-14 parser follow-up: added a real Paper PDF chunk-function fixture using a generated text-only PDF and the production `Plain Text` parser branch. The marker survived chunking; no OCR, vision model, API, persistence, or provider was used. The reproducible runner now covers eleven template chunk functions. The Paper layout/figure path and all complete upload/task/index/retrieval acceptance rows remain untested.
- 2026-10-14 frontend regression follow-up: after adding the WaitingDialogue form persistence-hook test, the full current Jest suite passed 77/77 suites and 399/399 tests (`jest --runInBand --no-cache`, 19.54 s). The new test also passes strict TypeScript, targeted Oxlint, and Oxfmt. It does not close full authenticated Canvas browser acceptance; see [frontend revalidation](../../in-depth%20test/results/2026-10-14-frontend-revalidation.md#waitingdialogue-form-regression-follow-up-2026-10-14).
- 2026-10-14 RAGFlow MCP baseline: the 17 tests under `ragflow/test/unit_test/mcp` passed in the isolated Python 3.13.15 runtime after adding pytest 8.4.2 and lock-pinned pytest-asyncio 1.3.0 to that temporary environment only. Coverage is limited to mocked pagination/cache helper contracts; no live MCP transport or retrieval call ran. This does not close the Layer 2 tool-orchestration gap or upgrade matrix results. See [RAGFlow MCP unit report](../../in-depth%20test/results/2026-10-14-ragflow-mcp-unit-tests.md).
- 2026-10-14 Layer 2 Agent implementation follow-up: added a model-callable, read-only `ragflow_retrieval(question)` tool over RAGFlow MCP. The adapter obtains its dataset id from `MemoryRepo`'s tenant binding, forces that id and bounded retrieval parameters, and rejects cross-dataset response chunks before citation mapping or memory persistence. The model cannot list datasets/chats or call mutation tools. Platform Compose now configures the private MCP URL. Agent graph/adapter tests pass 16/16; Ruff, format, Compose config (quiet, using git-ignored secrets input), and diff checks pass. No live MCP/model/API calls were made; `advertised:full-agent` remains BLOCKED and `tool:Retrieval` remains NOT_RUN. See [Agent RAGFlow MCP tool-loop report](../../in-depth%20test/results/2026-10-14-agent-ragflow-mcp-tool-loop.md).
- 2026-10-14 agent MCP follow-up regression: expanded verification across graph, MCP adapter, and `RagflowIndex` tests: 30/30 passed. Ruff check/format, Python compile, Compose configuration using `secrets.env` in quiet mode, and `git diff --check` passed. Inventory remains 148 rows / 82 local PASS / 15 BLOCKED / 51 NOT_RUN / all remote NOT_RUN; exact source id/category set matches and every evidence link resolves. No status is upgraded to live acceptance; the tool-loop report defines the current boundary.
- 2026-10-14 RAGFlow MCP transport follow-up: started the repository's actual Starlette Streamable HTTP server on a random loopback port with an in-process fake connector, then used the MCP Python client for initialize, tool listing, and `ragflow_retrieval`. The fake connector observed the forwarded test API key, tenant dataset ID, empty document IDs, page_size=5, top_k=32, and force_refresh=false; returned fixture chunk parsed successfully. Exit 0; ephemeral server shut down. This proves transport/protocol and argument forwarding only, not live RAGFlow/corpus, application Agent flow, or provider quality. `tool:Retrieval` remains NOT_RUN, `advertised:full-agent` remains BLOCKED, and acceptance remains `NOT_RELEASE_READY`. See [transport smoke report](../../in-depth%20test/results/2026-10-14-ragflow-mcp-streamable-http-smoke.md).
- 2026-10-14 RAGFlow MCP host-auth follow-up: repeated the actual Streamable HTTP server smoke in `host` (multi-tenant) mode. Missing Authorization received HTTP 401; a bearer-authenticated MCP initialize/list-tools/`ragflow_retrieval` sequence passed, and the fake connector observed the exact bearer key and tenant-bound retrieval limits. Loopback only, fake connector, no live API/data. `tool:Retrieval` stays NOT_RUN and full-agent stays BLOCKED; see [transport smoke report](../../in-depth%20test/results/2026-10-14-ragflow-mcp-streamable-http-smoke.md).
- 2026-10-14 Agent tenant-isolation audit: found retrieval chunks without `dataset_id`/`kb_id` were implicitly attributed to the tenant-bound dataset. Changed the Agent to fail closed on missing/blank dataset identity and added a regression test proving such a chunk cannot be cited or sent back to the model. Existing foreign-dataset rejection remains covered. Graph/MCP/index suites pass 31/31; Ruff, format, compile, and diff checks pass. This hardens the local boundary but does not prove live RAGFlow behavior; matrix remains unchanged. Details are in [Agent MCP tool-loop report](../../in-depth%20test/results/2026-10-14-agent-ragflow-mcp-tool-loop.md).
- 2026-10-14 CI default-suite follow-up 2: reran the repository CI-style Python command on the current worktree: 465 passed, 488 skipped, 20 deselected; extension coverage 63.78% against a 46% floor; exit 0. Skips are database cases without an explicit QA DSN; e2e/ragflow markers are deselected. This does not substitute for isolated-PostgreSQL, live integration, or frozen-candidate acceptance. See [CI default suite follow-up](../../in-depth%20test/results/2026-10-14-ci-default-suite-followup-2.md).
- 2026-10-14 collection count follow-up: `pytest --collect-only -q` collected 972 tests successfully; current default CI-style run deselected 20 `e2e`/`ragflow` tests. This is collection evidence only and does not imply those 20 tests passed. Older 954/19 collection figures are historical snapshots.
- 2026-10-14 isolated PostgreSQL hard-gate follow-up: ran `scripts/ci/run_memory_gates.sh` against a fresh disposable PostgreSQL 16 container (768 MiB/1 CPU, tmpfs, random loopback port), provisioned separate throwaway migration/runtime roles, applied migrations 0001–0008, and passed `extensions/memory` + `extensions/auth` **575/575**. The container was removed. Follow-up `docker ps` confirmed existing platform services and `am-deep-test-postgres` remained present; Supabase was not started or contacted. This is not frozen-candidate or live integration acceptance. See [isolated PostgreSQL hard-gate follow-up](../../in-depth%20test/results/2026-10-14-ci-isolated-memory-hard-gate-followup.md).
- 2026-10-14 static CI gates follow-up: repository-wide Ruff 0.16.9 check passed, then `scripts/security/scan_secrets.py --tracked --fail-on-defaults` exited 0 with no known insecure default sentinels. Scope limitations remain: tracked current files only; no conclusion on historical refs, untracked artifacts, images/packages, or credential rotation. See [static-gate follow-up](../../in-depth%20test/results/2026-10-14-ci-static-gates-followup.md).
- 2026-10-14 full isolated CI suite: on a fresh PostgreSQL 16 disposable container (1 GiB/1 CPU, tmpfs, random loopback port), provisioned throwaway roles, applied migrations 0001–0008, passed memory/auth hard gate 575/575, then passed CI-style default suite **952 passed / 1 skipped / 20 deselected**, coverage **82.02%** versus 46% floor. The one skip was the A2A key guard; excluded cases have `e2e`/`ragflow` markers. The first harness attempt exposed a readiness race during image initialization before pytest ran; after requiring consecutive host DB connections, the complete run passed. The disposable container was removed and existing platform/test Postgres containers were unchanged; Supabase was not started. See [full isolated CI suite report](../../in-depth%20test/results/2026-10-14-ci-isolated-full-suite-followup.md).
- 2026-10-14 RAGFlow marker guard check: `.venv/bin/python -m pytest -q -rs -m ragflow` showed all 13 RAGFlow-marked cases skip at explicit disposable-QA prerequisites (loopback QA DSN/config/API and mutation opt-in); the paid Docmind case has a further paid-call opt-in. None of those variables/API keys were configured, so no RAGFlow test body or live API/database call ran. Pytest additionally reported the module-level A2A key-guard skip and 959 deselected items; no A2A fleet was contacted. This validates gating only; all RAGFlow acceptance rows retain current status. See [RAGFlow test guard report](../../in-depth%20test/results/2026-10-14-ragflow-marked-test-guards.md).
- 2026-10-14 authenticated Agent HTTP/PostgreSQL E2E follow-up: fresh disposable PostgreSQL 16 (1 GiB/1 CPU, tmpfs, random loopback port), migrations 0001–0008, memory/auth gate 575/575, then `tests/test_orchestrator_slice_e2e.py` **7/7 passed**. Initial run found the corpus E2E test still patched the legacy `_reply`, while current code correctly routes tenant corpus requests through `_reply_with_ragflow_tools`; that one case failed with provider-not-configured before persisting. Updated the test double to target the current model/tool-loop seam and to implement/assert tenant dataset resolution. Rerun passed 7/7. HTTP/JWT/real Postgres remain real; model/index are test doubles. Container removed; existing platform and test DB were unchanged; Supabase/A2A not started. Live provider/corpus/answer quality remain untested; `advertised:full-agent` stays BLOCKED. See [Agent slice E2E follow-up](../../in-depth%20test/results/2026-10-14-agent-slice-e2e-followup.md).
- 2026-10-14 Agent E2E tool-loop strengthening: updated the tenant-corpus E2E to execute production `_reply_with_ragflow_tools` rather than replacing that function. A deterministic OpenAI-compatible fake issues a `ragflow_retrieval` tool call; the real loop validates schema/arguments, passes the server-resolved tenant dataset to the retrieval seam, maps `[C2]`, and validates citations; the second real `/agent` request recalls `[M1]` from PostgreSQL and validates `[M1]`/`[C1]`. The test asserts the model-visible schema contains only `question`. Only model HTTP and retrieval adapter are faked; no vendor or RAGFlow API. Fresh isolated DB: hard gate 575/575 and E2E module 7/7 passed; Ruff, format, py_compile, diff check passed. This improves hermetic cross-layer evidence but is not live-provider acceptance. See [E2E follow-up](../../in-depth%20test/results/2026-10-14-agent-slice-e2e-followup.md).
- 2026-10-14 CLI local transport follow-up: added a loopback HTTP integration test that runs production `am login` and `am logout` against a random-port local broker. It verifies login/session exchange, exactly one bearer-authenticated key provision, 0600 credential persistence, bearer-authenticated revoke, and local credential deletion. Full `extensions/memory/test_cli_login.py` passed 14/14. This does not validate real Supabase/orchestrator or remote Mac behavior, so `cli:am login/logout` remain NOT_RUN. See [CLI loopback acceptance subtest](../../in-depth%20test/results/2026-10-14-cli-login-loopback-http.md).
- 2026-10-14 current-tree M1 rerun after CLI test addition: full isolated PostgreSQL hard gate 576/576; marker-filtered CI suite 953 passed / 1 import-time A2A guard skip / 20 deselected, 82.02% coverage; no-DB suite 466 passed / 488 skipped / 20 deselected, 63.78%; collection 973 items. Repository-wide Ruff and tracked secret scan passed in the same current-tree baseline (see [static-gate follow-up](../../in-depth%20test/results/2026-10-14-ci-static-gates-followup.md)). Evidence: [isolated full-suite follow-up 2](../../in-depth%20test/results/2026-10-14-ci-isolated-full-suite-followup-2.md) and [default-suite follow-up 3](../../in-depth%20test/results/2026-10-14-ci-default-suite-followup-3.md).
- 2026-10-14 catalog/static gate follow-up after CLI test: tracked secret scanner still reports no known insecure default sentinels; regenerated full source+CLI+advertised inventory exactly matches all 148 matrix `(id, category)` rows; all 143 evidence references resolve. `test_feature_inventory.py` + `test_strict_live_gate.py` passed 4/4; diff check passed. An initial audit invocation used only `source_inventory()` (111 source-only entries) and therefore failed its intentionally broader matrix comparison; corrected invocation included `cli_inventory()` and `advertised_web_inventory()`, then passed 148/148. No product or matrix status was changed.
- 2026-10-14 GoTrue broker loopback integration: added a test that drives actual FastAPI `/login`, `/refresh`, and `/magic-link` routes through the production GoTrue HTTP helper to a random-port loopback fake service. It verifies grant types, bodies, `/otp` route, anon-key forwarding, and normalized route responses. No Supabase request/email was made. Supabase remains paused; the HTTP rows remain NOT_RUN for live acceptance. See [GoTrue loopback report](../../in-depth%20test/results/2026-10-14-gotrue-loopback-http.md).
- 2026-10-14 final current-tree M1 suite after both loopback tests: Ruff 0.16.9 full check and tracked default-secret scan passed; no-QA suite 467 passed / 488 skipped / 20 deselected, 63.93% coverage; collection 974 (954 selected, 20 excluded); fresh isolated PostgreSQL hard gate 576/576; CI-style DB-enabled suite 954 passed / 1 import-time A2A guard skip / 20 deselected, 82.17% coverage. Disposable DB removed; existing containers and paused services untouched. Latest reports: [no-DB suite](../../in-depth%20test/results/2026-10-14-ci-default-suite-followup-4.md) and [isolated suite](../../in-depth%20test/results/2026-10-14-ci-isolated-full-suite-followup-3.md).
- 2026-10-14 real CLI/API/PostgreSQL auth E2E: added `tests/test_cli_auth_e2e.py`, which runs production `am login` and `am logout` over HTTP against a real local FastAPI/Uvicorn server and fresh PostgreSQL; only GoTrue session/user responses are served by a loopback fake. Verified personal key scope, active DB row, key hash rather than plaintext persistence, logout revocation, and credential cleanup; row is deleted in teardown. Together with `tests/test_orchestrator_slice_e2e.py`, combined E2E passed 8/8; memory/auth gate 576/576. No actual Supabase/hosted service/Mac. CLI login/logout acceptance remains NOT_RUN. See [CLI auth/API/Postgres E2E report](../../in-depth%20test/results/2026-10-14-cli-auth-api-postgres-e2e.md).
- 2026-10-14 current-tree CI rerun after local CLI/API E2E addition: full Ruff 0.16.9, Ruff formatting, Python compile, tracked default-secret scan passed; no-QA suite 467 passed / 488 skipped / 21 deselected (63.93%); full collection 975; fresh isolated-Postgres hard gate 576/576; marker-filtered suite 954 passed / 1 import-time A2A guard skip / 21 deselected (82.17%). See [default-suite follow-up 5](../../in-depth%20test/results/2026-10-14-ci-default-suite-followup-5.md) and [isolated full-suite follow-up 4](../../in-depth%20test/results/2026-10-14-ci-isolated-full-suite-followup-4.md).
- 2026-10-14 documentation accuracy audit: corrected the `/agent` route docstring in `app.py`, which still claimed neither Agent mode performs RAGFlow corpus retrieval. It now distinguishes deterministic memory mode from optional llm-mode tenant-bound, read-only RAGFlow MCP retrieval/citation validation. Full Ruff/format/py_compile checks passed after the correction.
- 2026-10-14 final catalog audit after CLI/API E2E evidence: complete generated source+CLI+advertised inventory matches all 148 matrix IDs/categories, all 148 evidence paths resolve, status counts remain 82 PASS / 15 BLOCKED / 51 NOT_RUN / 0 FAIL locally and 148 NOT_RUN remotely; acceptance remains `NOT_RELEASE_READY`. Ruff, tracked secret scan, targeted CLI/gate tests 18/18, and `git diff --check` passed.
- 2026-10-15 Workbench team-browser follow-up: the expanded real Chromium runner passed W20–W26 against a fresh isolated Compose/PostgreSQL deployment: A created two teams; B accepted one invite and declined another; uninvited C's team list stayed empty; roster, role changes, last-owner 409 guards, member removal, personal/team key mint/list with plaintext excluded, revoke→401, team-key shared recall/personal-scope isolation, removed-member team-key 404 without disclosure, and retention 30-day round trip/zero-day 422/non-owner 404 all passed. The same run passed W01–W14 and W31–W33 with 0 page errors and 0 unexpected console errors (expected 401×2, 404×3, 409×2, 422×1). Production IP rate limit stayed enabled with paced calls and a 61-second window reset between suites. QA resource cleanup was zero; Supabase, RAGFlow, providers, and existing databases were untouched. W27 semantic-index/corpus purge remains open, so the Web aggregate remains NOT_RUN. See [team browser report](../../in-depth%20test/results/2026-10-15-workbench-team-browser.md).

- 2026-10-15 Workbench W30 malicious-text browser follow-up: real Chromium against a fresh isolated Compose/PostgreSQL deployment exercised finding summary/nested detail, ruled-out direction/reason, provenance claim/source title/quote, and memory content/tags. All payloads rendered inertly as text; execution sentinel stayed unset and no `img`/`svg`/`script` DOM nodes appeared. The same run passed W01–W14, W20–W26, W31–W33; page errors and unexpected console errors were zero; isolated cleanup left zero containers/images/networks/volumes. Ruff check/format and py_compile passed. No Supabase, RAGFlow, provider, or existing database was contacted; W09 still reports unavailable index purge. This is scoped evidence and does not close advertised-investigations or release acceptance. See [W30 browser report](../../in-depth%20test/results/2026-10-15-workbench-xss-browser.md).

- 2026-10-15 current-worktree gate recheck: fresh loopback-only PostgreSQL 16/tmpfs (768 MiB/1 CPU) applied migrations 0001–0008 and passed memory/auth hard gate 576/576; the throwaway DB was removed. With DB/provider credentials unset, CI-style default suite passed 467, skipped 488, deselected 21, coverage 63.93%; 975 tests collected. Full Ruff lint and tracked default-secret scan passed. The browser runner Ruff format check passed. A supplementary repo-wide format check identified 107 files requiring formatting (426 already formatted); this is not a CI gate, and no unrelated bulk formatting was applied. Supabase/A2A stayed stopped; no live providers or persistent DB were contacted. Skips/deselections and frozen-candidate/live acceptance remain open. See [current-tree CI follow-up](../../in-depth%20test/results/2026-10-15-ci-current-tree-followup.md).

- 2026-10-15 CI database-backed suite follow-up: a second fresh PostgreSQL 16/tmpfs container applied migrations 0001–0008; memory/auth hard gate passed 576/576 and marker-filtered CI suite passed 954, skipped the single A2A key guard, and deselected 21 `e2e`/`ragflow` tests at 82.17% extension coverage. The 1 GiB/1 CPU disposable container was removed. These deselections remain open and no live Supabase/RAGFlow/provider flows or candidate acceptance are implied. See [current-tree CI follow-up](../../in-depth%20test/results/2026-10-15-ci-current-tree-followup.md).

- 2026-10-15 frontend current-worktree rerun: strict TypeScript and Oxlint passed; Jest passed 77 suites/399 tests in 60.596 seconds; Vite production build passed (14,329 modules, 54.92 seconds). Existing PDF.js eval and large-chunk warnings remain; largest listed AntV chunk is 2,172.82 kB (635.72 kB gzip), so actual route-load performance remains unmeasured. No deployed service changed. This is not complete browser or frozen-candidate acceptance. See [frontend follow-up](../../in-depth%20test/results/2026-10-15-frontend-current-tree-followup.md).

- 2026-10-15 local E2E follow-up: fresh disposable PostgreSQL 16/tmpfs and loopback-only random port ran `test_cli_auth_e2e.py` plus `test_orchestrator_slice_e2e.py`, 8/8 passed; cleanup removed the container. Real CLI HTTP, local FastAPI, PostgreSQL persistence, and deterministic tenant-scoped Agent flows were exercised; GoTrue/model/corpus boundaries were substituted, so live accounts, provider paths, remote transport, and release candidate are not accepted. `test_check_tenant_models.py::test_split_model_name_matches_ragflow` also passed 1/1 as a no-service unit test. See [local E2E report](../../in-depth%20test/results/2026-10-15-local-e2e-followup.md).

- 2026-10-15 service-state correction: host inspection found RAGFlow API/task executor still running as OS user `frankji` (about 1,156,356/1,827,852 KiB RSS; port 9380 bound on 0.0.0.0). SIGTERM from `xiaozhou` was denied and sudo requires an interactive password, so the earlier pause request could not be completed. Nothing was changed; record RAGFlow as running, not paused. Owner/admin action is required for the requested temporary stop. Live positive corpus/index testing remains unrun due to absent approved isolated QA credentials/corpus. See [pause-state recheck](../../in-depth%20test/results/2026-10-15-ragflow-pause-recheck.md).

- 2026-10-15 marked test selection: fresh isolated PostgreSQL 16 ran `pytest -m 'e2e or ragflow'`: 8 passed, 14 skipped, 954 deselected. Of 21 marker-selected test items, 8 local CLI/API E2Es passed and 13 RAGFlow-dependent items skipped for absent explicit isolated QA target/credentials or paid Docmind opt-in; one extra import-time A2A key guard skip is outside pytest's 975 collected item count. No RAGFlow/Supabase/provider or persistent database was accessed; skipped tests stay unaccepted. See [marked test follow-up](../../in-depth%20test/results/2026-10-15-marked-tests-followup.md).

- 2026-10-15 RAGFlow Agent/Canvas unit rerun: current vendored Python 3.13 environment collected and passed all 385 tests under `ragflow/test/unit_test/agent` in 18.72 seconds. This is unit/contract evidence only; no live model/tool/parser/sandbox/RAGFlow DB or authenticated Canvas UI behavior was exercised. Canvas/full-agent advertised aggregates stay NOT_RUN. See [RAGFlow Agent unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-agent-unit-followup.md).

- 2026-10-15 WenCai Go replay environment: host Go toolchain missing. A 2 GiB one-shot Go 1.26.4 container OOM-killed concurrent dependency compilation; a 3 GiB serialized retry compiled source but failed at link because generated `internal/binding/cpp/cmake-build-release/librag_tokenizer_c_api.a` was absent. Disposable containers, cache volumes and pulled image were removed. No test pass or product assertion failure is claimed; previous Go result remains historical. Replay requires building the C++ tokenizer or using a supported CGO-disabled path. Live WenCai remains blocked on owner-supplied cookie. See [Go replay environment note](../../in-depth%20test/results/2026-10-15-wencai-go-replay-environment.md).

- 2026-10-15 secret worktree recheck: canonical tracked-file gate passed; 549 current nonignored untracked text files scanned with the canonical sentinel/suppression rules and zero findings. A historical audit note had repeated a test-key shape that triggered a scanner false positive; it now names only the redacted category. No credential was read, printed, rotated, or sent. Prior 145 all-ref historical findings and frozen package/image/history checks remain open. See [secret worktree recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 parser-template chunk smoke: current locked Python 3.13 environment reran 11 production parser functions (Naive, Book, Laws, Manual DOCX, One, Paper text-PDF, Presentation PPTX, QA, Table XLSX, Email MIME, Tag); fixture assertions passed with `provider_calls=0`/`persistence=none`. Ruff check/format and py_compile passed. Resume/Picture/Audio/Knowledge Graph, authenticated upload/task persistence, source location, retrieval, deletion, and remote behavior remain untested; parser matrix rows stay NOT_RUN. See [parser smoke recheck](../../in-depth%20test/results/2026-10-15-parser-template-chunk-smoke-recheck.md).
- 2026-10-15 plan summary consistency audit: replaced the stale section-10 145-row/573-test snapshot with the current 148-row matrix and 576/576 + 954-pass database-backed CI evidence. Validated local Markdown links and heading anchors across plan, web cases, README coverage map, and execution log: 0 broken references. No test status or release decision changed.

- 2026-10-15 root Python package install smoke: PEP 517 isolated build produced wheel and sdist; installed wheel to a fresh temporary target from outside the repository with `uv`, verified distribution version 0.1.0 and that `extensions.memory.cli` resolved from that target, then ran installed `am --help` successfully. Temporary artifacts were automatically removed. This does not accept API/MCP/live-service behavior or frozen-candidate status. See [root package wheel/install report](../../in-depth%20test/results/2026-10-15-root-package-wheel-install.md).
- 2026-10-15 clean-environment package/MCP follow-up: rebuilt the root wheel, created a fresh temporary CPython 3.13 virtualenv, installed the wheel with all declared runtime dependencies, ran `python -m extensions.memory.cli --help`, and built FastMCP with an inert injected repository; tool discovery returned 21 unique tools in canonical order. No API tool call, database, RAGFlow, Supabase, external provider, or MCP client transport was used. No feature row was promoted on this package-only evidence. See [root package wheel/install report](../../in-depth%20test/results/2026-10-15-root-package-wheel-install.md).

- 2026-10-15 MCP stdio isolated-database smoke: official MCP SDK `stdio_client`/`ClientSession` launched the production module in separate processes; exact 21-tool discovery, persisted investigation/finding/ruled-out/provenance reads in a second process, and four honest degraded corpus responses passed. Used an ephemeral database plus unique migration/runtime roles and a normally minted key on the isolated deep-test Postgres host; RAGFlow was made unreachable at a closed loopback port with no API key, so no host RAGFlow/Supabase/provider was contacted. All temporary database data and roles were removed. C01/C02 and full-agent remain incomplete because conversational clients, remote transport, and live corpus/team behavior were not covered. See [MCP stdio report](../../in-depth%20test/results/2026-10-15-mcp-stdio-isolated-db.md).

- 2026-10-15 RAGFlow parser regression batch: nine parser/chunk unit-test files passed together in one Python 3.13 pytest process (170/170). This exposed and fixed three test harness defects: a PDF unit test leaked a MagicMock package tree into `sys.modules`; the shared lightweight PdfParser stub did not mirror production `remove_tag`; and the table-role test used MagicMock module stubs that fail importlib `__spec__` inspection. Ruff check passed for the changed conftest and PDF test; the vendored table test file has pre-existing lint/format findings outside the tested change. Live parser acceptance rows remain NOT_RUN. See [parser unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-parser-unit-followup.md).

- 2026-10-15 root sdist clean-install: built the source distribution with isolated PEP 517 dependencies, installed it and all declared runtime dependencies in a fresh temporary Python 3.13 virtualenv, and verified `am --help`, installed version 0.1.0, eight packaged SQL migrations, and 21 unique FastMCP tools. Temporary artifacts removed; no live service/database/provider calls. No matrix row promoted. See [sdist report](../../in-depth%20test/results/2026-10-15-root-sdist-clean-install.md).
- 2026-10-15 remote reachability retry: Tailnet status showed the Mac peer online and ping returned in 157 ms, but one-time authorized SSH to TCP/22 again timed out. No remote command or product HTTP request ran; no Mac state changed. Remote client rows remain NOT_RUN. See [Tailnet SSH retry](../../in-depth%20test/results/2026-10-15-tailnet-mac-ssh-retry.md).

- 2026-10-15 expanded RAGFlow parser-unit batch: after making temporary parser stubs process-local, 14 parser/chunk files passed together in one Python 3.13 pytest process (227/227). This includes EPUB, PPTX, figure and SoMark unit contracts in addition to text/markup/spreadsheet/PDF/table/paper tests. The EPUB test had also leaked an `infinity` MagicMock that broke subsequent PPT parser imports; its loader now restores touched `sys.modules` entries. No remote parser/model/provider was contacted. README parser feature rows remain NOT_RUN pending upload/parse/index/retrieval flows. See [parser unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-parser-unit-followup.md).

- 2026-10-15 Docmind offline parser-contract subset joined the parser batch: the 15-file Python 3.13 run completed 239 passed / 2 deselected. The deselected cases require real Docmind credentials/network and were not attempted; one other local retry test used only loopback port 9 to verify bounded retry behavior. No external OCR/model service was contacted. Parser feature rows remain NOT_RUN. Updated [parser unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-parser-unit-followup.md).

- 2026-10-15 parser configuration additions: added the Mistral OCR model-name normalization tests and API parser delimiter-default tests to the isolated parser batch. The combined 17-file pytest run passed 245 tests with the same two real Docmind credential/network cases deselected. This verifies local configuration contracts only; end-to-end parser acceptance remains open. See [parser unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-parser-unit-followup.md).

- 2026-10-15 expanded parser/provider-contract unit batch: the combined 23-file Python 3.13 run passed 378 tests with only two real Docmind credential/network scenarios deselected. Docling, Mistral, MonkeyOCRv2, OpenDataLoader and PaddleOCR request behaviors were mocked; no live OCR/model/API/provider endpoint was called. The earlier parser fixture fixes were exercised in the same run. Parser advertised rows remain NOT_RUN because document upload/parse/index/retrieval acceptance is still required. See [parser unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-parser-unit-followup.md).
- 2026-10-15 secret worktree follow-up after parser additions: canonical tracked scan passed again; 554 current nonignored untracked text files scanned using scanner `SENTINELS`, `_should_skip`, and `scan_text`, zero findings. History refs, candidate artifacts/images and frozen release outputs remain open. See [secret worktree recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 installed-sdist migration + MCP E2E: built and installed the sdist with declared dependencies in a clean temporary Python 3.13 virtualenv; ran the installed migration module from outside the repo against a disposable DB as a unique migration role and verified 8/8 migration records; minted a throwaway test key via the installed package under a separate runtime role; installed `am --help` passed; real MCP SDK stdio subprocess smoke found 21 tools and verified a nonempty investigation recall in a second installed-package server process. RAGFlow key was absent and its base URL pointed at a closed loopback port; corpus tools correctly degraded and two-key scenario skipped. No Supabase/provider/host RAGFlow requests. Disposable DB and roles were removed. No matrix aggregate promoted. See [installed sdist migration/MCP E2E report](../../in-depth%20test/results/2026-10-15-installed-sdist-migration-mcp-e2e.md).

- 2026-10-15 installed-wheel migration + MCP E2E: the root wheel was built and installed with declared dependencies in a fresh temporary Python 3.13 virtualenv; from outside the repo, the installed migration runner applied and verified all 8/8 SQL migrations under a unique migration role. The installed runtime role then minted a throwaway key; installed `am --help` passed; official MCP SDK stdio subprocess smoke discovered 21 tools and verified cross-process persisted recall. RAGFlow key absent/closed loopback base; corpus degraded contract passed and live two-key scenario skipped. No Supabase or provider requests; temporary DB, roles and artifacts removed. See [installed wheel migration/MCP E2E](../../in-depth%20test/results/2026-10-15-installed-wheel-migration-mcp-e2e.md).
- 2026-10-15 secret scan follow-up after installed wheel/sdist E2E reports: canonical tracked gate passed again; 556 current nonignored untracked text files scanned with canonical sentinel, skip, and scan_text rules, zero findings. Historical refs and frozen package/image scan remain open. See [secret recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 secret scan and matrix-gate follow-up after plan/report updates: canonical tracked-file gate passed; 646 current nonignored untracked text files scanned with zero findings; `git diff --check` passed for the updated plan/reports/log; feature-inventory and strict-live-gate tests passed 4/4. Historical refs and frozen candidate/package/image scans remain open. No feature status changed. See [secret recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 parser audio/picture contract follow-up: added a positive WAV test using a fake ASR bundle; verified fixture bytes reach transcription, transcript tokenization, and temporary-file cleanup. The two unsupported-audio tests and five existing picture/video tests passed, 8/8 total. Ruff check/format and diff check passed. No provider calls; parser acceptance rows remain NOT_RUN pending authenticated upload/task/index/retrieval flows. See [parser unit follow-up](../../in-depth%20test/results/2026-10-15-ragflow-parser-unit-followup.md).

- 2026-10-15 knowledge-graph service unit follow-up: production structure-graph and dataset-navigation suites passed 46/46 in the locked Python 3.13.15 runtime. This is fixture-backed service-layer evidence only; the graph UI, real extraction/index persistence, authenticated endpoint lifecycle, and deletion remain unverified. A separate SDK route unit file was blocked at collection because shared testcases conftest requires `ZHIPU_AI_API_KEY`; no placeholder key or live service was used. `advertised:knowledge-graph` remains NOT_RUN. See [knowledge graph unit report](../../in-depth%20test/results/2026-10-15-knowledge-graph-unit-followup.md).

- 2026-10-15 WenCai Go current-tree replay: one initial selector with `-run WenCai` compiled but matched no tests due case mismatch and is not claimed as PASS. Correct `-run Wencai -count=1 -v` then ran all selected `TestWencai_*` tests successfully under Go 1.26.4, `CGO_ENABLED=0`, serialized build, and 3 GiB disposable container; the pure-Go extractor package tests also passed. Fake Python/provider boundaries only; no live cookie/request. Container was auto-removed; temporary caches cleared. This closes a local pure-Go test gap, while native CGO build and live WenCai remain open; matrix row stays BLOCKED. See [Go replay environment report](../../in-depth%20test/results/2026-10-15-wencai-go-replay-environment.md).

- 2026-10-15 full Go tool-package current-tree replay: the complete `CGO_ENABLED=0 go test -p=1 ./internal/agent/tool -count=1` suite passed under Go 1.26.4 in a 3 GiB/2 CPU disposable container with read-only sources. No live provider or native tokenizer calls; this adds pure-Go regression evidence only and changes no feature status. See [Go replay report](../../in-depth%20test/results/2026-10-15-wencai-go-replay-environment.md).

- 2026-10-15 GoTrue app/lib current-tree replay: 37 passed / 7 skipped; every skip requires an explicit disposable QA Postgres DSN. Production `/login`, `/refresh`, and `/magic-link` routes completed the real loopback HTTP fixture flow; Supabase and email were not contacted. Live account/session/DB/RLS acceptance remains open and no matrix status changed. See [GoTrue loopback report](../../in-depth%20test/results/2026-10-14-gotrue-loopback-http.md).

- 2026-10-15 GoTrue auth QA database follow-up: created a fresh PostgreSQL 16 tmpfs container on a random loopback port; applied CI role/schema provisioning and migrations; `tests/test_auth_app.py` passed 25/25 with zero skips, including the former 7 DB-backed cases, and `tests/test_auth_lib.py` passed 19/19. Container was removed in `finally`. No Supabase/email/provider calls; auth acceptance remains open for live account/session/RLS. See [GoTrue loopback report](../../in-depth%20test/results/2026-10-14-gotrue-loopback-http.md).

- 2026-10-15 team API current-tree Postgres replay: full `test_teams_api.py` passed 13/13 on fresh PostgreSQL 16 tmpfs/loopback with CI role/schema provisioning and all eight migrations; container removed. Production FastAPI routes and DB tested for team lifecycle, invitations, audit attribution, closed 404, owner/member boundaries and invite grant backstop. JWT identities were fixture-patched; no Supabase call. Matrix evidence added to team rows and `advertised:teams`; no status promotion. Full corpus/remote/candidate scope remains open. See [team API report](../../in-depth%20test/results/2026-10-15-team-api-postgres-replay.md).

- 2026-10-15 API-key provisioning current-tree replay: complete `test_provision_key.py` passed 25/25 on a fresh PostgreSQL 16 tmpfs/loopback DB after CI role/schema provisioning and eight migrations. Provision/list/revoke, plaintext secrecy, team scope, limits, membership/invite and DB verification paths exercised; fixture identities only, no Supabase/email/provider calls. Container removed. Added supporting evidence to endpoint/team matrix rows without promoting statuses. See [provisioning report](../../in-depth%20test/results/2026-10-15-key-provisioning-postgres-replay.md).

- 2026-10-15 team retention current-tree Postgres/CLI replay: retention-focused run passed 41, deselected 80 unrelated CLI tests; full memory retention and corpus-retention modules were exercised on fresh PostgreSQL 16 tmpfs/loopback after CI role/schema setup and eight migrations. DB/CLI policy, deletion, audit/idempotency, orphan cleanup, retry, scope and reporting contracts passed; RAGFlow index/corpus seam was stubbed. Container removed. Live corpus REST and authenticated remote CLI remain unverified; `cli:am teams retention enforce` stays BLOCKED. See [retention report](../../in-depth%20test/results/2026-10-15-retention-postgres-replay.md).

- 2026-10-15 full root Python suite with disposable PostgreSQL: fresh PostgreSQL 16 tmpfs/loopback (1 GiB/2 CPU), CI roles/schema and eight migrations; complete `pytest -q -ra` passed **962**, skipped **14**, failed **0**, deselected **0**. Remaining skips: 9 RAGFlow opt-in, 4 RAGFlow QA DSN+opt-in, and one A2A fleet key guard. Every database-DSN test ran. Container removed; no Supabase, host RAGFlow, external provider, or shared DB calls. Matrix/release state unchanged. See [full Python + PostgreSQL report](../../in-depth%20test/results/2026-10-15-full-python-suite-postgres.md).

- 2026-10-15 RAGFlow vendored full unit replay: after adding explicit disposable loopback DB protection to the Docmind mutation test, fixing naive dispatch import stubs, and aligning GaussDB config expectations with default env interpolation, `test/unit_test` passed 4,577 with 28 skips and 0 failures. Excluded credential-gated `testcases` plus its four config tests because importing their shared conftest aborts collection without a real Zhipu key; no placeholder key used. Targeted repair tests passed 34/34 with the DB mutation test safely skipped; Compose config parse passed. No live service/provider/shared DB touched, and no feature status promoted. See [RAGFlow full unit report](../../in-depth%20test/results/2026-10-15-ragflow-full-unit-suite.md).

- 2026-10-15 post-RAGFlow-suite quality gates: repository Ruff, canonical tracked default-secret scan, matrix inventory comparison (148/148 IDs/categories), evidence path audit (190/190), strict-live-gate/inventory tests (4/4), and scoped `git diff --check` passed. Canonical untracked text scan covered 562 files with no findings. Historical refs and frozen package/image scans remain open; matrix remains 82 PASS / 15 BLOCKED / 51 NOT_RUN locally and 148 NOT_RUN remotely. See [secret and matrix recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 frontend current-worktree replay 2: `npm run type-check`, `npm run lint`, `npm test -- --runInBand` (77 suites/399 tests) and `npm run build` all passed on the current tree. Vite transformed 14,329 modules and completed in 54.76s. Existing PDF.js `eval` and >1 MB chunk warnings remain; browser acceptance/performance and final human review are not implied. No matrix status promoted. See [frontend replay 2](../../in-depth%20test/results/2026-10-15-frontend-current-tree-replay-2.md).

- 2026-10-15 current-tree clean platform deployment replay 3: copied the current worktree to a temporary source directory with existing secrets, dependency caches and generated outputs excluded; fresh `npm ci`, production UI build, deploy `init/check/up/status` passed under unique Compose project `am-deploy3-qa`, ports 18482/18483, and fresh Postgres volume. Platform health/ready, gateway ready, `/`, `/login`, `/workbench` returned HTTP 200. Scoped down removed the temporary volume/images; follow-up verified no project containers/volumes/networks/images/listeners or temp copy remained. Existing platform and paused services untouched. This is platform foundation repeatability only; no matrix promotion. See [current-tree clean deployment replay 3](../../in-depth%20test/results/2026-10-15-clean-deployment-current-tree-replay-3.md).

- 2026-10-15 Workbench browser current-tree replay: production Chromium runner passed its scoped W01-W05/W09-W14/W20-W26/W30-W33 checks against fresh isolated Postgres and gateway; 0 page errors, 0 unexpected console errors, and project cleanup counts all zero. Explicitly no RAGFlow key/index: W09 primary-store quote removal passed but semantic-index purge was false with the expected not-configured warning. No Supabase/provider/remote checks. Added scoped evidence to investigation/team aggregates but left both NOT_RUN pending corpus/index and remaining README acceptance. See [Workbench current-tree browser report](../../in-depth%20test/results/2026-10-15-workbench-browser-current-tree-replay.md).

- 2026-10-15 post-deployment/browser integrity follow-up: tracked default-secret scan passed; canonical untracked scan covered 565 text files with zero findings; inventory exactness 148/148 and evidence paths 192/192; targeted matrix/gate tests 4/4. Browser-runner cleanup reported zero isolated project containers/images/networks/volumes. Historical refs/frozen release artifacts remain open. See [secret worktree recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 paused-service status recheck: read-only Docker inspection found all 11 Supabase containers stopped and no A2A fleet containers running; relevant loopback ports 54321/54322/8000 and 8010–8012 were closed. No services/data changed. Positive Supabase account/RLS/Storage/Realtime/Functions and authenticated A2A fleet tests remain NOT_RUN pending owner direction to resume services. See [paused services current-state report](../../in-depth%20test/results/2026-10-15-paused-services-current-state.md).

- 2026-10-15 live-test prerequisite recheck: checked only variable names and nonempty flags. Ignored root `secrets.env` has no RAGFlow API key or URL override; running platform has its default nonempty RAGFlow URL but no RAGFlow key; Supabase anon key is absent. No secret values printed and no requests sent. Authenticated RAGFlow and Supabase positive flows remain blocked. See [live-test prerequisite report](../../in-depth%20test/results/2026-10-15-live-test-prerequisite-recheck.md).

- 2026-10-15 after paused-service/prerequisite reports: tracked default-secret scan passed; 567 nonignored untracked text files scanned with zero findings; feature-inventory and strict-live-gate tests passed 4/4; `git diff --check` passed. No credentials were printed or tested. See [secret worktree recheck](../../in-depth%20test/results/2026-10-15-secret-worktree-recheck.md).

- 2026-10-15 owner-approved temporary service resume: Supabase `verify_supabase.sh` passed 10/10 (live GoTrue negative and disposable signup/login/verify/tenant/delete, 37 auth tests, Ruff); GoTrue health, PostgREST OpenAPI, and Storage bucket listing returned 200. A2A `tests/test_real_a2a.py` passed 7/7 and the live fleet script passed 30/30 assertions without model calls. The Supabase and A2A projects were stopped afterward; all containers and data volumes were retained. RLS, Storage mutation/policy, Realtime, Edge Functions, authenticated app browser flow, A2A product integrations, and remote behavior remain open. See [current-tree Supabase/A2A report](../../in-depth%20test/results/2026-10-15-resumed-supabase-a2a-live-check.md).

- 2026-10-15 remote browser entry recheck: the existing platform deployment was created on 2026-10-13, binds gateway only to `127.0.0.1:18080`, and has no Tailscale Serve/Funnel config. Loopback `/workbench`, `/health`, `/ready` return 200; `/` returns 404 and `/login` 405. This is an old non-candidate deployment, so no URL was delivered. Owner will use a Mac browser for final review; SSH is not required. Candidate deploy and private tailnet browser ingress remain future release gates. See [remote entry report](../../in-depth%20test/results/2026-10-15-remote-browser-entry-recheck.md).

- 2026-10-15 RAGFlow key and MiniMax readiness: the newly filled `RAGFLOW_API_KEY` is nonempty, expected format/length, and has no whitespace, but live read-only dataset listing against the local RAGFlow API returns 401 while health returns 200. No data mutation occurred. MiniMax is supported by the vendored RAGFlow chat provider; no MiniMax key is configured, and MiniMax is not in the listed embedding models. User should reissue the RAGFlow key from the same server RAGFlow instance and configure a separate MiniMax standard API key in RAGFlow Model providers. No model request/cost incurred. See [key auth and MiniMax compatibility report](../../in-depth%20test/results/2026-10-15-ragflow-key-auth-recheck.md).
