"""Live lead gate — two-member team shared reads, owner override, index purge (M2).

What this gate proves (live, against the real Postgres store + real RAGFlow):
a two-member team where A writes an investigation + provenance + general memory
under A's team key is fully readable by B under B's own team key (shared team
scope), A's personal scope is invisible from the team scope (scoped and
cross_scope), a plain member's `forget` of a teammate's memory is rejected
NOT_FOUND, the owner override forget succeeds and lands the audited
`memory_forgotten_owner_override` verb, the hidden team memory dataset bound
to `(<team>, 'memory')` in `scope_datasets` holds every projection (run=DONE)
and the documents dataset holds none, `forget`/`redact_quote` purge the
semantic index, redacted quotes
are suppressed for teammate reads, and a removed member's team key is revoked
with the membership, so it dies with UNAUTHORIZED. A green run leaves ZERO residue: every seeded row
(team tables, keys, events, and the RAGFlow datasets) is wiped in FK-safe
order and the residue line below proves it.

Run it (from anywhere — the gate derives the repo root from its own path):

    source scripts/secrets.sh
    .venv/bin/python scripts/ci/gate_team_shared_reads.py

Requirements: AGENTS_MEMORY_DSN (local admin DML seam; the gate seeds and
cleans through the same store the CLI uses) and RAGFLOW_API_KEY (the live
index legs and the dataset cleanup), plus a reachable RAGFlow at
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
import time
import uuid
from pathlib import Path

import httpx
import sqlalchemy as sa

GATE = "gate_team_shared_reads"
# scripts/ci/<this file> -> repo root is three parents up. No hardcoded paths.
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url
from scripts.ci.ragflow_live_preflight import dataset_list_error
from scripts.ci.scope_dataset_cleanup import drop_scope_datasets, scope_dataset_residue

PY = sys.executable
RF_BASE = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")
RF_KEY = os.environ.get("RAGFLOW_API_KEY", "")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def cli(*args: str):
    p = subprocess.run([PY, "-m", "extensions.memory.cli", *args, "--json"],
                       capture_output=True, text=True, cwd=REPO, env=dict(os.environ),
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
        return "RAGFLOW_API_KEY is not exported; the live index legs cannot run"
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
a = f"m2-a-{uuid.uuid4().hex[:8]}"
b = f"m2-b-{uuid.uuid4().hex[:8]}"
team_id = None
key_ids: list[str] = []
personal_key_a = team_key_a = team_key_b = None

try:
    rc, out = cli("teams", "create", "--local", "--name", "M2 Gate", "--created-by", a)
    team_id = out["team"]
    with engine.begin() as c:  # add-member needs an account (0014)
        c.execute(sa.text("INSERT INTO agents_memory.accounts (user_id) VALUES (:u) "
                          "ON CONFLICT DO NOTHING"), {"u": b})
    cli("teams", "add-member", team_id, "--user", b, "--created-by", a, "--local")
    _, out = cli("keys", "mint", "--local", "--identity", a, "--team", team_id)
    team_key_a = out["api_key"]
    key_ids.append(out["key_id"])
    _, out = cli("keys", "mint", "--local", "--identity", b, "--team", team_id)
    team_key_b = out["api_key"]
    key_ids.append(out["key_id"])
    _, out = cli("keys", "mint", "--local", "--identity", a)
    personal_key_a = out["api_key"]
    key_ids.append(out["key_id"])

    from extensions.memory.ragflow_index import RagflowIndex
    from extensions.memory.repo import MemoryRepo
    from extensions.memory.server import build_server
    index = RagflowIndex.from_env()
    repo = MemoryRepo.from_env(index=index)
    mcp = build_server(repo=repo, index=index)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}

    # 1) A writes under team key: investigation + finding + provenance + general memory
    inv = tools["start_investigation"](title="M2 gate", api_key=team_key_a)
    inv_id = inv["investigation_id"]
    r = tools["record_finding"](inv_id, "m2 gate finding alpha", status="decided",
                                api_key=team_key_a)
    prov = tools["record_claim_provenance"](
        inv_id, "alpha claim text", source="gate-source",
        quote="alpha quote text", stance="support", api_key=team_key_a)
    prov_id = prov.get("provenance_id")
    mem = tools["remember"]("m2 gate shared note", api_key=team_key_a)
    mem_a = mem["memory_id"]
    check("A writes team investigation+provenance+memory",
          bool(inv_id) and "error" not in r and bool(prov_id) and bool(mem_a))

    # 2) B reads all of it under B's own team key
    rec = tools["recall_investigation"](inv_id, api_key=team_key_b)
    prov_b = tools["provenance_for"](inv_id, "alpha claim text", api_key=team_key_b)
    rec_m = tools["recall"](api_key=team_key_b)
    lst = tools["list_investigations"](api_key=team_key_b)
    decided = json.dumps(rec)
    check("B recalls A's team investigation (decided finding)",
          "m2 gate finding alpha" in decided)
    check("B sees A's provenance quote",
          "alpha quote text" in json.dumps(prov_b))
    check("B recalls A's general memory",
          "m2 gate shared note" in json.dumps(rec_m))
    check("B lists the team investigation", inv_id in json.dumps(lst))

    # 3) Isolation: A's personal memory invisible under team key
    tools["remember"]("m2 gate personal note", api_key=personal_key_a)
    rec_m2 = tools["recall"](api_key=team_key_b)
    rec_m2x = tools["recall"](cross_scope=True, api_key=team_key_b)
    check("team scope never shows personal memory (scoped + cross_scope)",
          "m2 gate personal note" not in json.dumps(rec_m2)
          and "m2 gate personal note" not in json.dumps(rec_m2x))

    # 4) Author-only gate: B (member) forget A's memory -> NOT_FOUND
    r = tools["forget"](mem_a, api_key=team_key_b)
    check("member forget teammate's memory -> NOT_FOUND",
          isinstance(r, dict) and r.get("error", {}).get("code") == "NOT_FOUND")

    # 5) Owner override: B writes, A (owner) forgets B's row -> override + audit verb
    mem_b = tools["remember"]("b's note", api_key=team_key_b)["memory_id"]
    r = tools["forget"](mem_b, api_key=team_key_a)
    check("owner forget member's memory -> owner_override",
          isinstance(r, dict) and r.get("status") == "forgotten"
          and r.get("owner_override") is True, str(r)[:140])
    with engine.connect() as c:
        verb = c.execute(sa.text(
            "SELECT verb, payload FROM agents_memory.investigation_events "
            "WHERE tenant = :t ORDER BY created_at DESC LIMIT 20"),
            {"t": team_id}).all()
    audit = [v for v, p in verb if v == "memory_forgotten_owner_override"]
    check("audit verb memory_forgotten_owner_override in event log",
          len(audit) == 1)

    # 6) Live RAGFlow: hidden team memory dataset, semantic round trip, forget/redact purge
    if RF_KEY:
        def bound(deadline_s: float = 60.0) -> dict:
            # Projection runs on a worker pool; poll until the memory binding lands.
            deadline = time.time() + deadline_s
            while True:
                with engine.connect() as c:
                    rows = dict(c.execute(sa.text(
                        "SELECT purpose, dataset_id FROM agents_memory.scope_datasets "
                        "WHERE scope_id = :t"), {"t": team_id}).all())
                if "memory" in rows or time.time() >= deadline:
                    return rows
                time.sleep(1.0)

        bindings = bound()
        ds_id = bindings.get("memory")
        doc_ds = bindings.get("documents")
        check("team memory dataset bound in scope_datasets (team, 'memory')",
              ds_id is not None, str(sorted(bindings)))

        def wait_doc_done(event_id: str, deadline_s: float = 150.0) -> bool:
            # Deterministic projection gate: poll the documents API until the
            # event's document is parsed (run=DONE with chunks). Search-based
            # polling alone is flaky because the parse queue backs up behind
            # earlier docs, and delete succeeds regardless of parse status.
            if not ds_id or not event_id:
                return False
            deadline = time.time() + deadline_s
            while time.time() < deadline:
                r = httpx.get(
                    f"{RF_BASE}/api/v1/datasets/{ds_id}/documents",
                    headers={"Authorization": f"Bearer {RF_KEY}"},
                    params={"name": f"{event_id}.txt"}, timeout=30).json()
                docs = (r.get("data") or {}).get("docs") or []
                if docs and docs[0].get("run") == "DONE" \
                        and (docs[0].get("chunk_count") or 0) > 0:
                    return True
                time.sleep(2.0)
            return False

        def wait_search(term: str, want: bool, deadline_s: float = 30.0) -> bool:
            # run after wait_doc_done — a short window suffices once parsed.
            deadline = time.time() + deadline_s
            while time.time() < deadline:
                s = tools["search_memory"](term, top_k=10, api_key=team_key_a)
                if (term in json.dumps(s)) == want:
                    return True
                time.sleep(1.0)
            return False

        check("team note doc parsed (run=DONE)", wait_doc_done(mem.get("event_id")))
        leaked = []
        if doc_ds:
            r = httpx.get(f"{RF_BASE}/api/v1/datasets/{doc_ds}/documents",
                          headers={"Authorization": f"Bearer {RF_KEY}"},
                          params={"name": f"{mem.get('event_id')}.txt"}, timeout=30).json()
            leaked = (r.get("data") or {}).get("docs") or [] if r.get("code") == 0 else []
        check("projection absent from the team documents dataset", not leaked,
              f"documents_bound={doc_ds is not None}")
        check("search_memory finds team note (team dataset)",
              wait_search("m2 gate shared note", True))
        r = tools["forget"](mem_a, api_key=team_key_a)
        check("forget own memory -> index_purged",
              isinstance(r, dict) and r.get("index_purged") is True, str(r)[:160])
        check("forgotten note gone from semantic index",
              wait_search("m2 gate shared note", False))
        check("claim doc parsed (run=DONE)", wait_doc_done(prov.get("event_id")))
        check("claim projected before redact",
              wait_search("alpha claim text", True))
        r = tools["redact_quote"](inv_id, prov_id, api_key=team_key_a)
        check("redact_quote -> index purged",
              isinstance(r, dict) and r.get("index_purged") is True, str(r)[:160])
        check("redacted claim gone from semantic index",
              wait_search("alpha claim text", False))
        r = tools["provenance_for"](inv_id, "alpha claim text", api_key=team_key_b)
        check("redacted quote suppressed for teammate reads",
              "alpha quote text" not in json.dumps(r))

    # 7) Removed member: remove_member revokes their team keys (0011) -> UNAUTHORIZED
    cli("teams", "remove-member", team_id, "--user", b, "--removed-by", a, "--local", "--yes")
    r = tools["recall_investigation"](inv_id, api_key=team_key_b)
    check("removed member recall_investigation -> UNAUTHORIZED (key revoked)",
          isinstance(r, dict) and r.get("error", {}).get("code") == "UNAUTHORIZED")

finally:
    bound_ids: list[str] = []
    with engine.begin() as c:
        bound_ids = drop_scope_datasets(c, [t for t in (team_id, a, b) if t])
        # FK order: memories and claim_provenance both reference claim_content,
        # so rows must go before the claim_content orphan sweep.
        c.execute(sa.text(
            "DELETE FROM agents_memory.memories WHERE tenant = ANY(:t)"),
            {"t": [team_id or "", a, b]})
        c.execute(sa.text(
            "DELETE FROM agents_memory.claim_provenance WHERE tenant = :t"),
            {"t": team_id or ""})
        c.execute(sa.text(
            "DELETE FROM agents_memory.claim_content WHERE NOT EXISTS ("
            "SELECT 1 FROM agents_memory.claim_provenance p "
            "WHERE p.content_id = claim_content.id) AND NOT EXISTS ("
            "SELECT 1 FROM agents_memory.memories m "
            "WHERE m.content_id = claim_content.id)"))
        for t in ("findings", "ruled_out",
                  "sources", "investigation_events"):
            c.execute(sa.text(f"DELETE FROM agents_memory.{t} WHERE tenant = :t"),
                      {"t": team_id or ""})
        c.execute(sa.text(
            "DELETE FROM agents_memory.investigation_events WHERE tenant = :t"),
            {"t": a})
        c.execute(sa.text("DELETE FROM agents_memory.api_keys WHERE sub = ANY(:u)"),
                  {"u": [a, b]})
        if team_id:
            # memberships -> membership_events -> (invites/policies) -> teams;
            # see _wipe_team_glue for why the ordering is load-bearing.
            _wipe_team_glue(c, team_id)
            c.execute(sa.text("DELETE FROM agents_memory.teams WHERE tenant = :t"),
                      {"t": team_id})
        c.execute(sa.text("DELETE FROM agents_memory.accounts WHERE user_id = ANY(:u)"),
                  {"u": [a, b]})
    with engine.connect() as c:
        n = c.execute(sa.text(
            "SELECT count(*) FROM agents_memory.teams WHERE tenant = :t"),
            {"t": team_id or ""}).scalar_one()
        k = c.execute(sa.text(
            "SELECT count(*) FROM agents_memory.api_keys WHERE sub = ANY(:u)"),
            {"u": [a, b]}).scalar_one()
        acc = c.execute(sa.text(
            "SELECT count(*) FROM agents_memory.accounts WHERE user_id = ANY(:u)"),
            {"u": [a, b]}).scalar_one()
        e = 0
        if c.execute(sa.text(
                "SELECT to_regclass('agents_memory.membership_events') IS NOT NULL")
        ).scalar_one():
            e = c.execute(sa.text(
                "SELECT count(*) FROM agents_memory.membership_events "
                "WHERE tenant = :t"),
                {"t": team_id or ""}).scalar_one()
        bound_left = scope_dataset_residue(c, [t for t in (team_id, a, b) if t], bound_ids)
    residue = {"teams": n, "keys": k, "accounts": acc, "membership_events": e, **bound_left}
    print(f"{GATE} RESIDUE: " + json.dumps(residue, sort_keys=True))
    check("cleanup residue = 0 (db + bound ragflow datasets)",
          all(v == 0 for v in residue.values()), json.dumps(residue, sort_keys=True))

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
