import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from _repo_test_support import requires_db

from scripts.acceptance import cleanup, kit

_REAL_DROP_ES_INDEX = cleanup._drop_es_index


def test_sweep_order_is_fk_safe():
    o = cleanup.SWEEP_ORDER
    assert (
        o.index("memberships") < o.index("membership_events") < o.index("teams")
        and o[-1] == "teams"
    )
    assert o.index("investigation_events") < o.index("claim_content") < o.index("api_keys")


@requires_db
def test_sweep_order_covers_every_table(qa_engine):
    with qa_engine.connect() as c:
        tables = {
            r[0]
            for r in c.exec_driver_sql(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='agents_memory'"
            )
        }
    assert tables - {"schema_migrations"} == set(cleanup.SWEEP_ORDER)


@requires_db
def test_team_with_foreign_member_is_refused(qa_engine, tmp_path, seed_team):
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    reg.add_team(seed_team(owner="acc.0123456789ab.owner", members=["bob"]))
    with pytest.raises(kit.ForeignTenant):
        cleanup.sweep(qa_engine, reg, index=None)
    assert cleanup.residue(qa_engine, reg)["memberships"] == 2  # nothing deleted


@requires_db
def test_non_team_id_in_registry_is_refused_before_any_delete(qa_engine, tmp_path):
    from agents_memory.memory import keymint

    with pytest.raises(kit.ForeignTenant):
        kit.Registry.open(tmp_path, nonce="0123456789ab").add_team("p8-review-victim")
    # A hand-edited registry.json (the --resume path) must not turn a personal tenant into a "team".
    (tmp_path / "registry.json").write_text(
        json.dumps(
            {
                "nonce": "0123456789ab",
                "users": [],
                "teams": ["p8-review-victim"],
                "documents": [],
                "content_ids": [],
            }
        )
    )
    with qa_engine.begin() as c:
        keymint.mint_key(
            c, sub="p8-review-victim", tenant="p8-review-victim", user="p8-review-victim"
        )
    try:
        with pytest.raises(kit.ForeignTenant):
            cleanup.sweep(qa_engine, kit.Registry.open(tmp_path, nonce="0123456789ab"), index=None)
        with qa_engine.connect() as c:
            assert (
                c.exec_driver_sql(
                    "SELECT count(*) FROM agents_memory.api_keys WHERE tenant='p8-review-victim'"
                ).scalar()
                == 1
            )
    finally:
        with qa_engine.begin() as c:
            c.exec_driver_sql("DELETE FROM agents_memory.api_keys WHERE tenant='p8-review-victim'")


@requires_db
def test_sweep_zero_residue_and_foreign_orphan_untouched(qa_engine, tmp_path):
    from agents_memory.memory import keymint

    with qa_engine.begin() as c:
        foreign = c.exec_driver_sql(
            "INSERT INTO agents_memory.claim_content(content) VALUES ('x') RETURNING id"
        ).scalar()
        keymint.mint_key(
            c,
            sub="acc.0123456789ab.owner",
            tenant="acc.0123456789ab.owner",
            user="acc.0123456789ab.owner",
        )
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    cleanup.sweep(qa_engine, reg, index=None)
    assert set(cleanup.residue(qa_engine, reg).values()) == {0}
    with qa_engine.begin() as c:
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM agents_memory.claim_content WHERE id=%s", (foreign,)
            ).scalar()
            == 1
        )
        c.exec_driver_sql("DELETE FROM agents_memory.claim_content WHERE id=%s", (foreign,))


def test_non_qa_owner_dsn_is_refused(monkeypatch, tmp_path):
    monkeypatch.delenv(
        "AGENTS_MEMORY_MAINT_DSN", raising=False
    )  # the gate sets it; test the fallback
    monkeypatch.setenv(
        "AGENTS_MEMORY_MIGRATE_DSN", "postgresql://o:p@db.internal:5432/agents_memory"
    )
    (tmp_path / "r-0123456789ab").mkdir()
    kit.Registry.open(tmp_path / "r-0123456789ab", nonce="0123456789ab")
    assert cleanup.main(["--resume", "r-0123456789ab", "--evidence-dir", str(tmp_path)]) == 1


