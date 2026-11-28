#!/usr/bin/env bash
# The local release gate (owner decision 4: no hosted CI). Runs every step even
# after an earlier one fails, logs each step, and ends stdout with a summary
# block that release changelogs paste verbatim.
#
# Usage: bash scripts/gate_local.sh [--fast] [--no-db] [--only STEP]
#   --fast     skip the image step
#   --no-db    skip the DB steps (memory-gates, platform-db, e2e, restore, ad-contract)
#   --only S   run one step: ruff lock secrets collect unit memory-gates platform-db e2e restore ad-contract coverage js image
# Env: PY (default $repo_root/.venv/bin/python), COV_FLOOR (DB-free unit floor, default 56),
#      COV_COMBINED_FLOOR (unit + DB steps combined, default 87),
#      C (container runtime; default `container` on PATH, else `docker`, else Apple Container's
#      install path), GATE_PG_PORT (default 55433; the restore drill, then ad-contract, use the next port),
#      GATE_AD_ROOT (an agents_debate checkout with its .venv; default ../agents_debate;
#      `none` opts a host with no checkout out of ad-contract, a visible SKIP that does not block).
# A step skipped for a missing setting ("SKIPPED: <key>") is not a pass: the result is INCOMPLETE.
# DB steps use the caller's exported QA env when AGENTS_MEMORY_TEST_QA_DSN is
# set; otherwise they start a throwaway Postgres container, removed on exit.
# Pre-push: `git config core.hooksPath scripts/hooks` runs the --fast gate before each push.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$here/.." && pwd)"
cd "$repo_root" || exit 1

STEPS="ruff lock secrets collect unit memory-gates platform-db e2e restore ad-contract coverage js image"
# coverage reports the data the unit and DB steps wrote, so it needs the DB steps.
DB_STEPS="memory-gates platform-db e2e coverage"
# restore and ad-contract start their own throwaway Postgres, so --no-db skips them without the gate's DB.
NODB_STEPS="$DB_STEPS restore ad-contract"

usage() { echo "usage: scripts/gate_local.sh [--fast] [--no-db] [--only STEP]" >&2; exit 2; }
has() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }

fast=0 nodb=0 only=""
while [ $# -gt 0 ]; do
    case "$1" in
        --fast) fast=1 ;;
        --no-db) nodb=1 ;;
        --only) [ $# -ge 2 ] && has "$2" "$STEPS" || usage; only=$2; shift ;;
        *) usage ;;
    esac
    shift
done

if [ -n "$only" ]; then mode="only:$only"
elif [ $fast = 1 ] && [ $nodb = 1 ]; then mode="fast,no-db"
elif [ $fast = 1 ]; then mode="fast"
elif [ $nodb = 1 ]; then mode="no-db"
else mode="full"; fi

PY=${PY:-$repo_root/.venv/bin/python}
COV_FLOOR=${COV_FLOOR:-56}  # measured DB-free unit TOTAL 58.18% on 2026-11-21 (P13 exit; 0.3.0 tenant/RLS code is DB-tested), minus 2
COV_COMBINED_FLOOR=${COV_COMBINED_FLOOR:-87}  # measured unit+DB TOTAL 89.98% on 2026-11-21 (R8, QA slot 1), minus 2
AD_ROOT=${GATE_AD_ROOT:-$repo_root/../agents_debate}
export PATH="$(dirname "$PY"):$PATH"  # run_memory_gates.sh calls bare `python`
# run, exec, stop and rm take the same flags in Apple Container and Docker.
C=${C:-$(command -v container || command -v docker || echo "$HOME/.codex/apple-container/Payload/bin/container")}

commit=$(git rev-parse HEAD 2>/dev/null) || commit=none
dirty=no
[ "$commit" != none ] && [ -n "$(git status --porcelain 2>/dev/null)" ] && dirty=yes
short=none; [ "$commit" != none ] && short=${commit:0:12}
logdir="${TMPDIR:-/tmp}"; logdir="${logdir%/}/gate_local.$short"
mkdir -p "$logdir" || exit 1
# unit starts this data file; the DB steps append to it (PYTEST_ADDOPTS reaches run_memory_gates.sh).
cov_data="$logdir/coverage.data"
cov_append=(COVERAGE_FILE="$cov_data" PYTEST_ADDOPTS="--cov=agents_memory --cov-append --cov-report=")

