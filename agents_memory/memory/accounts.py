"""Native accounts (0014, owner decisions 7 and 21).

Email + scrypt password hash in ``agents_memory.accounts``; sessions and
one-time links (invite, reset, magic) are ``agents_memory.auth_tokens`` rows
keyed by the sha256 of a high-entropy token, so the plaintext is never
stored and every token is revocable server-side. Sign-up is invite or
operator only: nothing here is reachable without a token or the host DSN.

Every function runs on the caller's connection and never commits, so a
route or CLI verb commits (or rolls back) its whole action at once.
Unknown email, pending account and wrong password are one error
(:class:`InvalidCredentials`), so login never reveals who was invited.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import unicodedata
import uuid
from datetime import datetime
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import text

from agents_memory.auth.apikey import hash_key

from . import rls

SCHEMA = "agents_memory"
SESSION_TTL_S = 8 * 3600
INVITE_TTL_S = 14 * 86400  # contract invites.create: 14 days; the one source for invite links
RESET_TTL_S = 3600
MAGIC_TTL_S = 900
MAX_SESSIONS_PER_ACCOUNT = 10
PASSWORD_MIN, PASSWORD_MAX = 12, 256
SESSION_PREFIX = "ams_"
TOKEN_PREFIX = "amt_"
PUBLIC_URL_ENV = "AM_PUBLIC_URL"
AUTH_LINK_BASE_ENV = "AM_AUTH_LINK_BASE"
DEFAULT_PUBLIC_URL = "http://127.0.0.1:18081"

_TTL = {"invite": INVITE_TTL_S, "reset": RESET_TTL_S, "magic": MAGIC_TTL_S}
# OWASP scrypt baseline; the parameters live in each hash so they can be raised later.
_N, _R, _P, _DKLEN = 2**15, 8, 3, 32
_MAXMEM = 64 * 2**20
_HASH_SLOTS = threading.BoundedSemaphore(4)  # each hash holds 32 MiB


class InvalidCredentials(Exception):
    """Unknown email, pending account or wrong password: one answer (no enumeration)."""


class AccountDisabled(Exception):
    """The password verified but the account is disabled."""


class InvalidToken(Exception):
    """Unknown, expired, used or wrong-purpose one-time token."""


class EmailTaken(Exception):
    """Another account already uses this email."""


class WeakPassword(ValueError):
    """Password length outside PASSWORD_MIN..PASSWORD_MAX."""


class AccountNotFound(LookupError):
    """No (claimable) account for the given user id or email."""


def normalize_email(email: str) -> str:
    """NFC + casefold + strip; ValueError unless one '@' with text on both sides, <= 254 chars."""
    value = unicodedata.normalize(
        "NFC", unicodedata.normalize("NFC", str(email)).strip().casefold()
    )
    local, at, domain = value.partition("@")
    if not at or not local or not domain or "@" in domain or len(value) > 254:
        raise ValueError("invalid email address")
    return value


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    with _HASH_SLOTS:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=_MAXMEM
        )


def _check_length(password: str) -> None:
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise WeakPassword(f"password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters")


def hash_password(password: str) -> str:
    """Return ``scrypt$N$r$p$<b64 salt16>$<b64 dk32>`` for a 12..256 character password."""
    _check_length(password)
    salt = os.urandom(16)
    dk = _scrypt(password, salt, _N, _R, _P, _DKLEN)
    b64 = base64.b64encode
    return f"scrypt${_N}${_R}${_P}${b64(salt).decode()}${b64(dk).decode()}"


# Verifying a missing hash still costs one scrypt, so timing does not reveal unknown emails.
_DUMMY_HASH = f"scrypt${_N}${_R}${_P}${base64.b64encode(bytes(16)).decode()}${base64.b64encode(bytes(32)).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    """Constant-time check; ``None`` verifies against a fixed dummy hash and returns False."""
    try:
        scheme, n, r, p, salt, dk = (stored or _DUMMY_HASH).split("$")
        expected = base64.b64decode(dk)
        got = _scrypt(str(password), base64.b64decode(salt), int(n), int(r), int(p), len(expected))
    except (ValueError, TypeError):
        return False
    return scheme == "scrypt" and stored is not None and hmac.compare_digest(got, expected)


def _row(conn: sa.Connection, where: str, params: dict[str, Any]):
    return conn.execute(
        text(
            f"SELECT user_id, email, password_hash, status, language FROM {SCHEMA}.accounts WHERE {where}"
        ),
        params,
    ).first()


def find_by_email(conn: sa.Connection, email: str) -> dict | None:
    """``{user_id, email, status, language}`` for a normalized email, or None."""
    row = _row(conn, "email = :e", {"e": normalize_email(email)})
    return (
        None
        if row is None
        else {
            "user_id": row.user_id,
            "email": row.email,
            "status": row.status,
            "language": row.language,
        }
    )


def create_account(
    conn: sa.Connection, *, email: str, password: str | None = None, user_id: str | None = None
) -> dict:
    """Claim a backfilled pending row (``user_id``) or insert a new uuid4 account.

    Without a password the account stays ``pending`` (the caller issues an invite).
    """
    norm = normalize_email(email)
    if password is not None:
        _check_length(password)
    if find_by_email(conn, norm) is not None:
        raise EmailTaken(norm)
    if user_id is not None:
        uid = conn.execute(
            text(
                f"UPDATE {SCHEMA}.accounts SET email = :e WHERE user_id = :u AND email IS NULL"
                " AND status = 'pending' RETURNING user_id"
            ),
            {"e": norm, "u": user_id},
        ).scalar()
        if uid is None:
            raise AccountNotFound(user_id)
    else:
        uid = conn.execute(
            text(
                f"INSERT INTO {SCHEMA}.accounts (user_id, email) VALUES (:u, :e)"
                " ON CONFLICT DO NOTHING RETURNING user_id"
            ),
            {"u": str(uuid.uuid4()), "e": norm},
        ).scalar()
        if uid is None:  # lost a race for the same email
            raise EmailTaken(norm)
    if password is not None:
        set_password(conn, uid, password)
    return {
        "user_id": uid,
        "email": norm,
        "status": "active" if password is not None else "pending",
    }


def ensure_pending(conn: sa.Connection, user_id: str) -> None:
    """Make sure ``user_id`` has an account row (pending, no email) - idempotent."""
    conn.execute(
        text(
            f"INSERT INTO {SCHEMA}.accounts (user_id) VALUES (:u) ON CONFLICT (user_id) DO NOTHING"
        ),
        {"u": user_id},
    )


def ensure_by_email(conn: sa.Connection, email: str) -> tuple[str, bool]:
    """``(user_id, created)``; an unknown email becomes a new pending account."""
    norm = normalize_email(email)
    found = find_by_email(conn, norm)
    if found is not None:
        return found["user_id"], False
    uid = conn.execute(
        text(
            f"INSERT INTO {SCHEMA}.accounts (user_id, email) VALUES (:u, :e)"
            " ON CONFLICT DO NOTHING RETURNING user_id"
        ),
        {"u": str(uuid.uuid4()), "e": norm},
    ).scalar()
    if uid is None:
        return find_by_email(conn, norm)["user_id"], False
    return uid, True


def exists(conn: sa.Connection, user_id: str) -> bool:
    """True for an ``active`` or ``pending`` account; disabled or missing is False."""
    return (
        _row(conn, "user_id = :u AND status IN ('active', 'pending')", {"u": user_id}) is not None
    )


def lookup(conn: sa.Connection, user_ids: list[str]) -> dict[str, dict]:
    """``{user_id: {email, status, language}}`` for the known ids, in one query."""
    rows = conn.execute(
        text(
            f"SELECT user_id, email, status, language FROM {SCHEMA}.accounts WHERE user_id = ANY(:ids)"
        ),
        {"ids": list(user_ids)},
    ).all()
    return {r.user_id: {"email": r.email, "status": r.status, "language": r.language} for r in rows}


def set_language(conn: sa.Connection, user_id: str, language: Literal["en", "zh"]) -> None:
    """Save the language mail uses for this person first (I18N-11); AccountNotFound when there is no row."""
    if language not in ("en", "zh"):
        raise ValueError(f"unknown language: {language}")
    done = conn.execute(
        text(f"UPDATE {SCHEMA}.accounts SET language = :l WHERE user_id = :u RETURNING user_id"),
        {"l": language, "u": user_id},
    ).scalar()
    if done is None:
        raise AccountNotFound(user_id)


def authenticate(conn: sa.Connection, email: str, password: str) -> dict:
    """``{user_id, email}``; the password is checked before the status is looked at."""
    try:
        row = _row(conn, "email = :e", {"e": normalize_email(email)})
    except ValueError:
        row = None
    if not verify_password(password, row.password_hash if row is not None else None):
        raise InvalidCredentials()
    if row.status == "disabled":
        raise AccountDisabled()
    if row.status != "active":
        raise InvalidCredentials()
    return {"user_id": row.user_id, "email": row.email}


def _new_token(conn: sa.Connection, user_id: str, purpose: str, prefix: str, ttl_s: int):
    token = prefix + secrets.token_urlsafe(32)
    # clock_timestamp(): several sessions opened in one transaction still order by age.
    expires_at = conn.execute(
        text(
            f"INSERT INTO {SCHEMA}.auth_tokens (token_hash, user_id, purpose, created_at, expires_at)"
            " VALUES (:h, :u, :p, clock_timestamp(), now() + make_interval(secs => :ttl)) RETURNING expires_at"
        ),
        {"h": hash_key(token), "u": user_id, "p": purpose, "ttl": ttl_s},
    ).scalar_one()
    return token, expires_at


def open_session(conn: sa.Connection, user_id: str) -> tuple[str, datetime]:
    """``("ams_..." , expires_at)``; keeps the newest sessions and prunes dead tokens."""
    token, expires_at = _new_token(conn, user_id, "session", SESSION_PREFIX, SESSION_TTL_S)
    conn.execute(
        text(f"""UPDATE {SCHEMA}.auth_tokens SET consumed_at = now()
                 WHERE user_id = :u AND purpose = 'session' AND consumed_at IS NULL AND token_hash NOT IN (
                     SELECT token_hash FROM {SCHEMA}.auth_tokens
                     WHERE user_id = :u AND purpose = 'session' AND consumed_at IS NULL
                     ORDER BY created_at DESC LIMIT :cap)"""),
        {"u": user_id, "cap": MAX_SESSIONS_PER_ACCOUNT},
    )
    conn.execute(
        text(
            f"DELETE FROM {SCHEMA}.auth_tokens WHERE user_id = :u"
            " AND (expires_at < now() - interval '1 day' OR consumed_at < now() - interval '1 day')"
        ),
        {"u": user_id},
    )
    return token, expires_at


def login(conn: sa.Connection, email: str, password: str) -> dict:
    """Authenticate and open a session; the session shape the routes return."""
    who = authenticate(conn, email, password)
    token, expires_at = open_session(conn, who["user_id"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": SESSION_TTL_S,
        "expires_at": expires_at.isoformat(),
        "user_id": who["user_id"],
        "email": who["email"],
        "user": {"id": who["user_id"], "email": who["email"]},
    }


def verify_session(conn: sa.Connection, token: str) -> dict | None:
    """``{user_id, email, language}`` for a live session of an active account, else None."""
    if not isinstance(token, str) or not token.startswith(SESSION_PREFIX):
        return None
    row = conn.execute(
        text(f"""SELECT a.user_id, a.email, a.language FROM {SCHEMA}.auth_tokens t
                 JOIN {SCHEMA}.accounts a ON a.user_id = t.user_id
                 WHERE t.token_hash = :h AND t.purpose = 'session' AND t.consumed_at IS NULL
                   AND t.expires_at > now() AND a.status = 'active'"""),
        {"h": hash_key(token)},
    ).first()
    return (
        None
        if row is None
        else {"user_id": row.user_id, "email": row.email, "language": row.language}
    )


def revoke_session(conn: sa.Connection, token: str) -> bool:
    result = conn.execute(
        text(
            f"UPDATE {SCHEMA}.auth_tokens SET consumed_at = now()"
            " WHERE token_hash = :h AND purpose = 'session' AND consumed_at IS NULL"
        ),
        {"h": hash_key(str(token))},
    )
    return result.rowcount > 0


def issue_token(
    conn: sa.Connection, user_id: str, purpose: Literal["invite", "reset", "magic"]
) -> str:
    """A one-time ``amt_`` link token; only its sha256 is stored."""
    if purpose not in _TTL:
        raise ValueError(f"unknown token purpose: {purpose}")
    return _new_token(conn, user_id, purpose, TOKEN_PREFIX, _TTL[purpose])[0]


def _consume(conn: sa.Connection, token: str, purposes: tuple[str, ...]):
    row = conn.execute(
        text(f"""UPDATE {SCHEMA}.auth_tokens SET consumed_at = now()
                 WHERE token_hash = :h AND purpose = ANY(:p) AND purpose <> 'session'
                   AND consumed_at IS NULL AND expires_at > now() RETURNING user_id, purpose"""),
        {"h": hash_key(str(token)), "p": list(purposes)},
    ).first()
    if row is None:
        raise InvalidToken()
    return row


def consume_token(conn: sa.Connection, token: str, purposes: tuple[str, ...]) -> str:
    """Mark a live token used and return its user_id, atomically; else InvalidToken."""
    return _consume(conn, token, purposes).user_id


def set_password(
    conn: sa.Connection, user_id: str, password: str, *, revoke_keys: bool = False
) -> None:
    """Set the password and activate; revokes sessions and open invite/reset/magic links.

    ``revoke_keys`` (a password reset, MSEC-07) also revokes the user's active keys.
    """
    pw_hash = hash_password(password)
    done = conn.execute(
        text(f"""UPDATE {SCHEMA}.accounts SET password_hash = :h, status = 'active', password_set_at = now()
                 WHERE user_id = :u AND status <> 'disabled' AND email IS NOT NULL RETURNING user_id"""),
        {"h": pw_hash, "u": user_id},
    ).scalar()
    if done is None:
        raise AccountNotFound(user_id)
    conn.execute(
        text(
            f"UPDATE {SCHEMA}.auth_tokens SET consumed_at = now() WHERE user_id = :u"
            " AND consumed_at IS NULL AND purpose IN ('session', 'invite', 'reset', 'magic')"
        ),
        {"u": user_id},
    )
    if revoke_keys:
        _revoke_keys(conn, user_id, "password_reset")


def set_password_with_token(conn: sa.Connection, token: str, password: str) -> str:
    """Redeem an invite or reset link; a weak password leaves the link unused. A reset revokes keys."""
    _check_length(password)
    row = _consume(conn, token, ("invite", "reset"))
    set_password(conn, row.user_id, password, revoke_keys=row.purpose == "reset")
    return row.user_id


def check_password(conn: sa.Connection, user_id: str, password: str) -> None:
    """InvalidCredentials unless ``password`` is the active account's (re-auth before a key mint)."""
    row = _row(conn, "user_id = :u AND status = 'active'", {"u": user_id})
    if not verify_password(password, row.password_hash if row is not None else None):
        raise InvalidCredentials()


