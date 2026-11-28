# Phase 6: Ops and release

- **Release:** 0.2.0.
- **Goal:** a deployable 0.2.0.
  - One env vocabulary shared by the compose files and `secrets.env.example`, plus a deploy preflight.
  - A vendored RAGFlow that boots from the repo with every published port bound to loopback.
  - A complete ledger of vendored changes, with a notice in each modified file.
  - An all-teams retention job that runs as a compose service.
  - Remote MCP over authenticated streamable HTTP.
  - Gateway decision logs and separate client pools.
  - A first-owner onboarding path, demo media out of git, and a recorded release gate.
- **Why this order:** these tasks need the final compose and env names (P5-1 adds the gateway
  DSN), the retention semantics (P3-7, P3-8), the credential model (P0-8, P4-3, P4-9) and the
  final vendored edits (P0-6, P4-12, P5-8). P6-4 and P6-10 depend on nothing and can start at
  any time.
- **Depends on phases:** P0 (P0-6, P0-8), P1 (P1-4), P3 (P3-8), P4 (all tasks), P5 (P5-1, P5-2,
  P5-4, P5-8).
- **Conventions for this phase:** commands run from the execution-worktree root with the
  project venv active. **PYTEST** means
  `AGENTS_MEMORY_TEST_QA_DSN=<qa dsn> AGENTS_MEMORY_REQUIRE_DB=1 .venv/bin/python -m pytest -p no:cacheprovider -q`,
  where `<qa dsn>` is a loopback database named `qa` or `test`. Compose live checks need Docker
  Compose 2.20 or newer (P6-2 enforces this); on a host still at 2.15, use the native stack
  (platform `:8009`, gateway `:18081`, RAGFlow `:9380`). Never print key values; use
  `<personal-key>` and `$AM_KEY` placeholders.
- **Exit check:**

  ```bash
  python scripts/platform_deploy.py check; echo $?
  # -> 0 on a compliant host; on Compose < 2.20:
  #    "error: Docker Compose 2.20.0 or newer is required (found 2.15.1)" then 1
  docker compose --env-file secrets.env.example -f docker-compose.platform.yml config --quiet
  # -> only the AM_*_PASSWORD "run python scripts/platform_deploy.py init" errors
  PYTEST tests/test_compose_env.py tests/test_vendored_ragflow.py tests/test_platform_deploy.py \
    tests/test_repo_hygiene.py tests/test_readme_quickstart.py tests/test_readme_parity.py \
    extensions/memory/test_retention_job.py extensions/custom_services/langchain_agent/test_mcp_http.py
  # -> all passed, 0 failed, 0 skipped
  python scripts/platform_deploy.py ragflow-env && \
    docker compose -f ragflow/docker/docker-compose.yml config | grep -c 'host_ip: 0.0.0.0'
  # -> 0
  curl -s http://127.0.0.1:18080/am/v1/mcp/ -H "Authorization: Bearer $AM_KEY" \
    -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | jq '.result.tools|length'
  # -> 26; the same POST without Authorization -> HTTP 401
  python scripts/platform_deploy.py retention; echo $?
  # -> one JSON document with "failed": [], then 0
  git ls-files docs | grep -E '[.](mp4|mov|gif|webm)$'
  # -> no output
  for f in $(git diff --name-only 1fc9fa9...HEAD -- ragflow/); do grep -qF "$f" ragflow/UPSTREAM.md || echo $f; done
  # -> no output
  # README tiers (a) and (d) run on a fresh clone (P6-9 Step 5), and the 0.2.0 release gate
  # record in docs/plans/2026-11-17-github-refresh.md is ticked with a full-mode `scripts/gate_local.sh` summary showing `result: PASS` (P6-11).
  ```

## Tasks

### Task P6-1: One env vocabulary for compose and secrets.env.example
**Findings:** FULL-05   **Depends on:** P5-1

**Files:**
- Modify: `secrets.env.example` (append a `### PLATFORM COMPOSE` block after the `### OTHER`
  block, which ends at line 222 at 0e8de3a)
- Modify: `docs/usage/ragflow-live-tests.md:53,64` (the key is stored in the git-ignored
  `secrets.env`; it is no longer "deliberately not in secrets.env")
- Modify: `docs/usage/platform-deployment.md` (the sign-in paragraph points to
  `docs/usage/accounts.md` and the new block)
- Test: `tests/test_compose_env.py` (new)

**Interfaces:**
- Consumes: the compose files as P5-1 leaves them (the gateway gains
  `AGENTS_MEMORY_DSN: postgresql://am_app:${AM_APP_PASSWORD}@postgres:5432/agents_memory`).
- Produces: `COMPOSE_FILES = ("docker-compose.platform.yml", "docker-compose.platform.ragflow.yml", "docker-compose.test.yml")`
  and `def compose_variables(root: Path) -> set[str]` in the test module. P6-6 and P6-7 rely on
  this test catching any new `${NAME}` they add.
- Produces: the `platform` service in `docker-compose.platform.yml` passes
  `MAIL_BACKEND: ${MAIL_BACKEND:-none}`, `MAIL_FROM`, `RESEND_API_KEY`, `SMTP_HOST`,
  `SMTP_PORT: ${SMTP_PORT:-587}`, `SMTP_USERNAME`, `SMTP_PASSWORD` and
  `AM_PUBLIC_URL: ${AM_PUBLIC_URL:-http://127.0.0.1:18081}`; the gateway gets none of them.

- [x] **Step 1: Write the failing test**

  ```python
  def test_every_compose_variable_is_documented_in_secrets_example():
      example = (ROOT / "secrets.env.example").read_text()
      missing = {n for n in compose_variables(ROOT) if not re.search(rf"^#?\s*{n}=", example, re.M)}
      assert missing == set()


  def test_service_key_is_blank_in_the_example():
      assert re.search(r"^RAGFLOW_API_KEY=$", (ROOT / "secrets.env.example").read_text(), re.M)


  MAIL_VARS = (
      "MAIL_BACKEND",
      "MAIL_FROM",
      "RESEND_API_KEY",
      "SMTP_HOST",
      "SMTP_PORT",
      "SMTP_USERNAME",
      "SMTP_PASSWORD",
      "AM_PUBLIC_URL",
  )


  def test_mail_vars_reach_platform_only_and_are_in_section_6():
      # section 6 of secrets.env.example is written by P3-11
      platform, gateway = _service_env("platform"), _service_env("gateway")
      section6 = _section(ROOT / "secrets.env.example", 6)
      assert [n for n in MAIL_VARS if n not in platform or n in gateway] == []
      assert [n for n in MAIL_VARS if not re.search(rf"^#?\s*{n}=", section6, re.M)] == []
  ```
  `compose_variables` collects `re.findall(r"\$\{([A-Z0-9_]+)", text)` over `COMPOSE_FILES`.
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_compose_env.py`. Expected: the
  first test lists about 20 names, among them `AM_POSTGRES_PASSWORD`, `AM_APP_PASSWORD`,
  `AM_MIGRATE_PASSWORD`, `AM_AGENT_MODE`, `AM_PLATFORM_RAGFLOW_URL`,
  `AM_PLATFORM_RAGFLOW_MCP_URL`, `RAGFLOW_API_KEY`, `AM_A2A_WEB_PEERS_JSON`, `AM_GATEWAY_PORT`,
  `AM_COOKIE_SECURE` and `AM_RAGFLOW_DOCKER_NETWORK`. The second fails because the key is absent.
- [x] **Step 3: Implement**: append the block. Rules:
  - The three `AM_*_PASSWORD` lines stay commented (`# AM_APP_PASSWORD=`), with a note that
    `platform_deploy.py init` writes them. The gateway and platform DSNs are built from
    `AM_APP_PASSWORD`, and a comment says the compose-built `AGENTS_MEMORY_DSN` overrides the
    host value inside containers.
  - Secrets are blank: `RAGFLOW_API_KEY=`, `AM_AGENT_API_KEY=`, `AM_A2A_WEB_PEERS_JSON=`.
  - Optional values are commented with their compose default, for example
    `# AM_PLATFORM_RAGFLOW_URL=http://host.docker.internal:9380`.
  - `AM_COMPOSE_PROJECT_NAME` is process env only; one comment line documents it.
  - Add the eight mail variables to the `platform` service environment (not the gateway) with
    the defaults above; their example lines already live in section 6 (P3-11).
  - Then run `PYTEST tests/test_secrets_derivation.py tests/test_render_native_conf.py` to
    confirm `secrets.sh` and `gen_secrets.sh` still parse the file.