# Results live in res_<step> / det_<step> (bash 3.2 has no associative arrays).
key() { echo "${1//-/_}"; }
set_res() { printf -v "res_$(key "$1")" '%s' "$2"; printf -v "det_$(key "$1")" '%s' "$3"; }

# Pytest-style steps report the log's last line on PASS; every step does on FAIL.
LASTLINE_STEPS="unit memory-gates platform-db e2e restore ad-contract coverage js"
run() {
    local step=$1; shift
    local log="$logdir/$step.log" last
    echo "==> $step"
    # pytest-cov can print its coverage FAIL line yet exit 0; that is a failed step too.
    if "$@" 2>&1 | tee "$log" && ! grep -q "^FAIL Required test coverage" "$log"; then
        last=""; has "$step" "$LASTLINE_STEPS" && last=$(tail -n 1 "$log")
        set_res "$step" PASS "$last"
    else
        set_res "$step" FAIL "$(tail -n 1 "$log")"
    fi
}

skip_reason() {
    if [ -n "$only" ] && [ "$1" != "$only" ]; then echo "--only"
    elif [ $fast = 1 ] && [ "$1" = image ]; then echo "--fast"
    elif [ $nodb = 1 ] && has "$1" "$NODB_STEPS"; then echo "--no-db"
    # A host with an external QA DSN may have no container runtime; the summary says the drill did not run.
    elif [ "$1" = restore ] && { ! command -v "$C" >/dev/null 2>&1 || ! command -v psql >/dev/null 2>&1; }; then
        echo "restore drill needs container or docker plus psql (C=$C)"
    elif [ "$1" = ad-contract ] && [ "$AD_ROOT" = none ]; then
        echo "GATE_AD_ROOT=none (this host opted out of agents_debate's contract test)"
    elif [ "$1" = ad-contract ] && { [ ! -f "$AD_ROOT/scripts/gate_contract.sh" ] || [ ! -x "$AD_ROOT/.venv/bin/python" ]; }; then
        echo "SKIPPED: GATE_AD_ROOT (no agents_debate checkout with scripts/gate_contract.sh and a .venv at $AD_ROOT; set GATE_AD_ROOT, or GATE_AD_ROOT=none to opt out)"
    elif [ "$1" = ad-contract ] && ! command -v "$C" >/dev/null 2>&1; then
        echo "SKIPPED: C (the contract test needs container or docker; C=$C)"
    fi
}

# The agents_debate commit the contract test ran from, for the ad-contract detail line.
ad_commit() {
    local c d=no
    c=$(git -C "$AD_ROOT" rev-parse --short=12 HEAD 2>/dev/null) || { echo "agents_debate commit unknown"; return; }
    [ -n "$(git -C "$AD_ROOT" status --porcelain 2>/dev/null)" ] && d=yes
    echo "agents_debate $c dirty=$d"
}

