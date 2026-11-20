import json

import pytest

from extensions.memory._repo_test_support import requires_db
from scripts.acceptance import cleanup, kit


def test_sweep_order_is_fk_safe():
    o = cleanup.SWEEP_ORDER
    assert o.index("memberships") < o.index("membership_events") < o.index("teams") and o[-1] == "teams"
    assert o.index("investigation_events") < o.index("claim_content") < o.index("api_keys")


@requires_db
def test_sweep_order_covers_every_table(qa_engine):
    with qa_engine.connect() as c:
        tables = {r[0] for r in c.exec_driver_sql(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='agents_memory'")}
    assert tables - {"schema_migrations"} == set(cleanup.SWEEP_ORDER)


@requires_db
def test_team_with_foreign_member_is_refused(qa_engine, tmp_path, seed_team):
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    reg.add_team(seed_team(owner="acc.0123456789ab.owner", members=["bob"]))
    with pytest.raises(kit.ForeignTenant):
        cleanup.sweep(qa_engine, reg, index=None)
    assert cleanup.residue(qa_engine, reg)["memberships"] == 2       # nothing deleted


@requires_db
def test_non_team_id_in_registry_is_refused_before_any_delete(qa_engine, tmp_path):
    from extensions.memory import keymint
    with pytest.raises(kit.ForeignTenant):
        kit.Registry.open(tmp_path, nonce="0123456789ab").add_team("p8-review-victim")
    # A hand-edited registry.json (the --resume path) must not turn a personal tenant into a "team".
    (tmp_path / "registry.json").write_text(json.dumps({"nonce": "0123456789ab", "users": [],
        "teams": ["p8-review-victim"], "documents": [], "content_ids": []}))
    with qa_engine.begin() as c:
        keymint.mint_key(c, sub="p8-review-victim", tenant="p8-review-victim", user="p8-review-victim")
    try:
        with pytest.raises(kit.ForeignTenant):
            cleanup.sweep(qa_engine, kit.Registry.open(tmp_path, nonce="0123456789ab"), index=None)
        with qa_engine.connect() as c:
            assert c.exec_driver_sql("SELECT count(*) FROM agents_memory.api_keys"
                                     " WHERE tenant='p8-review-victim'").scalar() == 1
    finally:
        with qa_engine.begin() as c:
            c.exec_driver_sql("DELETE FROM agents_memory.api_keys WHERE tenant='p8-review-victim'")


@requires_db
def test_sweep_zero_residue_and_foreign_orphan_untouched(qa_engine, tmp_path):
    from extensions.memory import keymint
    with qa_engine.begin() as c:
        foreign = c.exec_driver_sql("INSERT INTO agents_memory.claim_content(content) VALUES ('x') RETURNING id").scalar()
        keymint.mint_key(c, sub="acc.0123456789ab.owner", tenant="acc.0123456789ab.owner",
                         user="acc.0123456789ab.owner")
    reg = kit.Registry.open(tmp_path, nonce="0123456789ab")
    reg.add_user("acc.0123456789ab.owner")
    cleanup.sweep(qa_engine, reg, index=None)
    assert set(cleanup.residue(qa_engine, reg).values()) == {0}
    with qa_engine.begin() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM agents_memory.claim_content WHERE id=%s", (foreign,)).scalar() == 1
        c.exec_driver_sql("DELETE FROM agents_memory.claim_content WHERE id=%s", (foreign,))


def test_non_qa_owner_dsn_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTS_MEMORY_MIGRATE_DSN", "postgresql://o:p@db.internal:5432/agents_memory")
    assert cleanup.main(["--resume", "missing-run", "--evidence-dir", str(tmp_path)]) == 1