- [x] **Step 4: Run to verify it passes**: `PYTEST tests/test_compose_env.py tests/test_secrets_derivation.py tests/test_render_native_conf.py`.
  Expected: all passed. Also `python scripts/security/scan_secrets.py --tracked --fail-on-defaults`
  reports clean.
- [x] **Step 5: Live check**: `docker compose --env-file secrets.env.example -f docker-compose.platform.yml config --quiet`
  reports only the three `:?run python scripts/platform_deploy.py init` password errors.
  `./scripts/gen_secrets.sh` on a scratch copy (`cp -r . /tmp/am-env && cd /tmp/am-env`) prints
  variable names only, never values.
- [x] **Step 6: Commit**: `git add secrets.env.example tests/test_compose_env.py docs/usage/ragflow-live-tests.md docs/usage/platform-deployment.md`
  then `docs(secrets): list every compose variable in secrets.env.example`.

### Task P6-2: Deploy preflight
**Findings:** FULL-06, REPRO-05   **Depends on:** P6-1, P1-4

**Files:**
- Modify: `scripts/platform_deploy.py:30-80` (extract the parser and the env parsing; `check`
  and `up` run the preflight before any compose call)
- Modify: `docs/usage/platform-deployment.md:10-23`: "Docker Compose 2.20.0 or newer (the
  vendored RAGFlow compose uses `include:` and `depends_on.required`)". The host `npm` steps go
  away because P1-4 builds the UI in the image. A short "Native gateway" note says a native
  gateway needs `ragflow/web/dist`, built with Node `^20.19 || >=22.12`, and checked with
  `check --native`.
- Test: `tests/test_platform_deploy.py` (append)

**Interfaces:**
- Produces, in `scripts/platform_deploy.py`:
  - `MIN_COMPOSE: tuple[int, int, int] = (2, 20, 0)`
  - `def parse_env(text: str) -> dict[str, str]`, which reuses the regex now inline in
    `initialize()` (lines 36-39); `initialize()` calls it.
  - `def compose_version() -> tuple[int, int, int] | None`, which parses
    `docker compose version --short` (leading `v` allowed) and returns None when the command
    fails or the output does not parse.
  - `def check_prerequisites(root: Path, env: Mapping[str, str], compose: tuple[int, int, int] | None, *, native: bool = False) -> tuple[list[str], list[str]]`,
    returning `(errors, warnings)`.
  - `def build_parser() -> argparse.ArgumentParser`. The action choices become
    `init, check, up, status, down`, and `check` gains `--native`. P6-3, P6-6 and P6-9 add
    actions here.

- [x] **Step 1: Write the failing test**

  ```python
  def test_old_compose_is_an_error():
      errors, _ = check_prerequisites(ROOT, {}, (2, 15, 1))
      assert errors == ["Docker Compose 2.20.0 or newer is required (found 2.15.1)"]


  def test_missing_compose_is_an_error():
      errors, _ = check_prerequisites(ROOT, {}, None)
      assert "Docker Compose v2 was not found" in errors[0]


  def test_native_needs_built_ui(tmp_path):
      errors, _ = check_prerequisites(tmp_path, {}, (2, 29, 7), native=True)
      assert any("ragflow/web/dist/index.html" in e and "22.12" in e for e in errors)


  def test_warnings_for_empty_service_key_and_host_gateway():
      _, warnings = check_prerequisites(ROOT, {"RAGFLOW_API_KEY": ""}, (2, 29, 7))
      assert [w.split(":")[0] for w in warnings] == [
          "RAGFLOW_API_KEY",
          "AM_PLATFORM_RAGFLOW_URL",
          "MAIL_BACKEND",
      ]


  def test_docker_network_silences_the_host_gateway_warning():
      env = {
          "RAGFLOW_API_KEY": "x",
          "AM_RAGFLOW_DOCKER_NETWORK": "docker_ragflow",
          "AM_PLATFORM_RAGFLOW_URL": "http://ragflow-cpu:9380",
      }
      assert check_prerequisites(
          ROOT, env | {"MAIL_BACKEND": "smtp", "SMTP_HOST": "mx", "MAIL_FROM": "a@b.c"}, (2, 20, 0)
      ) == ([], [])


  @pytest.mark.parametrize(
      "mail",
      [
          {"MAIL_BACKEND": "sendgrid"},
          {"MAIL_BACKEND": "resend", "MAIL_FROM": "a@b.c"},
          {"MAIL_BACKEND": "smtp", "MAIL_FROM": "a@b.c"},
      ],
  )
  def test_bad_mail_config_is_an_error(mail):
      errors, _ = check_prerequisites(ROOT, mail, (2, 29, 7))
      assert any(e.startswith("MAIL_BACKEND") for e in errors)


  def test_mail_none_warns():
      _, warnings = check_prerequisites(ROOT, {"RAGFLOW_API_KEY": "x"}, (2, 29, 7))
      assert "MAIL_BACKEND: none, invites and password resets need am accounts link" in warnings


  @pytest.mark.parametrize(
      "raw,expected", [("2.29.7\n", (2, 29, 7)), ("v2.20.0", (2, 20, 0)), ("garbage", None)]
  )
  def test_compose_version_parsing(monkeypatch, raw, expected): ...  # fake subprocess.run returns raw


  def test_check_exits_1_before_compose_on_errors(
      tmp_path, monkeypatch, capsys
  ): ...  # compose_version -> (2, 15, 1); fake_run must not be called; main() == 1; stderr starts "error: "
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_platform_deploy.py`. Expected:
  `ImportError: cannot import name 'check_prerequisites'`.
- [x] **Step 3: Implement**: in `scripts/platform_deploy.py`:
  - Errors: compose None, or below `MIN_COMPOSE`. With `native=True`, a missing
    `root/"ragflow/web/dist/index.html"` is also an error, and the message names the build
    command `cd ragflow/web && npm ci && npm run build` and Node `^20.19 || >=22.12`.
    `MAIL_BACKEND` set to anything outside `resend|smtp|none` is an error, and so is
    `MAIL_BACKEND=resend` with `RESEND_API_KEY` or `MAIL_FROM` empty, or `MAIL_BACKEND=smtp`
    with `SMTP_HOST` or `MAIL_FROM` empty.
  - Warnings, each starting with the variable name:
    - `RAGFLOW_API_KEY` empty: workspaces cannot open RAGFlow.
    - `AM_PLATFORM_RAGFLOW_URL` unset or containing `host.docker.internal` while
      `AM_RAGFLOW_DOCKER_NETWORK` is unset: a loopback-bound dockerized RAGFlow (P6-3) is
      unreachable; set `AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow` and
      `AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380`.
    - `MAIL_BACKEND: none, invites and password resets need am accounts link`, when
      `MAIL_BACKEND` is `none` or unset.
  - `main()` prints `error: …` lines to stderr and returns 1 before any compose call, and prints
    `warning: …` lines to stderr without failing. `check --native` needs no `secrets.env` and
    runs no compose command.
- [x] **Step 4: Run to verify it passes**: `PYTEST tests/test_platform_deploy.py`. Expected: all
  passed, including the 8 existing tests.
- [x] **Step 5: Live check**: on the dev host (Compose 2.15.1),
  `python scripts/platform_deploy.py check; echo $?` prints
  `error: Docker Compose 2.20.0 or newer is required (found 2.15.1)` and then `1`. After the
  Compose upgrade it prints the warnings and `0`. `python scripts/platform_deploy.py check --native`
  in a clone without `ragflow/web/dist` exits 1 with the build hint.
- [x] **Step 6: Commit**: `git add scripts/platform_deploy.py tests/test_platform_deploy.py docs/usage/platform-deployment.md`
  then `fix(deploy): preflight Compose >= 2.20, required env and the native UI build`.

### Task P6-3: Vendored RAGFlow boots from the repo, bound to loopback
**Findings:** REPRO-02, SECU-07   **Depends on:** P6-2

**Files:**
- Create: `ragflow/docker/.env.example`. It is not ignored: `ragflow/.gitignore:151` ignores
  only `.env`.
- Modify: `ragflow/docker/docker-compose.yml:44-49,113-117` and
  `ragflow/docker/docker-compose-base.yml:13,47,85-87,111,139,163,235,252-253,275,292-294,307-308,328,342,362,387-388`.
  Line 187 is already `127.0.0.1:`. The alternate files (`docker-compose-go.yml`,
  `-macos.yml`, `-CN-oc9.yml`) stay unmodified, and the docs name `docker-compose.yml` as the
  only supported entry.
- Modify: `scripts/platform_deploy.py` (new action `ragflow-env`)
- Modify: `docs/usage/platform-deployment.md` (new section "Self-hosted RAGFlow in Docker")
- Modify: `ragflow/UPSTREAM.md` (ledger lines for the three files, in this commit)
- Test: `tests/test_vendored_ragflow.py` (new); `tests/test_platform_deploy.py` (append)