db_state=""  # "" = not tried, ok, or the failure detail
gate_pg=""
cleanup_pg() { [ -n "$gate_pg" ] && { "$C" stop "$gate_pg"; "$C" rm "$gate_pg"; } >/dev/null 2>&1; }
setup_db() {
    # The provision tests (tests/test_provision_postgres.py) need the owner DSN.
    export AGENTS_MEMORY_TEST_OWNER_DSN=${AGENTS_MEMORY_TEST_OWNER_DSN:-${SUPERUSER_DSN:-}}
    [ -n "${AGENTS_MEMORY_TEST_QA_DSN:-}" ] && { db_state=ok; return; }
    if ! command -v "$C" >/dev/null 2>&1 || ! command -v psql >/dev/null 2>&1; then
        db_state="no QA Postgres (set AGENTS_MEMORY_TEST_QA_DSN or install container or docker + psql; or pass --no-db)"
        return
    fi
    local port=${GATE_PG_PORT:-55433} i
    "$C" system start >/dev/null 2>&1
    gate_pg="am-gate-pg-$$"
    trap cleanup_pg EXIT
    if ! "$C" run -d --name "$gate_pg" -e POSTGRES_USER=gate_su -e POSTGRES_PASSWORD=gate_su_pw \
        -e POSTGRES_DB=agents_memory_qa -p "127.0.0.1:$port:5432" postgres:16 >/dev/null; then
        db_state="could not start $gate_pg"; return
    fi
    # Throwaway values only; never real secrets.
    export PGHOST=127.0.0.1 PGPORT=$port AM_MIGRATE_PW=gate_am_migrate_pw AM_APP_PW=gate_am_app_pw AM_MAINT_PW=gate_am_maint_pw
    export SUPERUSER_DSN="postgresql://gate_su:gate_su_pw@127.0.0.1:$port/agents_memory_qa"
    export AGENTS_MEMORY_MIGRATE_DSN="postgresql://am_migrate:gate_am_migrate_pw@127.0.0.1:$port/agents_memory_qa"
    export AGENTS_MEMORY_DSN="postgresql://am_app:gate_am_app_pw@127.0.0.1:$port/agents_memory_qa"
    # The maintenance jobs (retention, index outbox, tenant moves) run as am_maint, as deployed.
    export AGENTS_MEMORY_MAINT_DSN="postgresql://am_maint:gate_am_maint_pw@127.0.0.1:$port/agents_memory_qa"
    export AGENTS_MEMORY_TEST_QA_DSN=$AGENTS_MEMORY_DSN AGENTS_MEMORY_TEST_OWNER_DSN=$SUPERUSER_DSN
    # Probe over TCP from the host: the image's init-time server is socket-only.
    for i in $(seq 60); do
        psql "$SUPERUSER_DSN" -qtAc 'select 1' >/dev/null 2>&1 && break
        sleep 1
    done
    if ! psql "$SUPERUSER_DSN" -qtAc 'select 1' >/dev/null 2>&1; then
        # The container's own log names the cause (a full disk, a bad flag); the summary line cannot.
        echo "$gate_pg log tail:"
        "$C" logs "$gate_pg" 2>&1 | tail -n 20
        db_state="$gate_pg not ready after 60 s (its log tail is above)"
        return
    fi
    # Provision + migrate up front so --only platform-db / e2e work on a fresh DB.
    if ! { AM_PG_OWNER_DSN="$SUPERUSER_DSN" AM_APP_PASSWORD="$AM_APP_PW" AM_MIGRATE_PASSWORD="$AM_MIGRATE_PW" \
            AM_MAINT_PASSWORD="$AM_MAINT_PW" "$PY" -m agents_memory.memory.provision --database agents_memory_qa &&
           # Test-only, as run_memory_gates.sh: owner fixtures SET LOCAL ROLE am_app.
           psql "$SUPERUSER_DSN" -qc 'GRANT am_app TO am_migrate' &&
           "$PY" -m agents_memory.memory.migrate; } >"$logdir/db-setup.log" 2>&1; then
        db_state="provisioning failed (see $logdir/db-setup.log)"; return
    fi
    db_state=ok
}

# Chromium must start for the keyboard walk; without it the step fails on this line, never skips.
walk_probe='from playwright.sync_api import sync_playwright
with sync_playwright() as p: p.chromium.launch().close()'
js_check() {
    local n=0 bad=0 f
    while IFS= read -r f; do
        n=$((n + 1))
        # `node --check file.js` exits 0 on a broken ES module under Node 22+ module detection.
        node --input-type=module --check < "$f" || { echo "syntax error: $f"; bad=1; }
    done < <(find agents_memory/memory/web -name '*.js' | sort)
    echo "$n files"
    [ $bad = 0 ] || return 1
    # The keyboard walk of the Workbench (review F5): Chromium against the static app, mocked API.
    "$PY" -c "$walk_probe" >/dev/null 2>&1 || {
        echo "Playwright or its Chromium is missing: uv sync --extra dev, then $PY -m playwright install chromium"
        return 1
    }
    "$PY" -m pytest -p no:cacheprovider -q -m browser tests/test_workbench_keyboard_walk.py
}

