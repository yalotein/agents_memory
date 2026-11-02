"""Live lead gate — team corpus + list_my_teams + CLI --team keyring (M3).

What this gate proves (live, against the real Postgres store + real RAGFlow):
`list_my_teams` resolves owner/member roles per membership (and nothing for an
outsider), including under a team key; the team corpus is truly shared — A's
`corpus_upload` lands in the team dataset `agent-memory::<team>`, parses to
DONE, and B finds it via `search_corpus`/`corpus_documents` under B's own team
key; foreign `dataset_id` values are rejected with the closed NOT_FOUND
envelope from both a team key (owner's personal dataset) and an outsider's
personal key (team dataset); the CLI `--team <id>` keyring selection drives
the repo verbs live (remember/recall under the selected team key, unknown
keyring entry -> NOT_FOUND envelope); and a removed member's team key dies on
the next corpus resolve with NOT_FOUND. A green run leaves ZERO residue:
every seeded row (team tables, keys, events, and the RAGFlow datasets) is
wiped in FK-safe order and the residue line below proves it.

Run it (from anywhere — the gate derives the repo root from its own path):

    source scripts/secrets.sh
    .venv/bin/python scripts/ci/gate_team_corpus.py

Requirements: AGENTS_MEMORY_DSN (local admin DML seam; the gate seeds and
cleans through the same store the CLI uses) and RAGFLOW_API_KEY (the corpus
legs run live and the dataset cleanup needs it), plus a reachable RAGFlow at
RAGFLOW_BASE_URL (default http://127.0.0.1:9380). When any requirement is
missing the gate prints one `SKIP: <reason>` line and exits 0 — CI without
the live stack stays green. A failed check exits 1.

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
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import sqlalchemy as sa

GATE = "gate_team_corpus"
# scripts/ci/<this file> -> repo root is three parents up. No hardcoded paths.
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
from scripts.ci.ragflow_live_preflight import dataset_list_error

PY = sys.executable
RF_BASE = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
RF_KEY = os.environ.get("RAGFLOW_API_KEY", "")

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
        return "RAGFLOW_API_KEY is not exported; the corpus legs cannot run live"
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
a = f"m3-a-{uuid.uuid4().hex[:8]}"
b = f"m3-b-{uuid.uuid4().hex[:8]}"
outsider = f"m3-x-{uuid.uuid4().hex[:8]}"
token = f"m3gate{uuid.uuid4().hex[:10]}"
team_id = None
team_key_a = team_key_b = personal_key_a = personal_key_b = personal_key_x = None
fd, keyring_path = tempfile.mkstemp(prefix="m3_gate_keyring_", suffix=".json")
os.close(fd)

try:
    rc, out = cli("teams", "create", "--local", "--name", "M3 Gate", "--created-by", a)
    team_id = out["team"]
    cli("teams", "add-member", team_id, "--user", b, "--created-by", a, "--local")
    _, out = cli("keys", "mint", "--local", "--identity", a, "--team", team_id)
    team_key_a = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", b, "--team", team_id)
    team_key_b = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", a)
    personal_key_a = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", b)
    personal_key_b = out["api_key"]
    _, out = cli("keys", "mint", "--local", "--identity", outsider)
    personal_key_x = out["api_key"]

    from extensions.memory.ragflow_index import RagflowIndex
    from extensions.memory.repo import MemoryRepo
    from extensions.memory.server import build_server
    index = RagflowIndex.from_env()
    repo = MemoryRepo.from_env(index=index)
    mcp = build_server(repo=repo, index=index)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}

    # 1) list_my_teams: roles per membership; outsider sees nothing
    ta = tools["list_my_teams"](api_key=personal_key_a)
    tb = tools["list_my_teams"](api_key=personal_key_b)
    tx = tools["list_my_teams"](api_key=personal_key_x)
    roles_a = {t["team_id"]: t["role"] for t in ta.get("teams", [])}
    roles_b = {t["team_id"]: t["role"] for t in tb.get("teams", [])}
    check("list_my_teams: owner/member roles, empty for outsider",
          roles_a.get(team_id) == "owner" and roles_b.get(team_id) == "member"
          and tx.get("teams") == [],
          f"a={roles_a} b={roles_b} x={tx.get('teams')}")
    tk = tools["list_my_teams"](api_key=team_key_b)
    check("list_my_teams under team key resolves underlying user",
          any(t["team_id"] == team_id for t in tk.get("teams", [])))

    # 2) team corpus: A uploads+parses under team key; B searches+lists
    content = f"{token} quinceanera protocol: the team corpus live gate payload."
    up = tools["corpus_upload"](filename=f"{token}.txt", content=content,
                                api_key=team_key_a)
    doc = (up.get("document") or {})
    doc_id = doc.get("document_id") or doc.get("id")
    team_ds = up.get("dataset_id")
    check("corpus_upload under team key -> team dataset",
          bool(doc_id) and bool(team_ds) and not up.get("degraded"),
          str(up)[:160])
    pr = tools["corpus_parse"](doc_id, api_key=team_key_a)
    run = pr.get("run")
    deadline = time.time() + 150
    while run != "DONE" and time.time() < deadline:
        time.sleep(3)
        dl = tools["corpus_documents"](api_key=team_key_a)
        for d in dl.get("documents", []):
            if d.get("document_id") == doc_id:
                run = d.get("run")
    check("corpus_parse reaches DONE", run == "DONE", f"run={run}")

    found = False
    deadline = time.time() + 60
    while not found and time.time() < deadline:
        s = tools["search_corpus"](token, top_k=5, api_key=team_key_b)
        # match against results only — the response echoes the query itself
        found = token in json.dumps(s.get("results", []))
        if not found:
            time.sleep(2)
    check("member B search_corpus finds A's upload (cross-member corpus)", found)
    dl_b = tools["corpus_documents"](api_key=team_key_b)
    check("member B corpus_documents lists the upload",
          doc_id in json.dumps(dl_b))

    # 3) foreign dataset_id -> NOT_FOUND (A's personal corpus dataset)
    upx = tools["corpus_upload"](filename=f"{token}-personal.txt", content=content,
                                 api_key=personal_key_a)
    personal_ds = upx.get("dataset_id")
    r = tools["search_corpus"](token, dataset_id=personal_ds, api_key=team_key_a)
    check("team key + foreign personal dataset_id -> NOT_FOUND",
          isinstance(r, dict) and r.get("error", {}).get("code") == "NOT_FOUND",
          str(r)[:140])
    r = tools["corpus_documents"](dataset_id=team_ds, api_key=personal_key_x)
    check("outsider personal key + team dataset_id -> NOT_FOUND",
          isinstance(r, dict) and r.get("error", {}).get("code") == "NOT_FOUND",
          str(r)[:140])

    # 4) CLI --team: keyring selection drives repo verbs live
    with open(keyring_path, "w") as f:
        json.dump({team_id: team_key_a}, f)
    tools["remember"](f"{token} team-scope cli note", api_key=team_key_a)
    rc, out = cli("recall", "--cross-scope",
                  env_extra={"AGENTS_MEMORY_TEAM_KEYRING": keyring_path,
                             "AGENTS_MEMORY_API_KEY": team_key_a})
    check("am recall with team key sees the cli note", token in json.dumps(out))
    rc, out = cli("recall", "--cross-scope", "--team", team_id,
                  env_extra={"AGENTS_MEMORY_TEAM_KEYRING": keyring_path})
    check("am --team <id> recall selects keyring key (no API_KEY env)",
          token in json.dumps(out), str(out)[:160])
    fake_team = "team_" + "0" * 32
    rc, out = cli("recall", "--cross-scope", "--team", fake_team,
                  env_extra={"AGENTS_MEMORY_TEAM_KEYRING": keyring_path})
    check("am --team with unknown keyring entry -> NOT_FOUND envelope",
          isinstance(out, dict) and out.get("error", {}).get("code") == "NOT_FOUND",
          str(out)[:140])

    # 5) removed member: B's team key dies on the next resolve (corpus too)
    cli("teams", "remove-member", team_id, "--user", b, "--removed-by", a, "--local")
    r = tools["corpus_documents"](api_key=team_key_b)
    check("removed member corpus_documents -> NOT_FOUND",
          isinstance(r, dict) and r.get("error", {}).get("code") == "NOT_FOUND")
    r = tools["search_corpus"](token, api_key=team_key_b)
    check("removed member search_corpus -> NOT_FOUND",
          isinstance(r, dict) and r.get("error", {}).get("code") == "NOT_FOUND")

finally:
    if os.path.exists(keyring_path):
        os.unlink(keyring_path)
    with engine.begin() as c:
        c.execute(sa.text(
            "DELETE FROM agents_memory.memories WHERE tenant = ANY(:t)"),
            {"t": [team_id or "", a, b, outsider]})
        c.execute(sa.text(
            "DELETE FROM agents_memory.claim_provenance WHERE tenant = ANY(:t)"),
            {"t": [team_id or "", a, b, outsider]})
        c.execute(sa.text(
            "DELETE FROM agents_memory.claim_content WHERE NOT EXISTS ("
            "SELECT 1 FROM agents_memory.claim_provenance p "
            "WHERE p.content_id = claim_content.id) AND NOT EXISTS ("
            "SELECT 1 FROM agents_memory.memories m "
            "WHERE m.content_id = claim_content.id)"))
        for t in ("findings", "ruled_out", "sources", "investigation_events"):
            c.execute(sa.text(f"DELETE FROM agents_memory.{t} WHERE tenant = ANY(:tt)"),
                      {"tt": [team_id or "", a, b, outsider]})
        c.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE sub = ANY(:u)"),
                  {"u": [a, b, outsider]})
        if team_id:
            # memberships -> membership_events -> (invites/policies) -> teams;
            # see _wipe_team_glue for why the ordering is load-bearing.
            _wipe_team_glue(c, team_id)
            c.execute(sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                      {"t": team_id})
    if RF_KEY:
        for name in (f"agent-memory::{team_id}", f"agent-memory::{a}",
                     f"agent-memory::{b}", f"agent-memory::{outsider}"):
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
            {"u": [a, b, outsider]}).scalar_one()
        e = 0
        if c.execute(sa.text(
                "SELECT to_regclass('agents_memory.membership_events') IS NOT NULL")
        ).scalar_one():
            e = c.execute(sa.text(
                "SELECT count(*) FROM agents_memory.membership_events "
                "WHERE tenant = :t"),
                {"t": team_id or ""}).scalar_one()
    ds_left = []
    if RF_KEY:
        for name in (f"agent-memory::{team_id}", f"agent-memory::{a}"):
            ds = httpx.get(f"{RF_BASE}/api/v1/datasets",
                           headers={"Authorization": f"Bearer {RF_KEY}"},
                           params={"name": name}, timeout=30).json()
            ds_left.extend(ds.get("data") or [])
    residue = {"teams": n, "keys": k, "membership_events": e,
               "ragflow_datasets_left": len(ds_left)}
    print(f"{GATE} RESIDUE: " + json.dumps(residue, sort_keys=True))
    check("cleanup residue = 0 (db + ragflow datasets)",
          n == 0 and k == 0 and e == 0 and not ds_left,
          f"teams={n} keys={k} events={e} datasets_left={len(ds_left)}")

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