_RUNNER = """
import subprocess, sys, time
from pathlib import Path
from scripts.acceptance import kit, stack
ctx = kit.Ctx.new(evidence_dir=Path(sys.argv[1]), budget=kit.Budget(0, 0))
port = stack.free_port()
stack._boot(ctx, "platform", [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], {}, port, "/")
print(ctx.run_id, flush=True)
time.sleep(120)
"""


@requires_db
def test_resume_stops_children_of_a_killed_runner(monkeypatch, tmp_path):
    import os
    import signal
    import subprocess
    import sys

    runner = subprocess.Popen(
        [sys.executable, "-c", _RUNNER, str(tmp_path)],
        cwd=kit.ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    run_id = runner.stdout.readline().strip()
    runner.send_signal(signal.SIGKILL)
    runner.wait()
    [proc] = json.loads((tmp_path / run_id / "registry.json").read_text())["processes"]
    os.kill(proc["pid"], 0)  # the child outlived its runner
    monkeypatch.setenv("AGENTS_MEMORY_MIGRATE_DSN", os.environ["AGENTS_MEMORY_TEST_QA_DSN"])
    assert cleanup.kept_runs(tmp_path) == [run_id]  # killed: no evidence.json, data still there
    assert cleanup.main(["--resume", run_id, "--evidence-dir", str(tmp_path)]) == 0
    with pytest.raises(ProcessLookupError):
        os.kill(proc["pid"], 0)
    assert cleanup.kept_runs(tmp_path) == []  # zero residue marked it cleaned


# -- P10-11: workspace tenants -------------------------------------------------------------

NONCE = "0123456789ab"
TEAM = "team_" + "ac" * 16


@pytest.fixture
def owner_engine():
    import os

    from agents_memory.memory import db
    from agents_memory.memory._dsn import to_sqlalchemy_url

    dsn = os.environ.get("AGENTS_MEMORY_TEST_OWNER_DSN") or os.environ["AGENTS_MEMORY_MIGRATE_DSN"]
    engine = db.create_engine(to_sqlalchemy_url(dsn))
    yield engine
    with engine.begin() as c:
        c.exec_driver_sql("DELETE FROM agents_memory.ragflow_tenants WHERE scope_id = %s", (TEAM,))
    engine.dispose()


@pytest.fixture
def registry(tmp_path):
    return kit.Registry.open(tmp_path, nonce=NONCE)


def _insert_tenant(engine, scope, status):
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO agents_memory.ragflow_tenants(scope_id, ragflow_email, ragflow_user_id, status)"
            " VALUES (%s, %s, %s, %s)",
            (scope, f"am-{'0' * 32}@agents-memory.invalid", "u" * 32, status),
        )


class _RecordingTenants:
    def __init__(self, engine):
        self.engine, self.purged, self.retired = engine, [], []

    def on_purge(self, scope):
        self.purged.append(scope)

    def retire(self, scope, *, delete_user):
        assert delete_user and scope in self.purged
        self.retired.append(scope)
        with self.engine.begin() as c:
            c.exec_driver_sql(
                "UPDATE agents_memory.ragflow_tenants SET status = 'retired' WHERE scope_id = %s",
                (scope,),
            )
        return {"user_deleted": True}


@pytest.fixture
def recording_tenants(owner_engine, monkeypatch):
    rec = _RecordingTenants(owner_engine)
    rec.es_calls = []
    monkeypatch.setattr(cleanup, "tenants_from_env", lambda engine, env: rec)
    monkeypatch.setattr(
        cleanup, "_drop_es_index", lambda url, user_id: rec.es_calls.append(user_id)
    )
    return rec


@requires_db
def test_residue_counts_ragflow_tenants(owner_engine, registry):
    registry.add_team(TEAM)
    _insert_tenant(owner_engine, TEAM, "active")
    assert cleanup.residue(owner_engine, registry)["ragflow_tenants"] == 1
    # A live tenant is never deleted by the sweep: only retire_tenants retires and removes it.
    assert cleanup.sweep(owner_engine, registry, index=None)["ragflow_tenants"] == 0


@requires_db
def test_retire_tenants_deletes_rows_and_skips_es_without_url(
    owner_engine, registry, recording_tenants, monkeypatch
):
    registry.add_team(TEAM)
    _insert_tenant(owner_engine, TEAM, "active")
    monkeypatch.delenv("AM_ACCEPT_ES_URL", raising=False)
    assert cleanup.retire_tenants(owner_engine, registry) == 1 and recording_tenants.retired == [
        TEAM
    ]
    assert (
        cleanup.residue(owner_engine, registry)["ragflow_tenants"] == 0
        and recording_tenants.es_calls == []
    )