# Lint, then the formatter's check: code is wrapped at line-length and E501 caps the rest (MCQ-11).
ruff_check() { "$PY" -m ruff check . && "$PY" -m ruff format --check .; }

# The image lock is uv.lock exported (MCQ-10): uv.lock must match pyproject.toml and the lock file
# must equal a fresh export, so the two cannot drift. Regenerate with the command in deploy/README.md.
LOCK_EXPORT="uv export --frozen --extra agent --no-dev --no-emit-project"
lock_check() {
    uv lock --check || return 1
    $LOCK_EXPORT | diff -u deploy/requirements.platform.lock - || {
        echo "deploy/requirements.platform.lock differs from uv.lock: run $LOCK_EXPORT > deploy/requirements.platform.lock"
        return 1
    }
    echo "lock matches uv.lock"
}

# Prints only TOTAL (and any failure line) so the summary shows the combined figure.
cov_check() { "$PY" -m coverage report --data-file="$cov_data" --fail-under="$COV_COMBINED_FLOOR" | tail -n 2; }

# The image's four entry modules import and both apps build with no environment.
image_smoke='import agents_memory.platform.app as p, agents_memory.platform.gateway.app as g
import agents_memory.memory.retention_job, agents_memory.memory.ragflow_tenants_cli
p.create_app(); g.create_app()'

# A rebuild moves each tag to a new image and leaves the old one dangling (0.2-0.4 GB a run; NEW-195).
# image_ids prints "tag id" per tag before the build; drop_replaced removes each id its tag left.
image_ids() { local t; for t in "$@"; do echo "$t $(docker image inspect -f '{{.Id}}' "$t" 2>/dev/null)"; done; }
drop_replaced() {
    local t old
    while read -r t old; do
        [ -z "$old" ] || [ "$old" = "$(docker image inspect -f '{{.Id}}' "$t" 2>/dev/null)" ] && continue
        # An image a container still uses cannot be removed; it stays for docker image prune.
        docker image rm "$old" >/dev/null 2>&1 && echo "removed $t's old image $old" || echo "kept $old (in use)"
    done
}

image_check() {
    local d rc
    d=$(mktemp -d) || return 1
    git clone -q --depth 1 "file://$repo_root" "$d/src" || { rm -rf "$d"; return 1; }
    (
        cd "$d/src" || exit 1
        export A2A_ALPHA_KEY=gate-dummy-alpha A2A_BETA_KEY=gate-dummy-beta A2A_GAMMA_KEY=gate-dummy-gamma \
            A2A_FLEET_PG_PASSWORD=gate-dummy-fleet AM_POSTGRES_PASSWORD=gate-dummy-pg \
            AM_APP_PASSWORD=gate-dummy-app AM_MIGRATE_PASSWORD=gate-dummy-migrate AM_MAINT_PASSWORD=gate-dummy-maint
        docker compose -f deploy/docker-compose.platform.yml config --quiet &&
        docker compose -f deploy/docker-compose.test.yml config --quiet || exit 1
        # shellcheck disable=SC2046  # one image name per line
        before=$(image_ids agents-memory-platform:gate $(docker compose -f deploy/docker-compose.test.yml config --images))
        docker build -f deploy/Dockerfile.platform -t agents-memory-platform:gate . &&
        docker run --rm --entrypoint ls agents-memory-platform:gate /app/ragflow/web/dist/index.html &&
        docker run --rm --entrypoint python agents-memory-platform:gate -c "$image_smoke" &&
        docker compose -f deploy/docker-compose.test.yml build
        rc=$?
        drop_replaced <<<"$before"
        exit $rc
    )
    rc=$?
    rm -rf "$d"
    return $rc
}

