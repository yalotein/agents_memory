"""Provisioning script (P3-12): roles, database and schema on a real Postgres.

The DB tests need ``AGENTS_MEMORY_TEST_OWNER_DSN``: a loopback superuser DSN of the
throwaway QA Postgres. Each test uses unique ``am_prov_test_<hex>`` names and drops
the database and both roles afterwards.
"""

from __future__ import annotations

import os
import re
import secrets
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from agents_memory.memory import migrate, provision

_OWNER_DSN = os.environ.get("AGENTS_MEMORY_TEST_OWNER_DSN", "").strip()
# The reason names the QA target so AGENTS_MEMORY_REQUIRE_DB=1 turns this skip into a failure.
requires_owner_db = pytest.mark.skipif(
    not _OWNER_DSN, reason="needs AGENTS_MEMORY_TEST_OWNER_DSN (owner of the QA target)"
)


def test_scram_verifier_shape_and_no_plaintext():
    v = provision.scram_sha256("pw-0123456789abcdef", salt=b"\0" * 16)
    assert re.fullmatch(r"SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+", v)
    assert "pw-0123456789abcdef" not in v and v == provision.scram_sha256(
        "pw-0123456789abcdef", salt=b"\0" * 16
    )


def test_bad_names_and_passwords_fail_before_connecting():
    with pytest.raises(ValueError):
        provision.provision(
            "postgresql://127.0.0.1:1/x",
            database="a;drop",
            app_password="a" * 20,
            migrate_password="m" * 20,
        )
    with pytest.raises(ValueError):
        provision.provision(
            "postgresql://127.0.0.1:1/x", app_password="short", migrate_password="m" * 20
        )


class _FirstWrite(Exception):
    """The stand-in stops ``provision`` at the first statement after its version gate."""


def _server_answering(version: str, statements: list):
    """A stand-in for ``psycopg.connect``: the server answers ``SHOW server_version_num`` with
    ``version``; every other statement is recorded and stops the run."""

    class Cursor:
        def execute(self, statement, params=None):
            statements.append(statement)
            if statement == "SHOW server_version_num":
                return self
            raise _FirstWrite

        def fetchone(self):
            return (version,)

    class Connection:
        def cursor(self):
            return Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    return lambda *_args, **_kwargs: Connection()


@pytest.mark.parametrize("version", ["140000", "130000"])
def test_provision_refuses_a_postgres_older_than_15_before_writing_anything(monkeypatch, version):
    """Migration 0004 builds a unique index with NULLS NOT DISTINCT, which Postgres has from 15.
    The gate said 13: on a 13 or 14 server provisioning passed, created the roles and the
    database, and the first migrate failed, whole."""
    statements: list = []
    monkeypatch.setattr(psycopg, "connect", _server_answering(version, statements))

    with pytest.raises(RuntimeError) as refused:
        provision.provision(
            "postgresql://127.0.0.1:1/x", app_password="a" * 20, migrate_password="m" * 20
        )

    assert str(refused.value) == f"Postgres 15 or newer is required (server_version_num={version})"
    assert statements == ["SHOW server_version_num"]  # no role, database or schema was touched


def test_provision_goes_past_its_gate_on_postgres_15(monkeypatch):
    statements: list = []
    monkeypatch.setattr(psycopg, "connect", _server_answering("150000", statements))

    with pytest.raises(_FirstWrite):  # the run went on to its first write
        provision.provision(
            "postgresql://127.0.0.1:1/x", app_password="a" * 20, migrate_password="m" * 20
        )

    assert statements[0] == "SHOW server_version_num" and len(statements) == 2


def test_missing_env_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("AM_PG_OWNER_DSN", raising=False)
    assert provision.main([]) == 2 and "AM_PG_OWNER_DSN" in capsys.readouterr().err


@pytest.fixture
def owner_dsn():
    url = make_url(_OWNER_DSN)
    assert url.host in {"localhost", "127.0.0.1", "::1"}, (
        "AGENTS_MEMORY_TEST_OWNER_DSN must be loopback"
    )
    return _OWNER_DSN


@pytest.fixture
def names(owner_dsn):
    base = f"am_prov_test_{secrets.token_hex(4)}"
    ns = SimpleNamespace(
        db=base,
        app=f"{base}_app",
        mig=f"{base}_mig",
        maint=f"{base}_maint",
        app_pw=secrets.token_hex(12),
        mig_pw=secrets.token_hex(12),
        maint_pw=secrets.token_hex(12),
    )
    yield ns
    with psycopg.connect(owner_dsn, autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(ns.db)))
        for role in (ns.app, ns.mig, ns.maint):
            c.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