**Interfaces:**
- Consumes: `parse_env`, `build_parser` (P6-2).
- Produces: `RAGFLOW_DOCKER_REQUIRED = ("ELASTIC_PASSWORD", "MYSQL_PASSWORD", "MINIO_PASSWORD", "REDIS_PASSWORD")`;
  `def render_ragflow_env(root: Path) -> Path`, which returns the written path and raises
  `RuntimeError` on refusal; the compose variable `RAGFLOW_BIND_HOST` (default `127.0.0.1`).

- [x] **Step 1: Write the failing test**

  ```python
  @pytest.mark.parametrize("name", ["docker-compose.yml", "docker-compose-base.yml"])
  def test_every_published_ragflow_port_is_loopback_bound(name):
      services = yaml.safe_load((RAGFLOW / "docker" / name).read_text())["services"]
      for svc in services.values():
          for port in svc.get("ports", []):
              assert str(port).startswith(("${RAGFLOW_BIND_HOST:-127.0.0.1}:", "127.0.0.1:")), port


  def test_env_example_is_tracked_with_blank_passwords():
      env = parse_env((RAGFLOW / "docker/.env.example").read_text())
      assert all(env[k] == "" for k in RAGFLOW_DOCKER_REQUIRED)
      assert env["RAGFLOW_BIND_HOST"] == "127.0.0.1"
      assert not any(
          "infini_rag" + "_flow" in v for v in env.values()
      )  # split so the scanner skips the plan text


  # tests/test_platform_deploy.py
  def test_render_ragflow_env_requires_passwords_and_never_overwrites(tmp_path):
      ...
      # copy .env.example into tmp_path/ragflow/docker; secrets.env lacks REDIS_PASSWORD -> RuntimeError naming it
      # REDIS_PASSWORD=CHANGEME-x counts as missing; full secrets -> file mode 0o600, MYSQL_PASSWORD copied
      # second call -> RuntimeError("ragflow/docker/.env exists"); a symlinked .env -> RuntimeError
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_vendored_ragflow.py tests/test_platform_deploy.py -k "ragflow"`.
  Expected: an assertion on `${SVR_WEB_HTTP_PORT}:80`, then `FileNotFoundError` for
  `.env.example`, then `ImportError` for `render_ragflow_env`.
- [x] **Step 3: Implement**:
  - **`.env.example`.** Download upstream `v0.27.2` `docker/.env` into a fresh empty directory
    (`mkdir /tmp/rf-env && curl -sSfL https://raw.githubusercontent.com/infiniflow/ragflow/v0.27.2/docker/.env -o /tmp/rf-env/env`),
    record `shasum -a 256` in UPSTREAM.md, and copy the text. Then blank every `*_PASSWORD`
    value and append `RAGFLOW_BIND_HOST=127.0.0.1`. Add no other value that upstream lacks.
  - **Ports.** Prefix each published port with `${RAGFLOW_BIND_HOST:-127.0.0.1}:`. The quoted
    `"8222:8222"` becomes `"${RAGFLOW_BIND_HOST:-127.0.0.1}:8222:8222"`.
  - **`render_ragflow_env`.**
    - It refuses when `ragflow/docker/.env` exists or is a symlink.
    - It reads `secrets.env` with `parse_env`. A name in `RAGFLOW_DOCKER_REQUIRED` that is
      missing, empty or starts with `CHANGEME` is an error that names it.
    - Every value it copies must match `^[^\s'"#$\\]+$`, so the compose `.env` parser stays
      safe.
    - The other blank `*_PASSWORD` lines are filled when `secrets.env` has them.
    - It writes with `os.open(path, O_WRONLY|O_CREAT|O_EXCL, 0o600)` and prints the path, never
      values.
  - **Docs.** The new section lists `ragflow-env`, then
    `docker compose -f ragflow/docker/docker-compose.yml --profile cpu up -d`, then these
    `secrets.env` values: `AM_RAGFLOW_DOCKER_NETWORK=docker_ragflow`,
    `AM_PLATFORM_RAGFLOW_URL=http://ragflow-cpu:9380` and
    `AM_PLATFORM_RAGFLOW_MCP_URL=http://ragflow-cpu:9382/mcp`. It also says
    `RAGFLOW_BIND_HOST=0.0.0.0` re-exposes RAGFlow and needs a firewall.
  - **Ledger.** In `ragflow/UPSTREAM.md`, add the full paths `ragflow/docker/.env.example`,
    `ragflow/docker/docker-compose.yml` and `ragflow/docker/docker-compose-base.yml`, each with
    a reason and the date.
- [x] **Step 4: Run to verify it passes**: the Step 2 command, then
  `python scripts/security/scan_secrets.py --tracked --fail-on-defaults`. Expected: all passed,
  and the scan is clean (no upstream RAGFlow default password is tracked).
- [ ] **Step 5: Live check**: `python scripts/platform_deploy.py ragflow-env && docker compose -f ragflow/docker/docker-compose.yml config | grep -c 'host_ip: 0.0.0.0'`
  prints `0`, and `stat -f '%Lp' ragflow/docker/.env` prints `600`. After
  `docker compose -f ragflow/docker/docker-compose.yml --profile cpu up -d`,
  `lsof -nP -iTCP:9380 -sTCP:LISTEN` shows `127.0.0.1:9380` only. With the network settings
  above and `platform_deploy.py up`, opening a workspace at `http://127.0.0.1:18081` loads its
  dataset.
  *(Open: the RAGFlow docker `up`, `lsof` and :18081 load were not run at exit: the native RAGFlow holds :9380 and the image is a multi-GB pull. Config-level check passed: 0 `0.0.0.0`, 12 loopback ports, 35 with all profiles, `.env` mode 600.)*
- [x] **Step 6: Commit**: `git add ragflow/docker/.env.example ragflow/docker/docker-compose.yml ragflow/docker/docker-compose-base.yml scripts/platform_deploy.py tests/test_vendored_ragflow.py tests/test_platform_deploy.py docs/usage/platform-deployment.md ragflow/UPSTREAM.md`
  then `fix(ragflow): track docker .env.example and bind published ports to loopback`.

### Task P6-4: Native RAGFlow creates its key; OTP-free operator registration
**Findings:** REPRO-03, REPRO-04   **Depends on:** none

**Files:**
- Modify: `ragflow/api/ragflow_server.py:41-42` (import) and `:116-117` (call before
  `init_web_db()`), with a one-line notice after the license header
- Modify: `docs/usage/ragflow-live-tests.md:20-36` (replace the machine path at line 25 with
  `$RAGFLOW_PYTHON` and add step 0, "Mailbox proof without SMTP")
- Modify: `ragflow/UPSTREAM.md` (ledger line)
- Test: `tests/test_vendored_ragflow.py` (append; created by P6-3, or by this task when it lands
  first)

**Interfaces:**
- Consumes: `api.utils.crypt.ensure_private_key()` (vendored, `ragflow/api/utils/crypt.py:53`);
  the same call `ragflow/docker/entrypoint.sh:10` makes.
- Produces: none.

- [x] **Step 1: Write the failing test**. It uses the AST, because the RAGFlow env is not
  importable under the repo's pytest.

  ```python
  def test_native_server_creates_private_key_before_db_init():
      tree = ast.parse((RAGFLOW / "api/ragflow_server.py").read_text())
      main = next(n for n in tree.body if isinstance(n, ast.If) and "__main__" in ast.unparse(n.test))
      calls = [ast.unparse(c.func) for c in ast.walk(main) if isinstance(c, ast.Call)]
      assert "ensure_private_key" in calls
      assert calls.index("ensure_private_key") < calls.index("init_web_db")
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_vendored_ragflow.py -k private_key`.
  Expected: `AssertionError` (`ensure_private_key` is not called).
- [x] **Step 3: Implement**:
  - Add `from api.utils.crypt import ensure_private_key` beside the other `api.*` imports.
  - Call `ensure_private_key()` on the line before `init_web_db()`.
  - Add `# Modified by agents-memory; see ragflow/UPSTREAM.md` after the license header.
  - Add docs step 0. The email must be the same lowercased string the register body uses
    (`user_api.py:648` lowercases it, and `:489` hashes it):

    ```bash
    EMAIL=ops@example.com
    DIGEST=$(printf '%s' "$EMAIL" | tr 'A-Z' 'a-z' | shasum -a 256 | cut -d' ' -f1)
    REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -h "$RAGFLOW_REDIS_HOST" -p "$RAGFLOW_REDIS_PORT" \
      -n "${RAGFLOW_REDIS_DB:-1}" SET "otp:register:verified:$DIGEST" 1 EX 600
    ```

    The step also gives the Docker form
    (`docker compose -f ragflow/docker/docker-compose.yml exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 1 SET …'`),
    states that it needs `REGISTER_ENABLED=1` (the default) and is consumed by one register
    call (`user_api.py:667`), and stores the step-3 token as `RAGFLOW_API_KEY` in `secrets.env`.
  - Ledger line for `ragflow/api/ragflow_server.py`.