rm -f "$logdir/e2e.log"  # the summary quotes its skip reasons, so never from an earlier run
for step in $STEPS; do
    reason=$(skip_reason "$step")
    if [ -n "$reason" ]; then set_res "$step" SKIP "$reason"; continue; fi
    if has "$step" "$DB_STEPS"; then
        [ -z "$db_state" ] && setup_db
        if [ "$db_state" != ok ]; then set_res "$step" FAIL "$db_state"; continue; fi
    fi
    case "$step" in
        ruff) run ruff ruff_check ;;
        lock) run lock lock_check ;;
        secrets) run secrets "$PY" scripts/security/scan_secrets.py --tracked --fail-on-defaults ;;
        collect) run collect "$PY" -m pytest -p no:cacheprovider --collect-only -q ;;
        unit) run unit env -u AGENTS_MEMORY_TEST_QA_DSN -u AGENTS_MEMORY_TEST_OWNER_DSN -u AGENTS_MEMORY_DSN -u AGENTS_MEMORY_MIGRATE_DSN \
            -u AGENTS_MEMORY_MAINT_DSN -u AGENTS_MEMORY_REQUIRE_DB COVERAGE_FILE="$cov_data" "$PY" -m pytest -p no:cacheprovider -q -m "not e2e and not ragflow and not browser" \
            --cov=agents_memory --cov-report=term --cov-fail-under="$COV_FLOOR" ;;
        memory-gates) run memory-gates env AGENTS_MEMORY_REQUIRE_DB=1 "${cov_append[@]}" bash scripts/ci/run_memory_gates.sh ;;
        platform-db) run platform-db env AGENTS_MEMORY_REQUIRE_DB=1 "${cov_append[@]}" "$PY" -m pytest -p no:cacheprovider -q \
            -m "not e2e and not ragflow and not browser" tests agents_memory/platform agents_memory/testing ;;
        e2e) run e2e env AGENTS_MEMORY_REQUIRE_DB=1 "${cov_append[@]}" "$PY" -m pytest -p no:cacheprovider -q -rs \
            -m "e2e or ragflow" ;;
        restore) run restore env C="$C" \
            DRILL_PG_PORT=$((${GATE_PG_PORT:-55433} + 1)) PY="$PY" bash scripts/ci/restore_drill.sh ;;
        # The memory contract (design 12 section 9.9): agents_debate's own contract test against this
        # checkout, in AD's venv with none of this gate's settings. It starts its own Postgres on the
        # restore drill's port; the two run one after the other.
        ad-contract) run ad-contract env -i PATH="$PATH" HOME="${HOME:-}" LANG="${LANG:-C.UTF-8}" TMPDIR="${TMPDIR:-/tmp}" \
            C="$C" PY="$AD_ROOT/.venv/bin/python" AD_GATE_AM_ROOT="$repo_root" \
            AD_GATE_PG_PORT=$((${GATE_PG_PORT:-55433} + 1)) bash "$AD_ROOT/scripts/gate_contract.sh"
            set_res ad-contract "$res_ad_contract" "$det_ad_contract ($(ad_commit))" ;;
        coverage) run coverage cov_check ;;
        js) run js js_check ;;
        image) run image image_check ;;
    esac
done

result=PASS
echo "== gate_local summary =="
echo "commit: $commit dirty=$dirty"
echo "mode: $mode"
for step in $STEPS; do
    r_var="res_$(key "$step")"; d_var="det_$(key "$step")"
    [ "${!r_var}" = FAIL ] && result=FAIL
    case "${!r_var} ${!d_var}" in "SKIP SKIPPED: "*) [ $result = PASS ] && result=INCOMPLETE ;; esac
    echo "$step: ${!r_var}${!d_var:+ ${!d_var}}"
    # Skipped live and browser tests name their reason here, so a silent skip cannot pass for a run.
    [ "$step" = e2e ] && [ -f "$logdir/e2e.log" ] && grep '^SKIPPED' "$logdir/e2e.log" | sed 's/^/  /'
done
echo "result: $result"
echo "logs: $logdir"
echo "== end gate_local summary =="
[ $result = PASS ]