class _Provisioned:
    def __init__(self, owner_dsn: str, names: SimpleNamespace):
        self.owner_dsn, self.n, self.app_pw = owner_dsn, names, names.app_pw
        self.rerun()

    def rerun(self, *, app_password: str | None = None, reset_passwords: bool = False) -> dict:
        return provision.provision(
            self.owner_dsn,
            database=self.n.db,
            app_role=self.n.app,
            migrate_role=self.n.mig,
            app_password=app_password or self.n.app_pw,
            migrate_password=self.n.mig_pw,
            reset_passwords=reset_passwords,
        )

    def _url(self, user: str, password: str):
        return make_url(self.owner_dsn).set(
            drivername="postgresql", username=user, password=password, database=self.n.db
        )

    def dsn(self, who: str) -> str:
        user, pw = (self.n.app, self.app_pw) if who == "app" else (self.n.mig, self.n.mig_pw)
        return self._url(user, pw).render_as_string(hide_password=False)

    def connect_as(self, who: str):
        return psycopg.connect(self.dsn(who), autocommit=True)

    def can_login(self, who: str, password: str) -> bool:
        user = self.n.app if who == "app" else self.n.mig
        try:
            psycopg.connect(self._url(user, password).render_as_string(hide_password=False)).close()
        except psycopg.OperationalError as exc:
            assert "password authentication failed" in str(exc)
            return False
        return True

    def connect_public_role_denied(self) -> bool:
        role, pw = f"{self.n.db}_x", secrets.token_hex(12)
        with psycopg.connect(self.owner_dsn, autocommit=True) as c:
            c.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(pw)
                )
            )
        try:
            psycopg.connect(self._url(role, pw).render_as_string(hide_password=False)).close()
        except psycopg.OperationalError as exc:
            return "permission denied for database" in str(exc)
        finally:
            with psycopg.connect(self.owner_dsn, autocommit=True) as c:
                c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        return False


@pytest.fixture
def provisioned(owner_dsn, names):
    return _Provisioned(owner_dsn, names)


@requires_owner_db
def test_creates_then_is_idempotent(owner_dsn, names):
    first = provision.provision(
        owner_dsn,
        database=names.db,
        app_role=names.app,
        migrate_role=names.mig,
        app_password=names.app_pw,
        migrate_password=names.mig_pw,
    )
    assert first["created"] == {
        "database": True,
        "app_role": True,
        "migrate_role": True,
        "schema": True,
    }
    again = provision.provision(
        owner_dsn,
        database=names.db,
        app_role=names.app,
        migrate_role=names.mig,
        app_password=names.app_pw,
        migrate_password=names.mig_pw,
    )
    assert set(again["created"].values()) == {False}


@requires_owner_db
def test_roles_log_in_and_are_confined(provisioned):
    with provisioned.connect_as("app") as c:  # proves the SCRAM verifier
        assert c.execute("show search_path").fetchone()[0] == "agents_memory"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("create table agents_memory.x (i int)")
    with provisioned.connect_as("mig") as c:
        c.execute("create table agents_memory.t (i int)")
    with provisioned.connect_as("app") as c:
        c.execute("insert into agents_memory.t values (1)")
    assert provisioned.connect_public_role_denied()  # a fresh role without the grant cannot CONNECT


@requires_owner_db
def test_passwords_kept_unless_reset(provisioned):
    provisioned.rerun(app_password="other-0123456789abcd")
    assert provisioned.can_login("app", provisioned.app_pw) and not provisioned.can_login(
        "app", "other-0123456789abcd"
    )
    provisioned.rerun(app_password="other-0123456789abcd", reset_passwords=True)
    assert provisioned.can_login("app", "other-0123456789abcd")


@requires_owner_db
def test_migrations_apply_under_the_provisioned_roles(provisioned, monkeypatch):
    monkeypatch.setenv("AGENTS_MEMORY_MIGRATE_DSN", provisioned.dsn("mig"))
    assert "0014_native_accounts.sql" in migrate.apply_migrations(echo=False)
    with provisioned.connect_as("app") as c:
        assert c.execute("select count(*) from agents_memory.accounts").fetchone()[0] == 0


@requires_owner_db
def test_maint_role_bypasses_rls_without_ddl(provisioned, monkeypatch):
    n = provisioned.n
    run = provision.provision(
        provisioned.owner_dsn,
        database=n.db,
        app_role=n.app,
        migrate_role=n.mig,
        app_password=n.app_pw,
        migrate_password=n.mig_pw,
        maint_role=n.maint,
        maint_password=n.maint_pw,
    )
    assert run["created"]["maint_role"] is True
    monkeypatch.setenv("AGENTS_MEMORY_MIGRATE_DSN", provisioned.dsn("mig"))
    migrate.apply_migrations(echo=False)  # tables created after provisioning: default privileges
    with provisioned.connect_as("mig") as c:
        for scope in ("u_a", "team_b"):
            c.execute(
                "insert into agents_memory.ragflow_tenants (scope_id, ragflow_email) values (%s, %s)",
                (scope, f"am-{secrets.token_hex(16)}@agents-memory.invalid"),
            )
        assert c.execute(
            "select relrowsecurity from pg_class"
            " where oid = 'agents_memory.ragflow_tenants'::regclass"
        ).fetchone()[0]
    maint_dsn = provisioned._url(n.maint, n.maint_pw).render_as_string(hide_password=False)
    with psycopg.connect(maint_dsn, autocommit=True) as c:
        assert (
            c.execute("select count(*) from ragflow_tenants").fetchone()[0] == 2
        )  # every tenant, RLS on
        assert (
            c.execute("delete from agents_memory.ragflow_tenants where scope_id = 'u_a'").rowcount
            == 1
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("create table agents_memory.x (i int)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("alter table agents_memory.ragflow_tenants add column x int")
