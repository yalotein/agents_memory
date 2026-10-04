#!/usr/bin/env python3
"""Runner — real-user, real-scenario acceptance gate (wave 1: developer).

Discovers every ``scripts/ci/realuser/scenario_*.py`` module (wave 1 ships only
``scenario_developer``; the fixed order developer -> office -> pharma -> team
keeps later waves deterministic) and runs each live against the real stack:
real Postgres, real RAGFlow (live index), real :8009 HTTP service, identities
minted only via the documented bootstrap. SKIP semantics mirror
gate_team_corpus: a missing AGENTS_MEMORY_DSN / RAGFLOW_API_KEY (or an
unreachable store) prints one SKIP line and exits 0; any FAIL or nonzero
residue exits 1.

Run:
  source scripts/secrets.sh
  export RAGFLOW_API_KEY=$(psql ... api_token ...)
  .venv/bin/python scripts/ci/gate_real_user_scenarios.py   # or any python with the deps

AM_GATE_NARRATIVE=heuristic|llm|either (default either) pins which recall
``why`` path the checks accept; see scripts/ci/realuser/narrative.py. The runner
prints one ``narrative path:`` line. ``AM_GATE_ONLY=developer,pharma`` runs a
subset of scenarios (debug aid; the full gate runs all four).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AGENT_LOG = Path("/tmp/ru_agent.log")

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

GATE = "gate_real_user_scenarios"
SCENARIO_ORDER = ("developer", "office", "pharma", "team")


def _wait_ready(server: subprocess.Popen, http, timeout: float = 30.0) -> tuple[bool, str]:
    """Readiness = POST /teams without auth returns 401."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if server.poll() is not None:
            return False, f"server exited early rc={server.returncode} (see {AGENT_LOG})"
        try:
            status, _ = http("POST", "/teams", {})
        except Exception:  # connection refused while uvicorn boots
            status = None
        if status == 401:
            return True, ""
        time.sleep(0.3)
    return False, f"no 401 from POST /teams within {timeout:.0f}s (see {AGENT_LOG})"


def main() -> int:
    import sqlalchemy as sa

    from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
    from scripts.ci.realuser import harness as H
    from scripts.ci.realuser import narrative as N

    try:
        mode = N.mode_from_env()
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1

    verdict, detail = H.preflight()
    if verdict != "ok":
        print(f"{verdict.upper()}: {detail}")
        return 0 if verdict == "skip" else 1
    try:
        path, line = N.apply_mode(mode, os.environ)  # children inherit the pinned env
        print(line)
    except RuntimeError as exc:
        print(f"FAIL: {exc}")
        return 1

    engine = sa.create_engine(to_sqlalchemy_url(os.environ[APP_DSN_ENV]))
    ctx = H.Ctx(nonce=uuid.uuid4().hex[:8], engine=engine, narrative=mode, narrative_path=path)
    print(f"{GATE}: nonce={ctx.nonce}")

    server: subprocess.Popen | None = None
    ran: list[str] = []
    aborted = False
    try:
        with open(AGENT_LOG, "w") as log:
            server = subprocess.Popen(
                [str(H.PY), "-m", "extensions.custom_services.langchain_agent"],
                cwd=REPO,
                env=os.environ,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        ready, detail = _wait_ready(server, H.http)
        H.check(ctx, "infra: :8009 service readiness (POST /teams -> 401)", ready, detail)

        only = {n for n in os.environ.get("AM_GATE_ONLY", "").split(",") if n}
        for name in SCENARIO_ORDER:
            if only and name not in only:
                continue
            spec = importlib.util.find_spec(f"scripts.ci.realuser.scenario_{name}")
            if spec is None:
                continue  # wave 2 scenario not present yet — discovery stays tolerant
            ran.append(name)
            importlib.import_module(f"scripts.ci.realuser.scenario_{name}").run(ctx)
    except SystemExit:
        aborted = True  # a FAIL already recorded; the finally below still sweeps
    except Exception as exc:  # unexpected scenario crash -> recorded FAIL, never a traceback
        aborted = True
        ctx.checks.append(
            {
                "check": "scenario run (unexpected exception)",
                "ok": False,
                "detail": f"{type(exc).__name__}: {exc}",
            }
        )
        print(f"FAIL  scenario run — {type(exc).__name__}: {exc}")
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=10)
        try:
            H.final_cleanup(ctx)
        except Exception as exc:  # cleanup failure is itself a FAIL, never a traceback
            ctx.checks.append(
                {"check": "final_cleanup", "ok": False, "detail": f"{type(exc).__name__}: {exc}"}
            )
            print(f"FAIL  final_cleanup — {type(exc).__name__}: {exc}")
        residue_ok = H.residue_report(ctx)
        engine.dispose()

    bad = [c for c in ctx.checks if not c["ok"]]
    status = "failed" if (bad or not residue_ok or aborted) else "passed"
    report = {
        "gate": GATE,
        "status": status,
        "scenarios": ran,
        "passed": len(ctx.checks) - len(bad),
        "total": len(ctx.checks),
        "checks": ctx.checks,
    }
    print("GATE REPORT: " + json.dumps(report, sort_keys=True))
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