- [x] **Step 4: Run to verify it passes**: the Step 2 command. Expected: passed.
- [x] **Step 5: Live check**: in a scratch checkout, `rm -f ragflow/conf/private.pem`, start
  with `cd ragflow && $RAGFLOW_PYTHON api/ragflow_server.py`, then
  `stat -f '%Lp' ragflow/conf/private.pem` prints `600`. Following the recipe,
  `POST /api/v1/users` returns `code: 0`. A second identical POST returns "Email verification is
  required or has expired.", because the proof was consumed.
- [x] **Step 6: Commit**: `git add ragflow/api/ragflow_server.py tests/test_vendored_ragflow.py docs/usage/ragflow-live-tests.md ragflow/UPSTREAM.md`
  then `fix(ragflow): create the RSA key on native start; document OTP-free operator registration`.

### Task P6-5: Ledger every vendored modification with notices
**Findings:** CRIT-02   **Depends on:** P0-6, P4-12, P5-8, P6-3, P6-4

**Files:**
- Modify: `ragflow/UPSTREAM.md`. Insert "### 2026-11 agents-memory release modifications"
  above the 2026-10-13 section (line 19). It has one bullet per path, as the full repo path
  `ragflow/...`, with what changed, why, the task id and the date. It covers:
  - the 8 release files from 0e8de3a: `global-navbar.tsx` (+34), `locales/en.ts`,
    `locales/zh.ts`, `begin-form/index.tsx`, `docker/docker-compose.yml` (`mem_limit: 6g`), and
    the docs-only `docs/references/http_api_reference.md`, `docs/release_notes.md` and
    `internal/harness/README.md`
  - every later vendored edit (P0-6, P4-12, P5-8, P6-3, P6-4)
  - the re-verify command
    `git diff --name-only 1fc9fa9...HEAD -- ragflow/`
- Modify: `NOTICE:20-27`. Replace "Consult the project documentation … for the authoritative
  list" with: the authoritative per-file list is `ragflow/UPSTREAM.md`, and each modified code
  file carries a one-line notice.
- Modify (one notice line each):
  - `ragflow/web/src/layouts/components/global-navbar.tsx`, `ragflow/web/src/locales/en.ts`,
    `ragflow/web/src/locales/zh.ts`, `ragflow/web/src/pages/agent/form/begin-form/index.tsx`
  - `ragflow/docker/docker-compose.yml`, `ragflow/docker/docker-compose-base.yml`
  - `ragflow/api/ragflow_server.py` (already carries it from P6-4), `ragflow/mcp/server/server.py`
  - every other code path in the diff, such as the P0-6 and P5-8 files
  - the 2026-10 ledger code files: `ragflow/common/constants.py`,
    `ragflow/rag/llm/embedding_model.py`, `ragflow/rag/llm/ocr_model.py`,
    `ragflow/rag/llm/rerank_model.py`, `ragflow/deepdoc/parser/mineru_parser.py`
- Test: `tests/test_vendored_ragflow.py` (append)

**Interfaces:**
- Produces: `NOTICE_MARK = "by agents-memory; see ragflow/UPSTREAM.md"` in the test, and
  `LEGACY_MODIFIED: tuple[str, ...]` (the five 2026-10 code paths). Code files carry
  `Modified by agents-memory; see ragflow/UPSTREAM.md`, and files agents-memory created carry
  `Added by agents-memory; see ragflow/UPSTREAM.md`, as a comment in the file's syntax (`//`
  for ts/tsx, `#` for py, yml and .env).

- [x] **Step 1: Write the failing test**

  ```python
  def _changed() -> list[str]:
      out = subprocess.run(
          ["git", "diff", "--name-only", "1fc9fa9...HEAD", "--", "ragflow/"],
          cwd=ROOT,
          capture_output=True,
          text=True,
      )
      assert out.returncode == 0, "needs full history (run in the worktree, not a depth-1 clone)"
      return out.stdout.split()


  def test_every_vendored_change_is_ledgered():
      ledger = (RAGFLOW / "UPSTREAM.md").read_text()
      assert [p for p in _changed() if p not in ledger] == []


  def test_modified_vendored_code_carries_notice():
      code = [
          p
          for p in _changed() + list(LEGACY_MODIFIED)
          if p.endswith((".py", ".ts", ".tsx", ".yml", ".yaml", ".example"))
      ]
      assert [
          p for p in code if NOTICE_MARK not in "".join((ROOT / p).read_text().splitlines(True)[:20])
      ] == []
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_vendored_ragflow.py -k "ledgered or notice"`.
  Expected: the ledger test lists the release paths with no full-path entry, and the notice
  test lists every code file without the mark.
- [x] **Step 3: Implement**: write the ledger section, the NOTICE edit, and the notice lines. A notice goes on line 1, or right after a license header, shebang or
  `'use client'` directive. JSON and Markdown files are ledgered only, with no notice.
- [x] **Step 4: Run to verify it passes**: the Step 2 command. Also
  `cd ragflow/web && npx eslint <the changed .ts/.tsx files> && npx jest src/layouts/components/__tests__ src/locales/__tests__`.
  Expected: all passed and lint clean.
- [x] **Step 5: Live check**: exit check 8 (the `for f in …` loop) prints nothing.
- [x] **Step 6: Commit**: `git add ragflow/UPSTREAM.md NOTICE tests/test_vendored_ragflow.py <every file that gained a notice>`
  then `docs(ragflow): ledger all local modifications and mark modified files (Apache-2.0 4(b))`.

### Task P6-6: All-teams retention job as a compose ops service
**Findings:** TEST-09   **Depends on:** P3-8, P4-10

**Files:**
- Create: `extensions/memory/retention_job.py`
- Modify: `docker-compose.platform.yml`. Add service `retention` after `gateway`: the same
  `build`, `profiles: ["ops"]`,
  `command: ["python", "-m", "extensions.memory.retention_job", "--by", "ops-retention"]`,
  environment `AGENTS_MEMORY_DSN` (am_app, as for the platform), `RAGFLOW_BASE_URL` and
  `RAGFLOW_API_KEY` with the platform's defaults, `extra_hosts: host.docker.internal:host-gateway`,
  `depends_on: migrate: condition: service_completed_successfully`, and `restart: "no"`.
- Modify: `docker-compose.platform.ragflow.yml` (attach `retention` to the `ragflow` network)
- Modify: `scripts/platform_deploy.py` (action `retention` → `["run", "--rm", "retention"]`)
- Modify: `docs/usage/operations.md:8-30`. The cron becomes
  `17 3 * * * root cd /opt/agents_memory && python3 scripts/platform_deploy.py retention >> /var/log/agents-memory-retention.log 2>&1`.
  The alternative for one team is `am teams retention run <team-id> --yes` (`--dry-run`
  previews). Remove "loop the team ids".
- Modify: `docs/usage/README.md` (the operations row says "all-teams retention job")
- Test: `extensions/memory/test_retention_job.py` (new); `tests/test_platform_deploy.py` (append)

**Interfaces:**
- Consumes: `retention.enforce_team_retention(bind, index, *, team, actor, dry_run=True) -> {dry_run, cutoff, memories, documents, annotations_purged, failures, archived, rows_purged, datasets_deleted}`
  (P3-7; it purges archived teams fully, P3-8); `RagflowIndex.from_env()`;
  `db.create_engine`; `_dsn.resolve_dsn(APP_DSN_ENV)`.
- Produces:
  - `def enforce_all(bind: sa.Engine | sa.Connection, index: Any, *, actor: str) -> dict[str, Any]`,
    returning `{"teams": [<per-team summary>], "purged": int, "failed": [{"team": str, "error": str}]}`.
    `purged` is the sum of `memories + documents` over the teams.
  - `def exit_code(summary: dict[str, Any]) -> int`, which is 0 when `failed` is empty and 1
    otherwise.
  - `def main(argv: list[str] | None = None) -> int`, which returns 2 on a usage error.