@pytest.fixture
def es_stub():
    """A tiny Elasticsearch: HEAD answers 200 for a held index, DELETE drops it."""
    held = {f"/ragflow_{'u' * 32}"}

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200 if self.path in held else 404)
            self.end_headers()

        def do_DELETE(self):
            held.discard(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", held
    server.shutdown()


@requires_db
def test_retire_tenants_drops_es_index_with_url(
    owner_engine, registry, recording_tenants, es_stub, monkeypatch
):
    url, held = es_stub
    monkeypatch.setattr(
        cleanup,
        "_drop_es_index",
        lambda u, user_id: (
            recording_tenants.es_calls.append(user_id),
            _REAL_DROP_ES_INDEX(u, user_id),
        ),
    )
    registry.add_team(TEAM)
    _insert_tenant(owner_engine, TEAM, "active")
    assert cleanup.retire_tenants(owner_engine, registry, {"AM_ACCEPT_ES_URL": url}) == 1
    assert recording_tenants.es_calls == ["u" * 32] and not held
    assert registry.ragflow_users() == [
        "u" * 32
    ]  # residue looks for this index (cleanup.indexes_left)
    assert cleanup.residue(owner_engine, registry, es_url=url)["ragflow_indexes_left"] == 0
    held.add(f"/ragflow_{'u' * 32}")  # an index the retire left behind is residue
    assert cleanup.residue(owner_engine, registry, es_url=url)["ragflow_indexes_left"] == 1


@requires_db
def test_retire_tenants_refuses_a_team_with_a_foreign_member(
    owner_engine, registry, recording_tenants, seed_team
):
    registry.add_user(f"acc.{NONCE}.owner")
    team = seed_team(owner=f"acc.{NONCE}.owner", members=["bob"])
    registry.add_team(team)
    with pytest.raises(kit.ForeignTenant):
        cleanup.retire_tenants(owner_engine, registry)
    assert recording_tenants.purged == []


def test_tenancy_and_datasets_scenarios_listed():
    import subprocess

    out = subprocess.run(
        ["bash", "scripts/acceptance/run.sh", "--dry-run"],
        cwd=kit.ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert [s["name"] for s in json.loads(out)["scenarios"]][-2:] == ["tenancy", "datasets"]


# -- P11-10: named datasets ----------------------------------------------------------------

NAMED = f"{TEAM}::ds::{'a1' * 6}"
SEEDED = f"{TEAM}::ds::{'b2' * 6}"


class _RecordingIndex:
    def __init__(self):
        self.deleted = []

    def delete_dataset(self, dataset_id):
        self.deleted.append(dataset_id)
        return True


def test_dataset_row_must_belong_to_a_registered_team(registry):
    with pytest.raises(kit.ForeignTenant):
        registry.add_dataset_row(SEEDED)  # team not registered
    registry.add_team(TEAM)
    for bad in (TEAM, f"{TEAM}::ds::XYZ", f"team_{'0' * 32}::ds::{'b2' * 6}"):
        with pytest.raises(kit.ForeignTenant):
            registry.add_dataset_row(bad)
    registry.add_dataset_row(SEEDED)
    assert registry.dataset_rows() == [SEEDED]


@requires_db
def test_named_dataset_rows_are_swept_and_counted(owner_engine, registry):
    registry.add_team(TEAM)
    registry.add_dataset_row(SEEDED)
    with owner_engine.begin() as c:
        for scope, ds in ((TEAM, "acc-default"), (NAMED, "acc-named"), (SEEDED, "acc-seeded")):
            c.exec_driver_sql(
                "INSERT INTO agents_memory.scope_datasets(scope_id, purpose, dataset_id)"
                " VALUES (%s, 'documents', %s)",
                (scope, ds),
            )
    assert cleanup.residue(owner_engine, registry)["scope_datasets"] == 3
    index = _RecordingIndex()
    assert cleanup.sweep(owner_engine, registry, index)["scope_datasets"] == 3
    assert sorted(index.deleted) == [
        "acc-default",
        "acc-named",
    ]  # a seeded row never reaches RAGFlow
    assert cleanup.residue(owner_engine, registry)["scope_datasets"] == 0
