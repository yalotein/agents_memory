"""Native accounts (0014, P3-10): scrypt hashes, sessions, one-time tokens.

Runs against the real QA Postgres on a rolled-back connection (conftest ``conn``).
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from _repo_test_support import owner_seed, requires_db

from agents_memory.memory import accounts, keymint, rls

PW = "pw-0123456789"


def _raw_token_rows(conn, user_id: str):
    return conn.execute(
        sa.text("SELECT token_hash, purpose FROM agents_memory.auth_tokens WHERE user_id = :u"),
        {"u": user_id},
    ).all()


def _key(conn, key_id: str) -> tuple[str, str | None]:
    row = conn.execute(
        sa.text("SELECT status, revoked_reason FROM agents_memory.api_keys WHERE id = :i"),
        {"i": key_id},
    ).one()
    return row.status, row.revoked_reason


def test_hash_is_salted_scrypt_and_verifies():
    a, b = accounts.hash_password("correct horse 12"), accounts.hash_password("correct horse 12")
    assert a != b and a.startswith("scrypt$32768$8$3$") and "correct horse" not in a
    assert accounts.verify_password("correct horse 12", a) and not accounts.verify_password(
        "wrong horse 12", a
    )
    assert accounts.verify_password("anything at all", None) is False


def test_weak_password_rejected():
    with pytest.raises(accounts.WeakPassword):
        accounts.hash_password("short")
    with pytest.raises(accounts.WeakPassword):
        accounts.hash_password("x" * 257)


def test_normalize_email():
    assert accounts.normalize_email("  Üser@Example.COM ") == "üser@example.com"
    for bad in ("no-at", "a@@b", "@b", "a@", "a@b@c", "x" * 250 + "@b.cd"):
        with pytest.raises(ValueError):
            accounts.normalize_email(bad)


def test_link_for_uses_public_url(monkeypatch):
    monkeypatch.delenv("AM_PUBLIC_URL", raising=False)
    monkeypatch.delenv("AM_AUTH_LINK_BASE", raising=False)
    assert accounts.link_for("amt_x") == "http://127.0.0.1:18081/workbench#/password?token=amt_x"
    monkeypatch.setenv("AM_PUBLIC_URL", "https://am.example.test/")
    assert accounts.link_for("amt_x") == "https://am.example.test/workbench#/password?token=amt_x"


def test_auth_link_base_points_every_link_shape_at_the_debate_origin(monkeypatch):
    from agents_memory.memory import auth_links

    monkeypatch.setenv("AM_PUBLIC_URL", "https://am.example.test")
    monkeypatch.setenv("AM_AUTH_LINK_BASE", "https://debate.example.test/")
    base = "https://debate.example.test/workbench#/"
    assert accounts.link_for("amt_x") == f"{base}password?token=amt_x"
    for purpose in ("invite", "reset", "magic"):
        assert auth_links.link_for(purpose, "amt_x") == f"{base}auth/{purpose}?token=amt_x"


@requires_db
def test_login_opens_a_session_token_that_verifies(conn):
    u = accounts.create_account(conn, email="Üser@Example.COM", password=PW)
    assert u["status"] == "active" and u["email"] == "üser@example.com"
    out = accounts.login(conn, "üser@example.com", PW)
    assert out["access_token"].startswith("ams_") and out["user_id"] == u["user_id"]
    assert out["expires_in"] == 8 * 3600 and out["user"] == {
        "id": u["user_id"],
        "email": "üser@example.com",
    }
    assert accounts.verify_session(conn, out["access_token"]) == {
        "user_id": u["user_id"],
        "email": "üser@example.com",
        "language": None,
    }
    assert (
        _raw_token_rows(conn, u["user_id"])[0].token_hash != out["access_token"]
    )  # only the sha256 is stored
    assert accounts.revoke_session(conn, out["access_token"]) is True
    assert accounts.verify_session(conn, out["access_token"]) is None
    assert accounts.verify_session(conn, "ams_unknown") is None


@requires_db
def test_unknown_pending_and_wrong_password_are_one_error(conn):
    accounts.create_account(conn, email="p@example.com")  # pending, invite issued later
    accounts.create_account(conn, email="a@example.com", password=PW)
    for email, pw in (
        ("nobody@example.com", "x" * 12),
        ("p@example.com", "x" * 12),
        ("a@example.com", "y" * 12),
        ("not-an-email", "x" * 12),
    ):
        with pytest.raises(accounts.InvalidCredentials):
            accounts.authenticate(conn, email, pw)


@requires_db
def test_disable_revokes_sessions_and_keys(conn):
    u = accounts.create_account(conn, email="d@example.com", password=PW)
    tok = accounts.login(conn, "d@example.com", PW)["access_token"]
    with rls.context(
        conn, tenant=u["user_id"], user=u["user_id"]
    ):  # the caller's context, as the routes set it
        _, key = keymint.mint_key(conn, sub=u["user_id"], tenant=u["user_id"], user=u["user_id"])
    with rls.context(conn, tenant=None, user=u["user_id"]):  # what `am admin users disable` sets
        assert accounts.disable(conn, u["user_id"]) == {
            "user_id": u["user_id"],
            "sessions_revoked": 1,
            "keys_revoked": 1,
        }
    assert accounts.verify_session(conn, tok) is None and owner_seed(_key)(conn, key) == (
        "revoked",
        "account_disabled",
    )
    with pytest.raises(accounts.AccountDisabled):
        accounts.authenticate(conn, "d@example.com", PW)
    assert accounts.exists(conn, u["user_id"]) is False
    # A still-valid legacy JWT for the same sub must not re-mint access.
    with pytest.raises(accounts.AccountDisabled):
        keymint.mint_key(conn, sub=u["user_id"], tenant=u["user_id"], user=u["user_id"])
    with pytest.raises(accounts.AccountNotFound):
        accounts.disable(conn, "no-such-user")


@requires_db
def test_invite_token_is_one_time_and_activates(conn):
    u = accounts.create_account(conn, email="i@example.com")
    t = accounts.issue_token(conn, u["user_id"], "invite")
    assert t.startswith("amt_")
    with pytest.raises(accounts.WeakPassword):  # a weak password does not burn the link
        accounts.set_password_with_token(conn, t, "short")
    assert accounts.set_password_with_token(conn, t, PW) == u["user_id"]
    assert accounts.find_by_email(conn, "i@example.com")["status"] == "active"
    with pytest.raises(accounts.InvalidToken):
        accounts.set_password_with_token(conn, t, "pw-9876543210")


@requires_db
def test_reset_link_revokes_keys_and_invite_link_does_not(conn):  # MSEC-07
    uid = accounts.create_account(conn, email="k@example.com")["user_id"]
    with rls.context(conn, tenant=uid, user=uid):
        key_id = keymint.mint_key(conn, sub=uid, tenant=uid, user=uid)[1]
    # No caller context, as on the /auth routes: the revoke sets the user's own.
    accounts.set_password_with_token(conn, accounts.issue_token(conn, uid, "invite"), PW)
    assert owner_seed(_key)(conn, key_id) == ("active", None)
    accounts.set_password_with_token(
        conn, accounts.issue_token(conn, uid, "reset"), "pw-new-0123456789"
    )
    assert owner_seed(_key)(conn, key_id) == ("revoked", "password_reset")
    accounts.check_password(conn, uid, "pw-new-0123456789")
    with pytest.raises(accounts.InvalidCredentials):
        accounts.check_password(conn, uid, PW)


@requires_db
def test_expired_and_magic_tokens_cannot_set_passwords(conn):
    u = accounts.create_account(conn, email="e@example.com")
    expired = accounts.issue_token(conn, u["user_id"], "reset")
    conn.execute(
        sa.text(
            "UPDATE agents_memory.auth_tokens SET expires_at = now() - interval '1 second' WHERE user_id = :u"
        ),
        {"u": u["user_id"]},
    )
    magic = accounts.issue_token(conn, u["user_id"], "magic")
    for token in (expired, magic, "amt_unknown"):
        with pytest.raises(accounts.InvalidToken):
            accounts.set_password_with_token(conn, token, PW)


@requires_db
def test_password_change_revokes_sessions(conn):
    u = accounts.create_account(conn, email="c@example.com", password=PW)
    old = accounts.login(conn, "c@example.com", PW)["access_token"]
    reset = accounts.issue_token(conn, u["user_id"], "reset")
    magic = accounts.issue_token(conn, u["user_id"], "magic")
    accounts.set_password(conn, u["user_id"], "pw-new-0123456789")
    assert accounts.verify_session(conn, old) is None
    for token, purpose in (
        (reset, "reset"),
        (magic, "magic"),
    ):  # open links die with the old password
        with pytest.raises(accounts.InvalidToken):
            accounts.consume_token(conn, token, (purpose,))
    assert accounts.login(conn, "c@example.com", "pw-new-0123456789")["user_id"] == u["user_id"]


@requires_db
def test_claim_backfilled_pending_row(conn):
    accounts.ensure_pending(conn, "sub-legacy-1")
    accounts.ensure_pending(conn, "sub-legacy-1")  # idempotent
    assert (
        accounts.create_account(conn, email="l@example.com", user_id="sub-legacy-1")["user_id"]
        == "sub-legacy-1"
    )
    with pytest.raises(accounts.EmailTaken):
        accounts.create_account(conn, email="L@example.com")
    with pytest.raises(accounts.AccountNotFound):  # already claimed: email is no longer NULL
        accounts.create_account(conn, email="other@example.com", user_id="sub-legacy-1")


@requires_db
def test_ensure_by_email_creates_pending_once(conn):
    uid, created = accounts.ensure_by_email(conn, "new@example.com")
    assert created and accounts.ensure_by_email(conn, "NEW@example.com") == (uid, False)
    assert accounts.exists(conn, uid) is True
    assert accounts.lookup(conn, [uid, "nobody"]) == {
        uid: {"email": "new@example.com", "status": "pending", "language": None}
    }


@requires_db
def test_session_cap_keeps_newest_ten(conn):
    u = accounts.create_account(conn, email="s@example.com", password=PW)
    first, _ = accounts.open_session(conn, u["user_id"])
    rest = [
        accounts.open_session(conn, u["user_id"])[0]
        for _ in range(accounts.MAX_SESSIONS_PER_ACCOUNT)
    ]
    assert accounts.verify_session(conn, first) is None
    assert all(accounts.verify_session(conn, t) for t in rest)


@requires_db
def test_invite_link_lives_14_days_in_both_issuers(conn):
    from agents_memory.memory import auth_links

    u = accounts.create_account(conn, email="ttl@example.com")
    accounts.issue_token(conn, u["user_id"], "invite")
    auth_links.issue_token(conn, user_id=u["user_id"], purpose="invite")
    days = (
        conn.execute(
            sa.text(
                "SELECT extract(epoch FROM expires_at - created_at) / 86400 FROM agents_memory.auth_tokens"
                " WHERE user_id = :u AND purpose = 'invite'"
            ),
            {"u": u["user_id"]},
        )
        .scalars()
        .all()
    )
    assert len(days) == 2 and all(round(float(d)) == 14 for d in days)