def _revoke_keys(conn: sa.Connection, user_id: str, reason: str) -> int:
    """Revoke every active key the user holds or issued; the user's context lets the RLS policy match."""
    with rls.context(conn, tenant=None, user=user_id):
        return conn.execute(
            text(f"""UPDATE {SCHEMA}.api_keys SET status = 'revoked', revoked_at = now(), revoked_reason = :r
                     WHERE (user_id = :u OR sub = :u) AND status = 'active'"""),
            {"u": user_id, "r": reason},
        ).rowcount


def disable(conn: sa.Connection, user_id: str) -> dict:
    """Disable the account and revoke every open token and active key (no re-enable)."""
    if (
        conn.execute(
            text(
                f"UPDATE {SCHEMA}.accounts SET status = 'disabled' WHERE user_id = :u RETURNING user_id"
            ),
            {"u": user_id},
        ).scalar()
        is None
    ):
        raise AccountNotFound(user_id)
    purposes = (
        conn.execute(
            text(
                f"UPDATE {SCHEMA}.auth_tokens SET consumed_at = now()"
                " WHERE user_id = :u AND consumed_at IS NULL RETURNING purpose"
            ),
            {"u": user_id},
        )
        .scalars()
        .all()
    )
    keys = _revoke_keys(conn, user_id, "account_disabled")
    return {"user_id": user_id, "sessions_revoked": purposes.count("session"), "keys_revoked": keys}


def link_base() -> str:
    """Origin of every mailed or printed link: AM_AUTH_LINK_BASE (e.g. the debate origin), else AM_PUBLIC_URL."""
    return (
        os.environ.get(AUTH_LINK_BASE_ENV) or os.environ.get(PUBLIC_URL_ENV) or DEFAULT_PUBLIC_URL
    ).rstrip("/")


def link_for(token: str) -> str:
    """The Workbench set-password link; the token travels only in the URL fragment."""
    return f"{link_base()}/workbench#/password?token={token}"
