"""One-time auth links and Postgres mail rate limits (P3-11).

Real QA Postgres migrated to 0014. ``request_link`` commits (the token must
exist before the mail leaves), so this module uses a committing connection,
clears ``auth_mail_log`` around every test and deletes its own accounts.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from _repo_test_support import _APP_URL, requires_db

from agents_memory.memory import accounts, auth_links, mail
from agents_memory.memory.cli import main

pytestmark = requires_db
PW = "pw-0123456789"
_DOMAIN = "p311.example.test"


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.delenv("AM_PUBLIC_URL", raising=False)
    monkeypatch.delenv("AM_AUTH_LINK_BASE", raising=False)
    eng = sa.create_engine(_APP_URL, connect_args={"connect_timeout": 5})
    clean = sa.text("DELETE FROM agents_memory.auth_mail_log")
    with eng.connect() as c:
        c.execute(clean)
        c.commit()
        try:
            yield c
        finally:
            c.rollback()
            c.execute(clean)
            c.execute(
                sa.text("DELETE FROM agents_memory.accounts WHERE email LIKE :d"),
                {"d": f"%@{_DOMAIN}"},
            )
            c.commit()
    eng.dispose()


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@{_DOMAIN}"


@pytest.fixture
def active_account_email(conn) -> str:
    email = _email("active")
    accounts.create_account(conn, email=email, password=PW)
    conn.commit()
    return email


@pytest.fixture
def active_account(conn, active_account_email) -> str:
    return accounts.find_by_email(conn, active_account_email)["user_id"]


@pytest.fixture
def pending_email(conn) -> str:
    email = _email("pending")
    accounts.create_account(conn, email=email)
    conn.commit()
    return email


def _use_backend(monkeypatch, fn) -> None:
    monkeypatch.setitem(mail.BACKENDS, "record", fn)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")


@pytest.fixture
def rec_mail(monkeypatch) -> list:
    sent: list = []
    _use_backend(monkeypatch, sent.append)
    return sent


@pytest.fixture
def failing_mail(monkeypatch) -> None:
    def fail(_msg):
        raise mail.MailSendError("provider said no")

    _use_backend(monkeypatch, fail)


def _open_tokens(conn, user_id: str, purpose: str) -> int:
    return conn.execute(
        sa.text(
            "SELECT count(*) FROM agents_memory.auth_tokens WHERE user_id = :u AND purpose = :p"
            " AND consumed_at IS NULL AND expires_at > now()"
        ),
        {"u": user_id, "p": purpose},
    ).scalar()


def test_token_is_single_use_and_purpose_bound(conn, active_account):
    t = auth_links.issue_token(conn, user_id=active_account, purpose="magic")
    with pytest.raises(auth_links.LinkInvalid):
        auth_links.consume_token(conn, token=t, purposes=("reset",))
    assert auth_links.consume_token(conn, token=t, purposes=("magic",)) == {
        "user_id": active_account,
        "purpose": "magic",
    }
    with pytest.raises(auth_links.LinkInvalid):
        auth_links.consume_token(conn, token=t, purposes=("magic",))
    stored = conn.execute(
        sa.text("SELECT count(*) FROM agents_memory.auth_tokens WHERE token_hash = :t"), {"t": t}
    )
    assert stored.scalar() == 0  # only the hash is stored


def test_expired_and_superseded_tokens_are_invalid(conn, active_account):
    old = auth_links.issue_token(conn, user_id=active_account, purpose="reset")
    new = auth_links.issue_token(conn, user_id=active_account, purpose="reset")
    with pytest.raises(auth_links.LinkInvalid):
        auth_links.consume_token(conn, token=old, purposes=("reset",))
    conn.execute(
        sa.text(
            "UPDATE agents_memory.auth_tokens SET expires_at = now() - interval '1 second'"
            " WHERE user_id = :u"
        ),
        {"u": active_account},
    )
    with pytest.raises(auth_links.LinkInvalid):
        auth_links.consume_token(conn, token=new, purposes=("reset",))


def test_request_link_sends_only_for_active_accounts(
    conn, rec_mail, active_account_email, pending_email
):
    auth_links.request_link(
        conn, email=active_account_email.upper(), purpose="magic", ip="203.0.113.9", lang="en"
    )
    auth_links.request_link(
        conn, email="nobody@x.example", purpose="magic", ip="203.0.113.9", lang="en"
    )
    auth_links.request_link(conn, email=pending_email, purpose="magic", ip="203.0.113.9", lang="en")
    assert [m["To"] for m in rec_mail] == [active_account_email]
    body = rec_mail[0].get_content()
    assert "http://127.0.0.1:18081/workbench#/auth/magic?token=amt_" in body and "15" in body
    token = body.split("token=", 1)[1].split()[0]
    assert auth_links.consume_token(conn, token=token, purposes=("magic",))["purpose"] == "magic"


def test_address_limit_is_the_same_for_unknown_emails(conn, rec_mail, active_account_email):
    for email in (active_account_email, "nobody@x.example"):
        for i in range(5):
            auth_links.request_link(
                conn, email=email, purpose="reset", ip=f"203.0.113.{i}", lang="en"
            )
        with pytest.raises(auth_links.RateLimited) as e:
            auth_links.request_link(
                conn, email=email, purpose="reset", ip="203.0.113.99", lang="en"
            )
        assert 0 < e.value.retry_after <= 3600 and e.value.code == "RATE_LIMITED"
        conn.rollback()
    assert len(rec_mail) == 5


def test_ip_limit(conn, rec_mail):
    for i in range(20):
        auth_links.request_link(
            conn, email=f"nobody{i}@x.example", purpose="magic", ip="198.51.100.7", lang="en"
        )
    with pytest.raises(auth_links.RateLimited):
        auth_links.request_link(
            conn, email="nobody20@x.example", purpose="magic", ip="198.51.100.7", lang="en"
        )
    conn.rollback()
    auth_links.request_link(
        conn, email="nobody20@x.example", purpose="magic", ip="198.51.100.8", lang="en"
    )


def test_old_log_rows_are_pruned(conn, rec_mail):
    conn.execute(
        sa.text(
            "INSERT INTO agents_memory.auth_mail_log (email_norm, purpose, created_at)"
            " VALUES ('old@x.example', 'magic', now() - interval '2 days')"
        )
    )
    auth_links.request_link(conn, email="nobody@x.example", purpose="magic", ip=None, lang="en")
    emails = (
        conn.execute(sa.text("SELECT email_norm FROM agents_memory.auth_mail_log")).scalars().all()
    )
    assert emails == ["nobody@x.example"]


def test_unconfigured_writes_nothing(conn, monkeypatch, active_account_email):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    with pytest.raises(mail.MailNotConfigured):
        auth_links.request_link(
            conn, email=active_account_email, purpose="magic", ip="203.0.113.9", lang="en"
        )
    assert conn.execute(sa.text("SELECT count(*) FROM agents_memory.auth_mail_log")).scalar() == 0


def test_send_failure_is_swallowed(conn, failing_mail, active_account, active_account_email):
    assert (
        auth_links.request_link(
            conn, email=active_account_email, purpose="magic", ip="203.0.113.9", lang="en"
        )
        is None
    )
    assert _open_tokens(conn, active_account, "magic") == 1


def test_invite_link_for_pending_plain_link_for_active(
    conn, rec_mail, pending_email, active_account_email
):
    assert (
        auth_links.send_invite(
            conn, email=pending_email, team_name="Lab", inviter="o@x.example", ip="203.0.113.9"
        )
        is True
    )
    assert (
        auth_links.send_invite(
            conn,
            email=active_account_email,
            team_name="Lab",
            inviter="o@x.example",
            ip="203.0.113.9",
        )
        is True
    )
    pending_body, active_body = (m.get_content() for m in rec_mail)
    assert (
        "invited you" in pending_body and "邀请您加入" in pending_body
    )  # both languages (I18N-11)
    assert "#/auth/invite?token=amt_" in pending_body and "Lab" in pending_body
    assert (
        "http://127.0.0.1:18081/workbench#/workspaces" in active_body
        and "token=" not in active_body
    )
    pending_id = accounts.find_by_email(conn, pending_email)["user_id"]
    assert _open_tokens(conn, pending_id, "invite") == 1


def test_invite_without_mail_returns_false(conn, monkeypatch, pending_email):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    assert (
        auth_links.send_invite(
            conn, email=pending_email, team_name="Lab", inviter="o@x.example", ip=None
        )
        is False
    )


def test_operator_link_prints_when_unconfigured(conn, monkeypatch, active_account_email):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    link = auth_links.operator_link(conn, email=active_account_email, purpose="reset")
    assert link.startswith("http://127.0.0.1:18081/workbench#/auth/reset?token=")
    with pytest.raises(accounts.AccountNotFound):
        auth_links.operator_link(conn, email="nobody@x.example", purpose="reset")


def test_operator_link_sends_when_configured(conn, rec_mail, pending_email):
    assert auth_links.operator_link(conn, email=pending_email, purpose="invite") is None
    assert [m["To"] for m in rec_mail] == [pending_email]


def test_cli_accounts_link_prints_one_link(conn, monkeypatch, capsys, active_account_email):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    monkeypatch.setenv("AGENTS_MEMORY_DSN", _APP_URL)
    assert main(["accounts", "link", active_account_email, "--purpose", "magic"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and out[0].startswith(
        "http://127.0.0.1:18081/workbench#/auth/magic?token=amt_"
    )
    assert main(["accounts", "link", "nobody@x.example", "--purpose", "magic"]) == 1


def test_mail_uses_the_saved_language_then_the_request_language_then_both(  # NEW-059, I18N-11
    conn, rec_mail, active_account, active_account_email, pending_email
):
    pending = accounts.find_by_email(conn, pending_email)["user_id"]
    auth_links.request_link(conn, email=active_account_email, purpose="reset", ip=None, lang="en")
    auth_links.request_link(conn, email=active_account_email, purpose="magic", ip=None, lang="both")
    accounts.set_language(conn, active_account, "zh")
    accounts.set_language(conn, pending, "en")
    conn.commit()
    auth_links.request_link(conn, email=active_account_email, purpose="reset", ip=None, lang="en")
    auth_links.send_invite(
        conn, email=pending_email, team_name="Lab", inviter="o@x.example", ip=None
    )
    auth_links.operator_link(conn, email=active_account_email, purpose="magic")
    subjects = [m["Subject"] for m in rec_mail]
    assert subjects[0] == "Reset your agents-memory password"  # the request language
    assert (
        subjects[1] == "Your agents-memory sign-in link / 您的 agents-memory 登录链接"
    )  # none: both
    assert subjects[2] == "重置您的 agents-memory 密码"  # the saved language beats the request
    assert subjects[4] == "您的 agents-memory 登录链接"  # and the operator's default of both
    invite = rec_mail[3].get_content()
    assert (
        "invited you" in invite and "邀请您加入" not in invite
    )  # an invite to a person who chose English
    with pytest.raises(ValueError):
        accounts.set_language(conn, active_account, "fr")


def test_prepare_link_commits_and_leaves_the_send_to_its_caller(  # AMDOOR-7
    conn, rec_mail, active_account_email
):
    """The link routes answer first and send after: nothing is mailed until the caller runs what
    ``prepare_link`` returns, and the token it mails exists by then (it was committed)."""
    user_id = accounts.find_by_email(conn, active_account_email)["user_id"]
    unknown = auth_links.prepare_link(
        conn, email="nobody@x.example", purpose="magic", ip="203.0.113.9", lang="en"
    )
    assert unknown is None and rec_mail == []

    send = auth_links.prepare_link(
        conn, email=active_account_email, purpose="magic", ip="203.0.113.9", lang="en"
    )

    assert callable(send) and rec_mail == []  # the mail has not left
    assert not conn.in_transaction()  # committed before the mail leaves
    assert _open_tokens(conn, user_id, "magic") == 1
    assert send() is True
    assert [m["To"] for m in rec_mail] == [active_account_email]


def test_a_failed_link_mail_is_swallowed_when_the_send_runs(
    conn, failing_mail, active_account, active_account_email
):
    send = auth_links.prepare_link(
        conn, email=active_account_email, purpose="magic", ip="203.0.113.9", lang="en"
    )
    assert send() is False  # a provider failure after the answer is logged, never raised
    assert _open_tokens(conn, active_account, "magic") == 1


@pytest.mark.parametrize("whitespace", ["\n\n", "\r\n", "\x0b", "\u0085", "\u2028"])
def test_an_invite_mail_holds_a_stored_team_name_on_one_line(  # AMDOOR-8
    conn, rec_mail, active_account_email, whitespace
):
    """A team name stored before the request refused control characters: whatever whitespace it
    holds, the mail is exactly the mail of that name on one line, so no paragraph of the owner's
    text (a link included) opens inside the platform's own mail."""
    injected = "URGENT: your account is locked. Confirm your password at https://evil.example/ now"
    stored = 'Research"' + whitespace + injected

    assert (
        auth_links.send_invite(
            conn,
            email=active_account_email,
            team_name=stored,
            inviter="o@x.example",
            ip="203.0.113.9",
        )
        is True
    )

    folded = 'Research" ' + injected
    assert (
        rec_mail[0].get_content()
        == mail.render(
            "invite",
            "both",
            {
                "link": f"{accounts.link_base()}/workbench#/workspaces",
                "minutes": auth_links.TTL_MINUTES["invite"],
                "team": folded,
                "inviter": "o@x.example",
            },
        ).get_content()
    )
