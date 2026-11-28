"""Login scenario: native sign-in errors, sign-out, magic links and disable, live (O5-F10..F12, F17).

Setup creates ``acc-<nonce>@example.invalid`` (``delivered+<nonce>@resend.dev`` under
``MAIL_BACKEND=resend``) with a random password through the platform DSN; cleanup
deletes the account (cascading its tokens) and its mail-log rows through the owner DSN.
Evidence holds codes and counts only.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping

import sqlalchemy as sa

from agents_memory.memory import accounts, auth_links, db
from agents_memory.memory.error_catalog import CATALOG
from scripts.acceptance import stack
from scripts.acceptance.kit import Ctx, assert_loopback_qa, check, envelope_problems, http

REQUIRES = ("AGENTS_MEMORY_DSN",)
SCHEMA = "agents_memory"
# Columns that hold a user id; accounts/auth_tokens are the only tables sign-in may write.
USER_COLUMN_RE = re.compile(r"^(user_id|sub|tenant|account_id|\w+_sub|\w+_user_id|\w+_by)$")
ALLOWED_TABLES = frozenset({"accounts", "auth_tokens", "schema_migrations"})


def _code(resp) -> str | None:
    try:
        return (resp.json().get("error") or {}).get("code")
    except ValueError:
        return None


def _envelope_ok(resp, code: str, status: int) -> bool:
    try:
        body = resp.json()
    except ValueError:
        return False
    return not envelope_problems(resp.status_code, body, code=code, status_expected=status)


def _rows_outside_accounts(conn: sa.Connection, user_id: str) -> int:
    cols = conn.execute(
        sa.text(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = :s"
            " AND data_type IN ('text', 'character varying', 'uuid')"
        ),
        {"s": SCHEMA},
    ).all()
    total = 0
    for table, column in cols:
        if table not in ALLOWED_TABLES and USER_COLUMN_RE.match(column):
            total += conn.execute(
                sa.text(f'SELECT count(*) FROM {SCHEMA}."{table}" WHERE "{column}"::text = :u'),
                {"u": user_id},
            ).scalar()
    return total


def _magic_links(ctx: Ctx, base: str, emails: list[str], mail_backend: str) -> tuple[bool, str]:
    """Both addresses get the same answer: 202 ``{}``, 429 with Retry-After, or 503 without mail."""
    resps = [http(ctx, "POST", f"{base}/am/v1/auth/magic-link", json={"email": e}) for e in emails]
    statuses = {r.status_code for r in resps}
    if statuses == {202}:
        return all(r.json() == {} for r in resps), "sent"
    if statuses == {429}:
        return all(
            _code(r) == "RATE_LIMITED" and r.headers.get("Retry-After", "").isdigit() for r in resps
        ), "rate_limited"
    if statuses == {503}:
        return all(_code(r) == "MAIL_NOT_CONFIGURED" for r in resps), "skipped"
    return False, "mismatch"


def _scenario(
    ctx: Ctx,
    base: str,
    eng: sa.Engine,
    owner: sa.Engine,
    user_id: str,
    email: str,
    password: str,
    unknown: str,
    mail_backend: str,
) -> dict:
    sign_in = f"{base}/am/v1/auth/session"
    wrong = http(ctx, "POST", sign_in, json={"email": email, "password": password[::-1]})
    message_ok = (
        _envelope_ok(wrong, "INVALID_CREDENTIALS", 401)
        and wrong.json()["error"]["message"] == CATALOG["INVALID_CREDENTIALS"]["en"]
    )
    check(
        ctx,
        "login.wrong_password",
        message_ok and email not in wrong.text,
        status=wrong.status_code,
    )

    right = http(ctx, "POST", sign_in, json={"email": email, "password": password})
    token = right.json().get("access_token", "") if right.status_code == 200 else ""
    ctx.secrets.add(token)
    me = http(ctx, "GET", f"{base}/am/v1/me", bearer=token)
    method = me.json().get("auth_method") if me.status_code == 200 else None
    check(
        ctx,
        "login.session",
        right.status_code == 200 and method == "session",
        status=right.status_code,
        me_status=me.status_code,
    )

    out = http(ctx, "DELETE", sign_in, bearer=token)
    after = http(ctx, "GET", f"{base}/am/v1/me", bearer=token)
    check(
        ctx,
        "login.sign_out",
        out.status_code == 204 and after.status_code == 401,
        status=out.status_code,
        after_status=after.status_code,
    )

    same, mail = _magic_links(ctx, base, [email, unknown], mail_backend)
    check(
        ctx,
        "login.magic_link_same_answer",
        same and (mail_backend != "none" or mail == "skipped"),
        mail=mail,
    )

    with owner.begin() as conn:  # minted in-process through the owner DSN, never over HTTP
        link = auth_links.operator_link(conn, email=email, purpose="magic")
    link_token = (link or "").partition("token=")[2]
    ctx.secrets.add(link_token)
    redeem = f"{base}/am/v1/auth/magic-link/redeem"
    first = http(ctx, "POST", redeem, json={"token": link_token})
    ctx.secrets.add(first.json().get("access_token", "") if first.status_code == 200 else "")
    second = http(ctx, "POST", redeem, json={"token": link_token})
    check(
        ctx,
        "login.operator_link_once",
        bool(link_token) and first.status_code == 200 and _envelope_ok(second, "LINK_INVALID", 400),
        status=first.status_code,
        again=second.status_code,
    )

    with eng.begin() as conn:
        accounts.disable(conn, user_id)
    disabled = http(ctx, "POST", sign_in, json={"email": email, "password": password})
    check(
        ctx,
        "login.disabled",
        _envelope_ok(disabled, "ACCOUNT_DISABLED", 403),
        status=disabled.status_code,
    )

    with owner.connect() as conn:
        rows = _rows_outside_accounts(conn, user_id)
    check(ctx, "login.mints_nothing", rows == 0, rows=rows)
    return {"mail": mail}


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    owner_dsn = env.get("AGENTS_MEMORY_MIGRATE_DSN") or env["AGENTS_MEMORY_DSN"]
    assert_loopback_qa(env["AGENTS_MEMORY_DSN"], "AGENTS_MEMORY_DSN")
    assert_loopback_qa(owner_dsn, "AGENTS_MEMORY_MIGRATE_DSN")
    # The backend the booted platform sees (its env is allowlisted), not the operator's shell.
    mail_backend = (
        (stack.child_env("platform", {}, base=env).get("MAIL_BACKEND") or "none").strip().lower()
    )
    email = (
        f"delivered+{ctx.nonce}@resend.dev"
        if mail_backend == "resend"
        else f"acc-{ctx.nonce}@example.invalid"
    )
    unknown = f"acc-{ctx.nonce}-x@example.invalid"
    password = secrets.token_urlsafe(18)  # 24 characters
    ctx.secrets.add(password)
    eng, owner = db.create_engine(env["AGENTS_MEMORY_DSN"]), db.create_engine(owner_dsn)
    facts: dict = {"config": {"mail_backend": mail_backend}}
    try:
        with eng.begin() as conn:
            user_id = accounts.create_account(conn, email=email, password=password)["user_id"]
        facts |= _scenario(
            ctx, urls["platform"], eng, owner, user_id, email, password, unknown, mail_backend
        )
    finally:
        with owner.begin() as conn:
            conn.execute(sa.text(f"DELETE FROM {SCHEMA}.accounts WHERE email = :e"), {"e": email})
            conn.execute(
                sa.text(f"DELETE FROM {SCHEMA}.auth_mail_log WHERE email_norm = ANY(:e)"),
                {"e": [email, unknown]},
            )
            residue = conn.execute(
                sa.text(
                    f"SELECT (SELECT count(*) FROM {SCHEMA}.accounts WHERE email = ANY(:e))"
                    f" + (SELECT count(*) FROM {SCHEMA}.auth_mail_log WHERE email_norm = ANY(:e))"
                ),
                {"e": [email, unknown]},
            ).scalar()
        eng.dispose()
        owner.dispose()
    check(ctx, "login.cleanup", residue == 0, residue=residue)
    return {**facts, "residue": residue}
