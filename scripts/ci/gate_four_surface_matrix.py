"""Live lead gate — four-surface matrix for team shared memory (M4).

Surfaces: API (live HTTP /provision-key), MCP (real stdio via the CI smoke),
CLI (teams verbs + --team keyring), Skill (two-key pattern documented; the
pattern itself is what legs 1-3 exercise).

What this gate proves (live): the HTTP front door on :8009 mints a team key
for a member (200, sk_am_) and rejects a non-member / unknown team with the
closed 404 "team not found" shape (T2) and a team-key identity with 403; the
HTTP-minted key works against the wedge end to end. The MCP surface is the
real `scripts/ci/smoke_live_stdio.py` two-key pass over genuine stdio (team
round-trip, personal-session isolation, removed-member NOT_FOUND envelope,
zero residue). The CLI surface proves `am teams list`, `am remember --team`,
and `am recall --cross-scope --team` through the keyring, with a personal key
never seeing the team note. The Skill surface proves the two-key pattern is
documented in SKILL.md. A green run leaves ZERO residue in the store (the
smoke additionally cleans its own RAGFlow dataset) and the residue line below
proves it.

Run it (from anywhere — the gate derives the repo root from its own path):

    source scripts/secrets.sh
    .venv/bin/python scripts/ci/gate_four_surface_matrix.py

Requirements: AGENTS_MEMORY_DSN (local admin DML seam for seeding/cleanup and
the MCP leg's two-key section) and RAGFLOW_API_KEY (the smoke's two-key
section is forced live and the dataset cleanup needs it), plus reachable
loopback services: RAGFlow at RAGFLOW_BASE_URL (default
http://127.0.0.1:9380) and a free :8009 for the API leg (the gate launches
`python -m extensions.custom_services.langchain_agent` itself). When any
requirement is missing the gate prints one `SKIP: <reason>` line and exits 0
— CI without the live stack stays green. A failed check exits 1.

Output: one `[PASS]`/`[FAIL]` line per check, a `<name> RESIDUE: {json}` line
(either way), a human summary, and a final `GATE REPORT: {json}` line with the
full per-check results (machine-readable).

Cleanup contract (FK-safe, post-0006): projections (memories,
claim_provenance, claim_content orphans, findings/ruled_out/sources,
investigation_events) are wiped first, then api_keys, then the team glue —
memberships (whose DELETE fires the 0006 audit trigger, writing NEW
membership_events backstop rows) BEFORE the membership_events sweep, then
team_invites/team_policies (to_regclass-guarded, so the gate runs whether or
not 0007/0008 are applied), and teams last. The memberships->events->teams
ordering is load-bearing: sweeping events before the memberships delete would
leave the trigger's fresh rows behind.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import sqlalchemy as sa

GATE = "gate_four_surface_matrix"
# scripts/ci/<this file> -> repo root is three parents up. No hardcoded paths.
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
from scripts.ci.ragflow_live_preflight import dataset_list_error

PY = sys.executable
RF_BASE = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
RF_KEY = os.environ.get("RAGFLOW_API_KEY", "")
AGENT_URL = os.environ.get("AGENTS_MEMORY_AGENT_URL", "http://127.0.0.1:8009")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def cli(*args: str, env_extra: dict | None = None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run([PY, "-m", "extensions.memory.cli", *args, "--json"],
                       capture_output=True, text=True, cwd=REPO, env=env,
                       check=False)
    for stream in (p.stdout, p.stderr):
        try:
            return p.returncode, json.loads(stream)
        except Exception:
            print(f"[gate] stream not JSON: {stream[:120]!r}", file=sys.stderr)
            continue
    return p.returncode, (p.stdout + p.stderr).strip()


def _skip_reason() -> str | None:
    """Why the gate must skip today, or None when the live stack is usable."""
    raw = os.environ.get(APP_DSN_ENV, "")
    if not raw:
        return f"{APP_DSN_ENV} is not set (source scripts/secrets.sh first)"
    engine = None
    try:
        engine = sa.create_engine(to_sqlalchemy_url(raw),
                                  connect_args={"connect_timeout": 5})
        with engine.connect() as conn:
            # The 0005 team tables are the load-bearing schema.
            conn.execute(sa.text("SELECT 1 FROM agents_memory.teams WHERE false"))
    except Exception as exc:  # store down, or schema not migrated
        return f"store unreachable or teams schema missing ({type(exc).__name__})"
    finally:
        if engine is not None:
            engine.dispose()
    if not RF_KEY:
        return "RAGFLOW_API_KEY is not exported; the stdio two-key leg needs it"
    try:
        response = httpx.get(
            f"{RF_BASE}/api/v1/datasets",
            headers={"Authorization": f"Bearer {RF_KEY}"},
            params={"page": 1, "page_size": 1},
            timeout=10,
        )
    except Exception as exc:
        return f"RAGFlow unreachable ({type(exc).__name__})"
    if error := dataset_list_error(response):
        return f"RAGFlow dataset-list preflight failed: {error}"
    return None


def _wipe_team_glue(conn: sa.Connection, tenant: str) -> None:
    """FK-safe sweep of the team glue tables, inside the caller's transaction.

    memberships first (its DELETE fires the 0006 audit trigger, writing NEW
    membership_events backstop rows), then the events sweep, then the
    existence-tolerant 0007/0008 tables; teams (the cascade parent) is deleted
    by the caller AFTER this helper.
    """
    conn.execute(sa.text("DELETE FROM agents_memory.memberships WHERE tenant = :t"),
                 {"t": tenant})
    for table in ("membership_events", "team_invites", "team_policies"):
        present = conn.execute(
            sa.text("SELECT to_regclass(:name) IS NOT NULL"),
            {"name": f"agents_memory.{table}"}).scalar_one()
        if present:
            conn.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"),
                {"t": tenant})


skip = _skip_reason()
if skip is not None:
    print(f"SKIP: {skip}")
    sys.exit(0)

DSN = os.environ[APP_DSN_ENV]
engine = sa.create_engine(to_sqlalchemy_url(DSN))
a = f"m4-a-{uuid.uuid4().hex[:8]}"
x = f"m4-x-{uuid.uuid4().hex[:8]}"
demo = f"m4-demo-{uuid.uuid4().hex[:8]}"
token = f"m4gate{uuid.uuid4().hex[:10]}"
team_id = None
personal_a = personal_x = demo_key = team_a = None
agent_proc = None
created_datasets: list[str] = []
fd, keyring_path = tempfile.mkstemp(prefix="m4_gate_keyring_", suffix=".json")
os.close(fd)
fd, agent_log = tempfile.mkstemp(prefix="m4_agent_", suffix=".log")
os.close(fd)

try:
    # -- seed: team + keys ---------------------------------------------------
    _, out = cli("teams", "create", "--local", "--name", "M4 Gate", "--created-by", a)
    team_id = out["team"]
    _, out = cli("keys", "mint", "--local", "--identity", a, "--team", team_id)
    team_a = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", a)
    personal_a = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", x)
    personal_x = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", demo)
    demo_key = out["api_key"]

    # -- 1) API leg: live HTTP service on :8009 ------------------------------
    with open(agent_log, "w") as logf:
        agent_proc = subprocess.Popen(
            [PY, "-m", "extensions.custom_services.langchain_agent"],
            cwd=REPO, env=dict(os.environ),
            stdout=logf, stderr=subprocess.STDOUT)
    healthy = False
    last_err: Exception | None = None
    for _ in range(60):
        try:
            if httpx.get(f"{AGENT_URL}/health", timeout=2).status_code == 200:
                healthy = True
                break
        except Exception as e:  # service may not be up yet
            last_err = e
        time.sleep(1)
    if not healthy and last_err is not None:
        print(f"[gate] /health never came up: {last_err!r}", file=sys.stderr)
    check("API service live on :8009 (/health)", healthy)
    if healthy:
        r = httpx.post(f"{AGENT_URL}/provision-key",
                       json={"team": team_id, "label": "m4-gate"},
                       headers={"Authorization": f"Bearer {personal_a}"}, timeout=15)
        body = r.json()
        check("API: member mints team key via /provision-key (200, sk_am_)",
              r.status_code == 200 and str(body.get("api_key", "")).startswith("sk_am_"),
              f"{r.status_code}")
        http_team_key = body.get("api_key")
        r = httpx.post(f"{AGENT_URL}/provision-key", json={"team": team_id},
                       headers={"Authorization": f"Bearer {personal_x}"}, timeout=15)
        check("API: non-member mint -> 404 'team not found'",
              r.status_code == 404 and r.json().get("detail") == "team not found",
              f"{r.status_code} {r.text[:80]}")
        r = httpx.post(f"{AGENT_URL}/provision-key",
                       json={"team": "team_" + "0" * 32},
                       headers={"Authorization": f"Bearer {personal_a}"}, timeout=15)
        check("API: unknown team -> same 404 shape (T2)",
              r.status_code == 404 and r.json().get("detail") == "team not found")
        r = httpx.post(f"{AGENT_URL}/provision-key", json={},
                       headers={"Authorization": f"Bearer {team_a}"}, timeout=15)
        check("API: team key at the HTTP front door -> 403", r.status_code == 403,
              f"{r.status_code}")
        # the HTTP-minted team key must work against the wedge end-to-end
        if http_team_key:
            from extensions.memory.ragflow_index import RagflowIndex
            from extensions.memory.repo import MemoryRepo
            from extensions.memory.server import build_server
            index = RagflowIndex.from_env()
            repo = MemoryRepo.from_env(index=index)
            mcp = build_server(repo=repo, index=index)
            tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
            mem = tools["remember"](f"{token} http-minted team key note",
                                    api_key=http_team_key)
            rec = tools["recall"](cross_scope=True, api_key=team_a)
            check("API-minted team key writes+reads the team scope",
                  bool(mem.get("memory_id")) and token in json.dumps(rec))
            created = httpx.get(f"{RF_BASE}/api/v1/datasets",
                                headers={"Authorization": f"Bearer {RF_KEY}"},
                                params={"name": f"agent-memory::{team_id}"},
                                timeout=30).json()
            created_datasets.extend(d["id"] for d in created.get("data") or [])

    # -- 2) MCP leg: real stdio two-key smoke --------------------------------
    env = dict(os.environ)
    env["AGENTS_MEMORY_DEMO_KEY"] = demo_key
    env["SMOKE_LIVE_CORPUS"] = "1"
    p = subprocess.run([PY, str(REPO / "scripts/ci/smoke_live_stdio.py")],
                       capture_output=True, text=True, cwd=REPO, env=env,
                       check=False)
    check("MCP stdio: two-key smoke exits 0", p.returncode == 0,
          (p.stdout + p.stderr)[-200:] if p.returncode else "")
    # The smoke prints progress lines, then one final JSON report.
    smoke = {}
    lines = p.stdout.splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip() == "{":
            try:
                smoke = json.loads("\n".join(lines[i:]))
                break
            except Exception:
                print(f"[gate] trailing block from line {i} is not JSON", file=sys.stderr)
                continue
    two_key = smoke.get("two_key") or {}
    team_s = two_key.get("team_session") or {}
    pers_s = (two_key.get("personal_session") or {}).get("recall") or {}
    rem_s = two_key.get("removed_member_session") or {}
    check("MCP stdio: team round-trip (remember/recall + investigation finding)",
          two_key.get("status") == "passed"
          and (team_s.get("recall") or {}).get("remembered_found") is True
          and (team_s.get("recall_investigation") or {}).get("finding_found") is True,
          json.dumps(two_key)[:200])
    check("MCP stdio: personal session never sees the team memory",
          pers_s.get("team_memory_visible") is False, json.dumps(pers_s)[:120])
    check("MCP stdio: removed member -> closed NOT_FOUND envelope",
          (rem_s.get("not_found_envelope") or {}).get("code") == "NOT_FOUND",
          json.dumps(rem_s)[:160])
    residue = None
    for ln in (p.stdout + p.stderr).splitlines():
        if ln.startswith("TWO-KEY RESIDUE: "):
            residue = json.loads(ln[len("TWO-KEY RESIDUE: "):])
    check("MCP stdio: two-key residue zero",
          residue is not None
          and all(v == 0 for k, v in residue.items() if isinstance(v, int))
          and "deleted" in str(residue.get("ragflow_dataset", "")),
          json.dumps(residue)[:200] if residue else "no residue line")

    # -- 3) CLI leg: teams verbs + --team keyring ----------------------------
    _, out = cli("teams", "list", "--local")
    check("CLI: am teams list shows the team", team_id in json.dumps(out))
    with open(keyring_path, "w") as f:
        json.dump({team_id: team_a}, f)
    _, out = cli("remember", f"{token} cli team note", "--team", team_id,
                 env_extra={"AGENTS_MEMORY_TEAM_KEYRING": keyring_path})
    check("CLI: am remember --team writes team scope", bool(out.get("memory_id")),
          str(out)[:120])
    _, out = cli("recall", "--cross-scope", "--team", team_id,
                 env_extra={"AGENTS_MEMORY_TEAM_KEYRING": keyring_path})
    check("CLI: am recall --cross-scope --team reads it back", token in json.dumps(out))
    _, out = cli("recall", "--cross-scope",
                 env_extra={"AGENTS_MEMORY_API_KEY": personal_a})
    check("CLI: personal key never sees team note", token not in json.dumps(out))

    # -- 4) Skill leg: two-key pattern documented ----------------------------
    with open(REPO / "extensions/claude-code-skills/memory/SKILL.md") as f:
        skill = f.read()
    check("Skill: SKILL.md documents the two-key pattern (keyring + list_my_teams)",
          "AGENTS_MEMORY_TEAM_KEYRING" in skill and "list_my_teams" in skill
          and "two-key" in skill.lower())

finally:
    if agent_proc is not None:
        agent_proc.send_signal(signal.SIGTERM)
        try:
            agent_proc.wait(timeout=8)
        except Exception:
            agent_proc.kill()
    for path in (keyring_path, agent_log):
        if os.path.exists(path):
            os.unlink(path)
    with engine.begin() as c:
        tenants = [t for t in (team_id, a, x, demo) if t]
        c.execute(sa.text(
            "DELETE FROM agents_memory.memories WHERE tenant = ANY(:t)"),
            {"t": tenants})
        c.execute(sa.text(
            "DELETE FROM agents_memory.claim_provenance WHERE tenant = ANY(:t)"),
            {"t": tenants})
        c.execute(sa.text(
            "DELETE FROM agents_memory.claim_content WHERE NOT EXISTS ("
            "SELECT 1 FROM agents_memory.claim_provenance p "
            "WHERE p.content_id = claim_content.id) AND NOT EXISTS ("
            "SELECT 1 FROM agents_memory.memories m "
            "WHERE m.content_id = claim_content.id)"))
        for t in ("findings", "ruled_out", "sources", "investigation_events"):
            c.execute(sa.text(f"DELETE FROM agents_memory.{t} WHERE tenant = ANY(:tt)"),
                      {"tt": tenants})
        c.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE sub = ANY(:u)"),
                  {"u": [a, x, demo]})
        if team_id:
            # memberships -> membership_events -> (invites/policies) -> teams;
            # see _wipe_team_glue for why the ordering is load-bearing.
            _wipe_team_glue(c, team_id)
            c.execute(sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                      {"t": team_id})
    if RF_KEY:
        for name in (f"agent-memory::{team_id}", f"agent-memory::{a}",
                     f"agent-memory::{x}", f"agent-memory::{demo}"):
            ds = httpx.get(f"{RF_BASE}/api/v1/datasets",
                           headers={"Authorization": f"Bearer {RF_KEY}"},
                           params={"name": name}, timeout=30).json()
            ids = [d["id"] for d in ds.get("data") or []]
            if ids:
                httpx.request("DELETE", f"{RF_BASE}/api/v1/datasets",
                              headers={"Authorization": f"Bearer {RF_KEY}",
                                       "Content-Type": "application/json"},
                              json={"ids": ids}, timeout=30)
    with engine.connect() as c:
        n = c.execute(sa.text(
            "SELECT count(*) FROM agents_memory.teams WHERE tenant = :t"),
            {"t": team_id or ""}).scalar_one()
        k = c.execute(sa.text(
            "SELECT count(*) FROM agents_memory.api_keys WHERE sub = ANY(:u)"),
            {"u": [a, x, demo]}).scalar_one()
        e = 0
        if c.execute(sa.text(
                "SELECT to_regclass('agents_memory.membership_events') IS NOT NULL")
        ).scalar_one():
            e = c.execute(sa.text(
                "SELECT count(*) FROM agents_memory.membership_events "
                "WHERE tenant = :t"),
                {"t": team_id or ""}).scalar_one()
    residue = {"teams": n, "keys": k, "membership_events": e}
    print(f"{GATE} RESIDUE: " + json.dumps(residue, sort_keys=True))
    check("cleanup residue = 0 (db)", n == 0 and k == 0 and e == 0,
          f"teams={n} keys={k} events={e}")

bad = [r for r in results if not r[1]]
print(f"\n{GATE}: {len(results) - len(bad)}/{len(results)} passed")
print("GATE REPORT: " + json.dumps({
    "gate": GATE,
    "status": "failed" if bad else "passed",
    "passed": len(results) - len(bad),
    "total": len(results),
    "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
}, sort_keys=True))
sys.exit(1 if bad else 0)