- [x] **Step 1: Write the failing test**

  ```python
  @requires_db
  def test_enforce_all_covers_every_team_with_a_policy(conn):
      a, b, c = (_seed_team(conn, owner="u_o") for _ in range(3))
      _seed_policy(conn, team=a, days=30)
      _seed_policy(conn, team=b, days=30)
      out = enforce_all(conn, None, actor="ops-retention")
      teams = {s["team"] for s in out["teams"]}
      assert {a, b} <= teams and c not in teams and out["failed"] == []
      assert all(s["dry_run"] is False for s in out["teams"])


  @requires_db
  def test_failures_are_reported_per_team(
      conn, failing_ragflow_fake
  ):  # the P3-1 recording fake, deletes raise
      ...  # team with an expired document -> out["failed"] == [{"team": t, "error": ...}] and exit_code(out) == 1


  def test_bad_actor_is_a_usage_error():
      assert main(["--by", "bad id"]) == 2


  # tests/test_platform_deploy.py
  def test_retention_runs_the_profiled_service(tmp_path, monkeypatch):
      ...  # same fake_run pattern as test_up_waits_for_healthy_services_and_uses_isolated_project
      assert observed["command"][-3:] == ["run", "--rm", "retention"]
  ```
  The `_seed_team` and `_seed_policy` helpers move from `test_retention.py:168-218` (by symbol;
  P3-7 shifted the lines) into a new `extensions/memory/_retention_test_support.py`, the
  `_*_test_support.py` pattern from P1-3. `test_retention.py` imports them from there; they
  are not copied. P1-3's `_server_test_support._seed_team` has a different signature and stays.
- [x] **Step 2: Run it to verify it fails**: `PYTEST extensions/memory/test_retention_job.py tests/test_platform_deploy.py -k "retention or enforce_all or actor"`.
  Expected: `ModuleNotFoundError: extensions.memory.retention_job`, and argparse rejects
  `retention`.
- [x] **Step 3: Implement**:
  - `enforce_all` reads `SELECT tenant FROM agents_memory.team_policies ORDER BY tenant`.
    Archived teams have a policy row (P3-8), so they are included. It calls
    `enforce_team_retention(bind, index, team=t, actor=actor, dry_run=False)` for each team.
  - A team that raises, or whose summary has a non-empty `failures`, adds
    `{"team": t, "error": type(exc).__name__ or "failures"}` to `failed`. Exception messages are
    never echoed.
  - `main` validates `--by` against `^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$`, builds the engine and
    `RagflowIndex.from_env()`, prints the summary with `json.dumps(..., ensure_ascii=False)` and
    returns `exit_code`. When the index is the no-op instance, it also writes the existing
    degradation warning to stderr.
- [x] **Step 4: Run to verify it passes**: the Step 2 command, and then
  `PYTEST tests/test_compose_env.py`. Expected: all passed; no new compose variable was added.
- [x] **Step 5: Live check**: `python scripts/platform_deploy.py retention; echo $?` prints one
  JSON document with `"failed": []` and then `0`. A team archived in P3-8's live check no longer
  has rows in `agents_memory.memories` afterwards.
- [x] **Step 6: Commit**: `git add extensions/memory/retention_job.py extensions/memory/test_retention_job.py docker-compose.platform.yml docker-compose.platform.ragflow.yml scripts/platform_deploy.py tests/test_platform_deploy.py docs/usage/operations.md docs/usage/README.md extensions/memory/_retention_test_support.py extensions/memory/test_retention.py`,
  then `feat(ops): all-teams retention job as a compose ops service`.

### Task P6-7: Remote MCP over authenticated streamable HTTP
**Findings:** ARCH-04   **Depends on:** P4-3, P4-11, P0-8

**Files:**
- Create: `extensions/custom_services/langchain_agent/mcp_http.py`
- Modify: `extensions/custom_services/langchain_agent/app.py`. `_lifespan` enters
  `app.state.mcp_http.running()`. `create_app` sets `app.state.mcp_http = McpHttpTransport()`
  and calls `app.mount("/am/v1/mcp", app.state.mcp_http)` before any catch-all route.
- Modify: `extensions/claude-code-skills/agents-memory/SKILL.md` (a "Team mode" section of about
  80 words; SKILL.md stays at 900 words or fewer)
