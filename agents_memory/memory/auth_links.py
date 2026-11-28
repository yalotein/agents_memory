"""One-time auth links and mail rate limits (P3-11, owner decisions 7, 21 and 22).

Tokens are ``agents_memory.auth_tokens`` rows keyed by sha256 (the plaintext
is only ever in the emailed or operator-printed link, inside the URL fragment,
so it never reaches server logs or a Referer). Mail requests are counted in
``agents_memory.auth_mail_log``: Postgres, not process memory, so the limits
hold across workers and restarts. Every request is logged whether or not the
email has an account, so the 429 point does not reveal who has one.

Links and tokens are never logged and never returned over HTTP; only
:func:`operator_link` (local CLI, host DSN) returns one.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Literal

import sqlalchemy as sa
from sqlalchemy import text

from agents_memory.auth.apikey import hash_key

from . import accounts, mail

logger = logging.getLogger(__name__)

SCHEMA = accounts.SCHEMA
TTL_MINUTES = {k: v // 60 for k, v in accounts._TTL.items()}  # one source: accounts.*_TTL_S
PER_ADDRESS_PER_HOUR, PER_IP_PER_HOUR = 5, 20


class RateLimited(Exception):
    code = "RATE_LIMITED"

    def __init__(self, retry_after: int):
        super().__init__(f"too many mail requests; retry after {retry_after}s")
        self.retry_after = retry_after


class LinkInvalid(accounts.InvalidToken):
    """Unknown, used, expired or wrong-purpose one-time token."""

    code = "LINK_INVALID"


def issue_token(conn: sa.Connection, *, user_id: str, purpose: str) -> str:
    """A new one-time token; older open tokens of the same user and purpose are voided."""
    if purpose not in TTL_MINUTES:
        raise ValueError(f"unknown token purpose: {purpose}")
    conn.execute(
        text(
            f"UPDATE {SCHEMA}.auth_tokens SET consumed_at = now()"
            " WHERE user_id = :u AND purpose = :p AND consumed_at IS NULL"
        ),
        {"u": user_id, "p": purpose},
    )
    return accounts._new_token(
        conn, user_id, purpose, accounts.TOKEN_PREFIX, TTL_MINUTES[purpose] * 60
    )[0]


def consume_token(conn: sa.Connection, *, token: str, purposes: tuple[str, ...]) -> dict:
    """``{user_id, purpose}`` of a live token, marked used in one UPDATE; else LinkInvalid."""
    row = conn.execute(
        text(f"""UPDATE {SCHEMA}.auth_tokens SET consumed_at = now()
                 WHERE token_hash = :h AND purpose = ANY(:p) AND purpose <> 'session'
                   AND consumed_at IS NULL AND expires_at > now() RETURNING user_id, purpose"""),
        {"h": hash_key(str(token)), "p": list(purposes)},
    ).first()
    if row is None:
        raise LinkInvalid()
    return {"user_id": row.user_id, "purpose": row.purpose}


def link_for(purpose: str, token: str) -> str:
    """The Workbench link; the token sits in the fragment."""
    return f"{accounts.link_base()}/workbench#/auth/{purpose}?token={token}"


def check_and_log(conn: sa.Connection, *, email: str, ip: str | None, purpose: str) -> None:
    """Count the last hour per address (and per IP unless None); raise RateLimited or log the request."""
    norm = accounts.normalize_email(email)
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:e))"), {"e": norm})
    checks = [("email_norm = :v", norm, PER_ADDRESS_PER_HOUR)]
    if ip is not None:
        checks.append(("ip = CAST(:v AS inet)", ip, PER_IP_PER_HOUR))
    for where, value, limit in checks:
        row = conn.execute(
            text(f"""
            SELECT count(*) AS n,
                   ceil(extract(epoch FROM min(created_at) + interval '1 hour' - now()))::int AS retry
            FROM {SCHEMA}.auth_mail_log WHERE {where} AND created_at > now() - interval '1 hour'"""),
            {"v": value},
        ).one()
        if row.n >= limit:
            raise RateLimited(min(max(row.retry or 1, 1), 3600))
    conn.execute(
        text(
            f"INSERT INTO {SCHEMA}.auth_mail_log (email_norm, ip, purpose) VALUES (:e, CAST(:ip AS inet), :p)"
        ),
        {"e": norm, "ip": ip, "p": purpose},
    )
    conn.execute(
        text(f"DELETE FROM {SCHEMA}.auth_mail_log WHERE created_at < now() - interval '1 day'")
    )


def _send(to: str, template: str, lang: str, params: dict) -> bool:
    try:
        mail.send_mail(to, template, lang, params)
    except mail.MailSendError as exc:  # the message names the provider failure, never the link
        logger.warning("auth mail (%s) was not sent: %s", template, exc)
        return False
    return True


def prepare_link(
    conn: sa.Connection,
    *,
    email: str,
    purpose: Literal["magic", "reset"],
    ip: str | None,
    lang: str,
) -> Callable[[], bool] | None:
    """Prepare a magic or reset link: commit its log row and token; return the mail to send
    afterwards, or ``None`` when the address has no active account (the same silence).

    In the reader's saved language, else ``lang`` (the request's, or ``both``). The send is
    returned and not run: the route answers first and sends after, because a provider round
    trip inside the request made the answer late for an active account only, which told who
    has one. The log row and token are committed before the mail leaves, so a mailed link
    always exists; the send needs nothing from ``conn``.
    """
    if purpose not in ("magic", "reset"):
        raise ValueError(f"unknown link purpose: {purpose}")
    if not mail.mail_configured():
        raise mail.MailNotConfigured("mail is not configured")
    check_and_log(conn, email=email, ip=ip, purpose=purpose)
    acct = accounts.find_by_email(conn, email)
    token = (
        issue_token(conn, user_id=acct["user_id"], purpose=purpose)
        if acct and acct["status"] == "active"
        else None
    )
    conn.commit()
    if token is None:
        return None
    message = {"link": link_for(purpose, token), "minutes": TTL_MINUTES[purpose]}
    return lambda: _send(acct["email"], purpose, acct["language"] or lang, message)


def request_link(
    conn: sa.Connection,
    *,
    email: str,
    purpose: Literal["magic", "reset"],
    ip: str | None,
    lang: str,
) -> None:
    """Mail a magic or reset link to an active account; unknown emails get the same silence.

    The library form of :func:`prepare_link`: the mail is sent before this returns, so this
    is for callers that have no one waiting on an answer. The HTTP routes answer first.
    """
    send = prepare_link(conn, email=email, purpose=purpose, ip=ip, lang=lang)
    if send is not None:
        send()


def send_invite(
    conn: sa.Connection, *, email: str, team_name: str, inviter: str, ip: str | None
) -> bool:
    """Mail a team invite: a set-password link for a pending account, the workspaces page for an active one.

    In the reader's saved language, else both: the reader did not ask for it (I18N-11).

    Returns ``mail_sent``; RateLimited propagates. Commits before sending, like :func:`request_link`.
    """
    if not mail.mail_configured():
        return False
    check_and_log(conn, email=email, ip=ip, purpose="invite")
    acct = accounts.find_by_email(conn, email)
    link = None
    if acct is not None and acct["status"] == "pending":
        link = link_for("invite", issue_token(conn, user_id=acct["user_id"], purpose="invite"))
    elif acct is not None and acct["status"] == "active":
        link = f"{accounts.link_base()}/workbench#/workspaces"
    conn.commit()
    if link is None:
        return False
    params = {
        "link": link,
        "minutes": TTL_MINUTES["invite"],
        # One line: whitespace in a stored name (a line break, a separator character) cannot
        # open a paragraph of the owner's text inside the platform's own mail.
        "team": " ".join(team_name.split()),
        "inviter": inviter,
    }
    return _send(acct["email"], "invite", acct["language"] or "both", params)


def operator_link(
    conn: sa.Connection, *, email: str, purpose: str, lang: str = "both"
) -> str | None:
    """Issue a link for an existing account: mail it (None) when mail is configured, else return it.

    In the reader's saved language, else ``lang`` (both unless the operator names one).

    AccountNotFound for a missing or disabled account, or a magic link for a non-active one.
    A MailSendError propagates so the operator sees the failure.
    """
    acct = accounts.find_by_email(conn, email)
    if (
        acct is None
        or acct["status"] == "disabled"
        or (purpose == "magic" and acct["status"] != "active")
    ):
        raise accounts.AccountNotFound(email)
    configured = mail.mail_configured()
    if configured:
        check_and_log(conn, email=acct["email"], ip=None, purpose=purpose)
    link = link_for(purpose, issue_token(conn, user_id=acct["user_id"], purpose=purpose))
    if not configured:
        return link
    conn.commit()
    params = {
        "link": link,
        "minutes": TTL_MINUTES[purpose],
        "team": "agents-memory",
        "inviter": "The operator",
    }
    mail.send_mail(acct["email"], purpose, acct["language"] or lang, params)
    return None