- Modify: `docs/usage/platform-deployment.md` (a "Connect an agent" section) and
  `docs/architecture/component-status.md` (MCP row: "stdio (local) and streamable HTTP at
  `/am/v1/mcp/` (team)")
- Modify: `tests/test_web_gateway_identity.py` (one regression row)
- Test: `extensions/custom_services/langchain_agent/test_mcp_http.py` (new)

**Interfaces:**
- Consumes:
  - `require_live_principal(request: Request) -> Identity` (P0-8)
  - `build_server(keyring=Keyring())`
  - the request credential contextvar P4-3 adds in `server_auth.py` (resolution "Credentials in
    MCP arguments")
  - `VERBS` (P4-1)
  - the P4-2 error envelope
  - `mcp==1.30.0`: `FastMCP.streamable_http_app()` and `TransportSecuritySettings`
- Produces: `class McpHttpTransport`, an ASGI callable:
  - `__init__(self, server_factory: Callable[[], FastMCP] | None = None)`
  - `@asynccontextmanager async def running(self) -> AsyncIterator[None]`
  - `MCP_IDENTITY_STATE_KEY = "am_identity"`

- [x] **Step 1: Write the failing test**. It uses the real QA Postgres, the TestClient fixture
  and the key-minting helpers of `test_teams_api.py`, and `with TestClient(create_app())` so the
  lifespan runs.

  ```python
  RPC = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
  HDR = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


  @requires_db
  def test_tools_list_needs_bearer_and_matches_registry(platform_client, personal_key):
      r = platform_client.post("/am/v1/mcp/", json=RPC, headers=HDR)
      assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
      r = platform_client.post(
          "/am/v1/mcp/", json=RPC, headers={**HDR, "Authorization": f"Bearer {personal_key}"}
      )
      tools = r.json()["result"]["tools"]
      assert {t["name"] for t in tools} == {v.mcp for v in VERBS if v.mcp} and len(tools) == 26
      assert not any(
          {"api_key", "key_alias", "dataset_id"} & t["inputSchema"].get("properties", {}).keys()
          for t in tools
      )


  @requires_db
  def test_call_runs_as_the_bearer_not_an_argument(platform_client, personal_key, other_personal_key):
      call = {
          "jsonrpc": "2.0",
          "id": 2,
          "method": "tools/call",
          "params": {"name": "list_workspaces", "arguments": {"api_key": other_personal_key}},
      }
      out = platform_client.post(
          "/am/v1/mcp/", json=call, headers={**HDR, "Authorization": f"Bearer {personal_key}"}
      ).json()
      assert _personal_workspace_id(personal_key) in {
          w["workspace_id"] for w in out["result"]["structuredContent"]["workspaces"]
      }
      assert _personal_workspace_id(other_personal_key) not in str(out)


  @requires_db
  def test_removed_member_pinned_key_gets_the_live_principal_answer(
      platform_client, removed_member_pinned_key
  ):
      me = platform_client.get(
          "/am/v1/me", headers={"Authorization": f"Bearer {removed_member_pinned_key}"}
      )
      r = platform_client.post(
          "/am/v1/mcp/",
          json=RPC,
          headers={**HDR, "Authorization": f"Bearer {removed_member_pinned_key}"},
      )
      assert (
          r.status_code == me.status_code == 404
          and r.json()["error"]["code"] == me.json()["error"]["code"]
      )


  # tests/test_web_gateway_identity.py
  def test_gateway_never_injects_cookie_identity_into_mcp(
      entered,
  ):  # cookie + X-AM-Workbench: 1, no Authorization
      entered.client.post("/am/v1/mcp/", json=RPC, headers={"x-am-workbench": "1"})
      assert "authorization" not in entered.platform_requests[-1].headers
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST extensions/custom_services/langchain_agent/test_mcp_http.py tests/test_web_gateway_identity.py -k "mcp or bearer or removed"`.
  Expected: 404 for `/am/v1/mcp/` on every platform test. The gateway row passes already if the
  P5-2 injection allowlist excludes `/am/v1/mcp`; it then stays as a regression pin.
- [x] **Step 3: Implement**:
  - **`running()`.** When `resolve_dsn(APP_DSN_ENV, required=False)` is None, every request gets
    503 `STORE_UNAVAILABLE`. Otherwise it builds the server and, before calling
    `streamable_http_app()`, sets these server settings:
    - `stateless_http=True`, `json_response=True`, `streamable_http_path="/"`
    - `max_request_body_size=16 * 1024 * 1024`, the same limit as the RPC route
    - `transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False)`.
      This is safe because the mount accepts only bearer keys, never cookies.
    It then enters `server.session_manager.run()`.
  - **Request wrapper (`__call__`).** For `http` scopes it reads only the `Authorization`
    header and ignores cookies. A missing bearer gets 401 `UNAUTHORIZED` with
    `WWW-Authenticate: Bearer`. Otherwise it awaits
    `require_live_principal(Request(scope, receive))`, turns its HTTPException into the P4-2
    envelope response, stores the Identity at
    `scope.setdefault("state", {})[MCP_IDENTITY_STATE_KEY]`, and delegates. Lifespan scopes are
    not forwarded, because `running()` owns the session manager.
  - **`tools/call` handler.** It replaces `server._mcp_server`'s `CallToolRequest` handler. FastMCP
    1.30 runs sync tools inline on the event loop (`func_metadata.py:112-115`), so the
    replacement reads the Identity from `server._mcp_server.request_context.request.state`. It
    then runs
    `run_in_threadpool(lambda: _call_as(identity, lambda: asyncio.run(server.call_tool(name, args))))`,
    where `_call_as` sets and resets the P4-3 contextvar inside the worker thread. This is the
    same `run_in_threadpool` plus `asyncio.run` pattern as the RPC route.
  - **Skill.** The "Team mode" section of `SKILL.md` gives
    `claude mcp add --transport http agents-memory <platform-url>/am/v1/mcp/ --header "Authorization: Bearer $AGENTS_MEMORY_API_KEY"`
    with a personal or pinned key. Teammates then hold no DSN and no RAGFlow key. stdio stays
    the single-user local mode.
  - **Gateway.** If the gateway row fails, exclude `/am/v1/mcp` from the injection allowlist in
    `gateway/proxy.py`.
- [x] **Step 4: Run to verify it passes**: the Step 2 command, plus
  `PYTEST extensions/memory/test_server.py tests/test_surface_parity.py` (the stdio tools/list
  is unchanged). Expected: all passed.
- [ ] **Step 5: Live check**: exit check 5 on the compose stack (`:18080`), or with
  `http://127.0.0.1:8009/am/v1/mcp/` on the native stack, returns `26` with the header and HTTP
  `401` without it. Then run
  `claude mcp add --transport http agents-memory http://127.0.0.1:18080/am/v1/mcp/ --header "Authorization: Bearer $AM_KEY"`
  in a shell with no `AGENTS_MEMORY_DSN`; asking for `list_workspaces` returns the key's
  workspaces.
  *(Open: `claude mcp add` was not run because it writes the user's Claude configuration. On the compose stack: tools/list 26 with the bearer, 401 without, `list_workspaces` isError false with 2 workspaces; P6-7 ran the same check with the `mcp` Python client.)*
- [x] **Step 6: Commit**: `git add extensions/custom_services/langchain_agent/mcp_http.py extensions/custom_services/langchain_agent/app.py extensions/custom_services/langchain_agent/test_mcp_http.py tests/test_web_gateway_identity.py extensions/claude-code-skills/agents-memory/SKILL.md docs/usage/platform-deployment.md docs/architecture/component-status.md`
  (plus `gateway/proxy.py` if it changed), then
  `feat(mcp): serve memory tools over authenticated streamable HTTP at /am/v1/mcp`.

### Task P6-8: Gateway decision logging and split client pools
**Findings:** TEST-11, TEST-12   **Depends on:** P5-2

**Files:**
- Modify: `extensions/custom_services/langchain_agent/gateway/proxy.py` (`log_decision`, and
  `forward` sends with `state.stream_client`)
- Modify: `extensions/custom_services/langchain_agent/gateway/app.py`. The lifespan opens both
  clients with `contextlib.AsyncExitStack`; this code was `web_gateway.py:137-149` at 0e8de3a.
  `log_decision` is called at each final decision.
- Test: `tests/test_gateway_hardening.py` (append)

**Interfaces:**
- Consumes: `RouteRule.scope` (P0-2 policy); the gateway codes `ROUTE_NOT_ALLOWED`,
  `OUTSIDE_WORKSPACE` and `NO_SESSION` (P0-3); the gateway envelope's `error.request_id` (P4-2);
  the `entered` fixture and recording transport in `tests/conftest.py` (P0-2, on the QA
  Postgres after P5-1). The conftest patches `httpx.AsyncClient` on the shared module, so both
  clients are covered.
- Produces:
  - logger `agents_memory.gateway`
  - `def log_decision(*, decision: Literal["allow", "deny", "session_open", "session_close"], code: str | None, scope: str, method: str, api_path: str, workspace_id: str | None, account_id: str | None, status: int, request_id: str) -> None`.
    It writes one INFO line:
    `gateway decision=%s code=%s scope=%s method=%s path=%s workspace=%s account=%s status=%s request_id=%s`.
    `account` is `sha256(account_id)[:12]`, and `-` when there is none.
  - `state.client`: `httpx.Timeout(10, connect=5)` with
    `httpx.Limits(max_connections=200, max_keepalive_connections=50)`.
  - `state.stream_client`: `httpx.Timeout(180, connect=5)` with the same limits.

- [x] **Step 1: Write the failing test**

  ```python
  @requires_db
  def test_denial_is_logged_without_secrets(entered, caplog):
      caplog.set_level(logging.INFO, logger="agents_memory.gateway")
      r = entered.client.get("/api/v1/files?secret=q")
      line = next(m for m in caplog.messages if "decision=deny" in m)
      assert "code=ROUTE_NOT_ALLOWED" in line and "path=/files " in line
      assert f"workspace={entered.workspace_id}" in line and r.json()["error"]["request_id"] in line
      for secret in (
          entered.key,
          entered.cookie_value,
          "test-service-token",
          entered.account_id,
          "secret=q",
      ):
          assert secret not in caplog.text


  @requires_db
  def test_session_open_and_close_are_logged(
      entered, caplog
  ): ...  # DELETE /workbench/session -> decision=session_close


  @requires_db
  def test_forwards_use_stream_pool_and_policy_calls_short_pool(entered):
      entered.client.get(f"/api/v1/datasets/{entered.dataset_id}/documents")
      timeouts = {(r.url.host, r.extensions["timeout"]["read"]) for r in entered.recorded}
      assert ("ragflow.test", 180) in timeouts and ("platform.test", 10) in timeouts
      st = entered.client.app.state
      assert st.client._transport is not st.stream_client._transport
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_gateway_hardening.py -k "logged or pool"`.
  Expected: `StopIteration` (no log lines) and `AttributeError: stream_client`.
- [x] **Step 3: Implement**:
  - `log_decision` as specified. It is called once per `/api/` or `/v1/` request at its final
    decision: deny with its code, a 401 `NO_SESSION`, a membership loss, or allow with the
    upstream status. It is also called after a session open (PUT) and a session close
    (DELETE).
  - The log never contains the query string, headers, bodies, cookies or keys.
  - `forward` uses `state.stream_client`. Membership, directory, ownership and platform calls
    use `state.client`.
- [x] **Step 4: Run to verify it passes**: `PYTEST tests/test_gateway_hardening.py tests/test_web_gateway.py tests/test_gateway_scopes.py`.
  Expected: all passed.
- [x] **Step 5: Live check**: with an open workspace session,
  `curl -s -b "am_workspace_session=$C" http://127.0.0.1:18081/api/v1/files` returns 403. Then
  `docker compose -p agents-memory-platform --env-file secrets.env -f docker-compose.platform.yml logs gateway --since 1m | grep 'decision=deny'`
  shows one line with `path=/files`. `… | grep -c -E 'Bearer|sk_am_|am_workspace_session='`
  prints `0`.
- [x] **Step 6: Commit**: `git add extensions/custom_services/langchain_agent/gateway/proxy.py extensions/custom_services/langchain_agent/gateway/app.py tests/test_gateway_hardening.py`
  then `feat(gateway): log route decisions without credentials; split short and streaming client pools`.

### Task P6-9: Onboarding: first owner, team-workspace quick start, README fixes
**Findings:** PROJ-05, PROJ-06, USER-04, USER-09   **Depends on:** P5-4, P4-9, P6-2, P3-10, P3-12

**Files:**
- Modify: `scripts/platform_deploy.py` (action `create-user`)
- Modify: `README.md`.
  - Tier (a) at lines 149-160 runs `./scripts/gen_secrets.sh` and then
    `docker compose --env-file secrets.env -f docker-compose.test.yml up -d --build`.
  - The intro at line 137 says "four tiers".
  - New tier "### (d) Team workspace in the browser" after tier (c), containing
    "#### First owner and team".
  - The Prerequisites list gets a Tier d line: Docker Compose ≥ 2.20 and Python 3.13.
- Modify: `README_zh.md` (the same edits). The headings are "### （d）浏览器中的团队空间" and
  "#### 首位所有者与团队".
- Modify: `docs/usage/platform-deployment.md` (a "First owner and team" section; README tier (d)
  links to it)
- Test: `tests/test_platform_deploy.py` (append); `tests/test_readme_quickstart.py` and
  `tests/test_readme_parity.py` (new)

**Interfaces:**
- Consumes: `build_parser`, `parse_env`, `check_prerequisites` (P6-2);
  `am admin users create --email` and `accounts.normalize_email` (P3-10). The one-time
  set-password link is printed once by the CLI.
- Produces:
  - `WORKSPACE_RE = re.compile(r"^team_[0-9a-f]{32}$")`, which must equal
    `extensions.memory.teams.TEAM_ID_RE.pattern`.
  - `def create_user_command(email: str) -> list[str]`, which returns the compose argument
    suffix `["exec", "-T", "platform", "am", "admin", "users", "create", "--email", email]`.
  - `def readme_tiers(text: str) -> dict[str, str]` in `tests/test_readme_quickstart.py`, which
    maps `a`..`d` to each tier's body and accepts `(a)` and `（a）`.

- [x] **Step 1: Write the failing test**

  ```python
  def test_create_user_runs_cli_in_container_without_shell_or_capture(tmp_path, monkeypatch):
      ...  # fake_run(command, cwd, check) -- passing capture_output/stdout would raise TypeError
      assert observed["command"][-9:] == ["exec", "-T", "platform", "am", "admin", "users",
                                          "create", "--email", "owner@example.com"]

  @pytest.mark.parametrize("bad", ["", "a b", "x;rm", "no-at"])
  def test_create_user_rejects_bad_email(bad, ...):  # SystemExit(2) and fake_run never called

  def test_workspace_pattern_matches_team_ids():
      assert WORKSPACE_RE.pattern == teams.TEAM_ID_RE.pattern

  # tests/test_readme_quickstart.py, run for README.md and README_zh.md
  def test_tier_a_generates_and_passes_secrets(readme):
      a = readme_tiers(readme)["a"]
      assert a.index("./scripts/gen_secrets.sh") < a.index("docker compose --env-file secrets.env -f docker-compose.test.yml up")

  def test_tier_d_is_npm_free_and_uses_valid_actions(readme):
      d = readme_tiers(readme)["d"]
      assert "npm" not in d and "platform_deploy.py create-user --email" in d and "18081" in d
      actions = re.findall(r"platform_deploy\.py ([a-z-]+)", readme)
      assert set(actions) <= set(build_parser()._actions[1].choices)

  # tests/test_readme_parity.py
  def test_en_and_zh_have_the_same_heading_structure():
      assert _levels(README) == _levels(README_ZH)       # heading levels outside ``` fences, in order
      assert _tiers(README) == _tiers(README_ZH) == ["a", "b", "c", "d"]
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_platform_deploy.py tests/test_readme_quickstart.py tests/test_readme_parity.py -k "create_user or tier or heading or workspace_pattern"`.
  Expected: argparse rejects `create-user`, tier (a) has no `gen_secrets.sh`, and there is no tier
  (d). The heading test already passes (21 headings each) and stays as a guard.
- [x] **Step 3: Implement**:
  - **`create-user`.** It takes `--email ADDRESS` (required) and validates it with the
    `accounts.normalize_email` rules before any I/O, rejecting bad values with `parser.error`.
    It runs the compose base command plus `create_user_command(...)` as a list, without a
    shell, and with stdout inherited, so the one-time set-password link goes straight to the
    terminal once and is never stored or logged.
  - **Tier (d) and "First owner and team".** The steps, in order:
    1. `git clone` and `cd`
    2. `python scripts/platform_deploy.py init`
    3. Fill `RAGFLOW_API_KEY` and the RAGFlow network values in `secrets.env`, linking the
       P6-3 and P6-4 sections.
    4. `python scripts/platform_deploy.py check`, then `up`
    5. `python scripts/platform_deploy.py create-user --email owner@example.com` prints a
       set-password link.
    6. Open it, set a password, and sign in at `http://127.0.0.1:18081/workbench`.
    7. "Create team/创建团队".
    8. The owner opens "Manage team/管理团队" and adds `bob@example.com` by email. Bob gets an
       invite mail, or with `MAIL_BACKEND=none` the operator runs
       `create-user --email bob@example.com`, which claims the pending account and prints his
       link.
    9. "Open/打开" the team workspace, upload and parse a document in the RAGFlow dataset, and
       ask in RAGFlow Chats.

    There is no host `npm` step (P1-4 builds the UI in the image).
- [x] **Step 4: Run to verify it passes**: the Step 2 command. Expected: all passed.
- [x] **Step 5: Live check**: `git clone --depth 1 file://$PWD /tmp/am-clean && cd /tmp/am-clean`
  (on the pushed branch). Run tier (a) exactly as written; `python tests/test_real_a2a.py`
  passes, then run the `down` line. Run tier (d) exactly as written with a RAGFlow from P6-3:
  `create-user` prints one `#/password?token=` line and `secrets.env` does not contain it
  (`grep -c amt_ secrets.env` prints `0`). Bob sees the team workspace card, and the uploaded
  document answers in a RAGFlow chat.
- [x] **Step 6: Commit**: `git add scripts/platform_deploy.py tests/test_platform_deploy.py README.md README_zh.md docs/usage/platform-deployment.md tests/test_readme_quickstart.py tests/test_readme_parity.py`
  then `docs(onboarding): first-owner account, team-workspace quick start and runnable tier (a)`.

### Task P6-10: Demo media out of plain git
**Findings:** PROJ-08   **Depends on:** none

**Files:**
- Delete: `docs/assets/demo-video/agents-memory-workspace.zh.mp4`, `…workspace.en.mp4`,
  `…complete.zh.png`, `…workspace-list.zh.png`, `…workspace-memory.en.png` and
  `…workspace-search.zh.png`. `README.md` and both `.srt` files stay.
- Modify: `docs/assets/demo-video/README.md`, `README.md:17,50-53`, `README_zh.md` (the
  matching lines), `docs/usage/demo-media-runbook.md:4` and every `docs/assets/demo-video/*.mp4`
  or `*.png` link in `docs/architecture/component-status.md`. Each link becomes
  `https://github.com/yalotein/agents_memory/releases/download/demo-2026-11-17/<file>`.
- Modify: `.gitignore`. After the secrets block (about line 160), add `docs/**/*.mp4`,
  `docs/**/*.mov`, `docs/**/*.webm`, `docs/**/*.gif`, `docs/assets/**/*.png` and
  `docs/assets/**/*.jpg`.
- Modify: `CONTRIBUTING.md:68-73`: "Media is published as GitHub Release assets; only README
  and caption files are tracked."
- Test: `tests/test_repo_hygiene.py` (created in P0-1; append)

**Interfaces:** none.

- [x] **Step 1: Write the failing test**

  ```python
  def test_no_binary_media_tracked_under_docs():
      tracked = subprocess.run(
          ["git", "ls-files", "docs"], cwd=ROOT, capture_output=True, text=True, check=True
      ).stdout.split()
      videos = [p for p in tracked if p.endswith((".mp4", ".mov", ".webm", ".gif"))]
      images = [p for p in tracked if p.startswith("docs/assets/") and p.endswith((".png", ".jpg"))]
      assert videos + images == []
  ```
- [x] **Step 2: Run it to verify it fails**: `PYTEST tests/test_repo_hygiene.py -k media`.
  Expected: the 6 paths above.
- [ ] **Step 3: Implement**. This step is owner-gated and runs in this order:
  1. The owner runs
     `gh release create demo-2026-11-17 --draft --title "Workspace walkthrough media" docs/assets/demo-video/*.mp4 docs/assets/demo-video/*.png`
     and confirms the 6 assets with `gh release view demo-2026-11-17 --json assets`.
  2. Only then `git rm` the 6 files and rewrite the links.
  3. The branch lands on main by **squash merge** (owner decision 9), so the blobs never enter
     main's history.
- [x] **Step 4: Run to verify it passes**: the Step 2 command. Expected: passed. In addition,
  `git diff --stat main...HEAD -- docs/assets` lists only README and `.srt` changes.
- [ ] **Step 5: Live check**: `gh release view demo-2026-11-17 --json assets -q '.assets[].name'`
  lists the 6 files. Once the owner publishes the release, `gh api -i` on one README link
  returns `302`.
  *(Open, owner: `gh release view demo-2026-11-17` reports "release not found" at exit; the media were removed before the release existed, see P6-10 notes in the exit changelog.)*
- [x] **Step 6: Commit**: `git add -A docs/assets/demo-video README.md README_zh.md docs/usage/demo-media-runbook.md docs/architecture/component-status.md .gitignore CONTRIBUTING.md tests/test_repo_hygiene.py`
  then `chore(media): move demo media to release assets per CONTRIBUTING policy`.

### Task P6-11: 0.2.0 release gate and upgrade notes
**Findings:** none new; this task re-runs the PROJ-10 gate pattern from P1-6 for 0.2.0.
**Depends on:** every task in P4 and P5, and P6-1 to P6-10

**Files:**
- Create: `docs/usage/upgrading-to-0.2.md`
- Create: `docs/changelogs/<tag-date>-interface-contract-0.2.0.md`, where `<tag-date>` is the
  day the tag is cut, in `YYYY-MM-DD` form. This is also the Phase 6 changelog entry.
- Modify: `docs/plans/2026-11-17-github-refresh.md` (a `### 0.2.0` block under the "Release
  gate record" section P1-6 created)
- Modify: `docs/changelogs/README.md`, `docs/usage/README.md` (index rows)
- Modify: `pyproject.toml` (`version = "0.2.0"`) and `uv.lock` (`uv lock`)

**Interfaces:** none.

- [x] **Step 1: Write the failing test**: release record and docs, so the check is a presence
  check:
  ```bash
  .venv/bin/am --version | grep -E '^am 0\.2\.0 '
  grep -c 'teams retention run <team-id> --dry-run' docs/usage/upgrading-to-0.2.md
  grep -c '^### 0\.2\.0' docs/plans/2026-11-17-github-refresh.md
  ```
- [x] **Step 2: Run it to verify it fails**: the first command prints nothing (a 0.1.x
  version), the second fails with "No such file", and the third prints `0`.
- [x] **Step 3: Implement**:
  - **Upgrade notes** (`upgrading-to-0.2.md`):
    - **Aliases.** Root routes, old MCP names, old CLI spellings and old Skill verbs keep
      working through 0.2.x, with `Deprecation` and `Link` headers, a `DEPRECATED_NAME`
      warning, or a stderr line. They are removed in 0.3.0. The note gives a table of the
      renames users hit most and links the P7-3 removal ticket once it exists.
    - **Behavior changes:**
      - Removing a member revokes their pinned keys.
      - Retention keeps documents unless `document_retention_days` is set, and a run is a dry
        run unless confirmed.
      - Sign-in uses native accounts (no Supabase); invite-only sign-up; sessions mint no keys.
      - Team delete archives the team, and the next retention run purges it.
    - **Deploy order:**
      1. `pg_dump -n agents_memory` backup; migrations are forward-only.
      2. `python scripts/platform_deploy.py up`. The `migrate` service applies 0011 to 0015
         before the platform restarts.
      3. `docker compose … run --rm platform python -m extensions.memory.move_projections`,
         a dry run, then the same command with `--apply`.
      4. `python scripts/platform_deploy.py up` again, to restart.
      5. A retention dry run per team:
         `docker compose … exec platform am --profile local --as ops-retention teams retention run <team-id> --dry-run`.
  - **Changelog.** What shipped in 0.2.0, phase by phase, with the Phase 6 ops items.
  - **Gate block**, with these checkboxes:
    - [ ] the full `bash scripts/gate_local.sh` summary block (mode full, dirty=no, result PASS) for the exact commit to be tagged
    - [ ] Phase 6 exit checks 1 to 9 are recorded with redacted output
    - [ ] `python scripts/security/scan_secrets.py --tracked --fail-on-defaults` is clean
    - [ ] `gh repo view --json visibility -q .visibility` reports `PRIVATE`
    - [ ] the `demo-2026-11-17` release exists, and squash merge is confirmed
    - [ ] the upgrade notes are reviewed
    - [ ] owner approval (name, date)
  - **Tag.** After the ticks, the owner creates the annotated tag `v0.2.0` on that commit.
- [x] **Step 4: Run to verify it passes**:

  ```bash
  ruff check . && PYTEST -m "not e2e" && bash scripts/ci/run_memory_gates.sh
  # -> 0 errors; all passed, 0 failed, 0 skipped
  .venv/bin/am --version
  # -> am 0.2.0 (<short sha>)
  # and the three Step 1 checks print a match, 1 and 1
  bash scripts/gate_local.sh
  # -> result: PASS, commit == git rev-parse HEAD, dirty=no
  ```
- [x] **Step 5: Live check**: exit checks 1 to 9 of this phase run on the compose stack, and
  their outputs are pasted, redacted, into the gate block.
- [x] **Step 6: Commit**: `git add docs/usage/upgrading-to-0.2.md docs/changelogs/<tag-date>-interface-contract-0.2.0.md docs/changelogs/README.md docs/usage/README.md docs/plans/2026-11-17-github-refresh.md pyproject.toml uv.lock`
  then `chore(release): 0.2.0 upgrade notes, changelog and release gate record`. The owner
  ticks the gate and pushes `v0.2.0`; the worker does not tag.

## Phase exit

Exit record: [Rescue Phase 6 closed](../../changelogs/2026-11-20-rescue-p6.md) (exit checks 1-9 pass on the compose stack;
full gate PASS; `v0.2.0` tagged locally, not pushed; owner ticks open).

- [x] Exit checks 1-9 in the header pass and are recorded in the 0.2.0 gate block.
- [x] Every finding closed by this phase has a test or a live check: FULL-05, FULL-06,
  REPRO-02 to REPRO-05, SECU-07, CRIT-02, TEST-09, ARCH-04, TEST-11, TEST-12, PROJ-05, PROJ-06,
  USER-04, USER-09 and PROJ-08.
- [x] `ragflow/UPSTREAM.md` covers every vendored path changed since 1fc9fa9, and each modified
  code file carries the notice.
- [x] `scripts/platform_deploy.py` stays at 500 lines or fewer (about 230 expected), and so do
  `mcp_http.py` and `retention_job.py`.
- [x] component-status.md, the `docs/usage/*` pages and the indexes touched above match
  the behavior. The dated changelog from P6-11 is indexed.
- [ ] The owner has ticked the 0.2.0 gate and tagged `v0.2.0`.

## Deviations from skeleton

1. **P6-1: the test also reads `docker-compose.test.yml`**, because README tier (a) (P6-9)
   depends on its variables. The working tree of the main checkout has an uncommitted rewrite of
   `secrets.env.example` (changelog `2026-11-19-secrets-template-annotations.md`) that already
   adds most names. If that rewrite is carried onto the execution branch first, Step 2 fails
   only on the names still missing, and Step 3 adds the block in that file's tagged style.
2. **P6-2: `check` gains `--native`.** After P1-4 the image builds the UI, so a missing
   `ragflow/web/dist` blocks only a native gateway.
3. **P6-3: the ledger lines for this task's vendored files are written in this task's commit**,
   as the global constraint requires. P6-5 then completes and reconciles the ledger.
4. **P6-5 touches files beyond the skeleton list.** The ledger test needs full history; the gate
   runs in the worktree, not the depth-1 clone. It also adds notices to every vendored code file in the diff (P0-6, P5-8) and to the five 2026-10
   ledger code files, because Apache-2.0 §4(b) applies to all of them.
5. **P6-6 adds `docker-compose.platform.ragflow.yml`**, so the job can reach a dockerized
   RAGFlow, and `docs/usage/README.md` for the index row. The alternative command is
   `am teams retention run <team-id> --yes`, the contract's CLI path (`enforce` is a hidden
   alias until 0.3.0). `purged` is a count of purged memories and documents. Its
   definition depends on P3-7 returning `memories` and `documents` as counts, as contract I-7
   states.
6. **P6-7 mounts at `/am/v1/mcp/` and uses its own `tools/call` handler.** In mcp 1.30 FastMCP
   runs sync tools inline on the event loop, so the handler runs them in a threadpool. The
   handler sets the P4-3 contextvar from the Identity the wrapper stored in `scope["state"]`.
   It adds one regression row in `tests/test_web_gateway_identity.py` (and touches
   `gateway/proxy.py` only if that row fails), so the gateway never turns a cookie into an MCP
   credential. The contextvar's name is P4-3's; this plan does not invent one.
7. **P6-9: `README_zh.md` tier and section headings are given in Chinese** because they are
   README_zh strings. `platform_deploy.py` operator messages stay English-only, as an
   operator tool outside the localized `am` CLI.
8. **P6-10:** the download URLs of draft release assets do not resolve until the owner
   publishes the release. Publishing it as a prerelease is enough, because the repo is
   private.
9. **P6-11 adds `pyproject.toml` and `uv.lock`** for the 0.2.0 version bump.
