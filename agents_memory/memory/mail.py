"""Mail transport for invites, password resets and magic links (P3-11, owner decision 22).

``MAIL_BACKEND`` picks ``resend`` (HTTPS API) or ``smtp`` (STARTTLS only);
``none``, unset, unknown or incomplete settings raise :class:`MailNotConfigured`
and nothing is sent. Templates are plain text with fixed subjects, so no
header or HTML injection is possible. This module never logs a message body,
because bodies carry one-time links.

    python -m agents_memory.memory.mail --test-send <to>
"""

from __future__ import annotations

import argparse
import os
import smtplib
import ssl
import sys
from collections.abc import Callable
from email.message import EmailMessage
from importlib.resources import files
from string import Template

import httpx

RESEND_URL = "https://api.resend.com/emails"
EXIT_MAIL_NOT_CONFIGURED = 4
_TRANSPORT: httpx.BaseTransport | None = None  # test seam: an httpx.MockTransport
_REQUIRED = {"resend": ("RESEND_API_KEY",), "smtp": ("SMTP_HOST",)}


class MailNotConfigured(Exception):
    code = "MAIL_NOT_CONFIGURED"


class MailSendError(Exception):
    """Provider non-2xx or SMTP failure; logged, never shown to callers."""


def _send_resend(msg: EmailMessage) -> None:
    payload = {
        "from": str(msg["From"]),
        "to": [str(msg["To"])],
        "subject": str(msg["Subject"]),
        "text": msg.get_content(),
    }
    headers = {"Authorization": f"Bearer {os.environ.get('RESEND_API_KEY', '')}"}
    try:
        with httpx.Client(transport=_TRANSPORT, timeout=10) as client:
            resp = client.post(RESEND_URL, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise MailSendError(f"resend request failed: {type(exc).__name__}") from exc
    if not resp.is_success:
        raise MailSendError(f"resend returned HTTP {resp.status_code}")


def _send_smtp(msg: EmailMessage) -> None:
    # shortcut: STARTTLS only, no implicit TLS on 465; add it when an operator's relay needs it.
    user = os.environ.get("SMTP_USERNAME", "")
    try:
        with smtplib.SMTP(
            os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or 587), timeout=10
        ) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if user:
                smtp.login(user, os.environ.get("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise MailSendError(f"smtp send failed: {type(exc).__name__}") from exc


BACKENDS: dict[str, Callable[[EmailMessage], None]] = {"resend": _send_resend, "smtp": _send_smtp}


def _backend() -> str:
    return os.environ.get("MAIL_BACKEND", "none").strip().lower()


def mail_configured() -> bool:
    """MAIL_BACKEND names a backend, MAIL_FROM is set, and the backend's own settings are set."""
    name = _backend()
    return (
        name in BACKENDS
        and bool(os.environ.get("MAIL_FROM"))
        and all(os.environ.get(var) for var in _REQUIRED.get(name, ()))
    )


def _parts(template: str, lang: str, params: dict) -> tuple[str, str]:
    raw = (files(__package__) / "mail_templates" / f"{template}.{lang}.txt").read_text(
        encoding="utf-8"
    )
    subject_line, _, body = raw.partition("\n\n")
    return subject_line.removeprefix("Subject:").strip(), Template(body).substitute(params)


def render(template: str, lang: str, params: dict) -> EmailMessage:
    """Subject and body of ``<template>.<en|zh>.txt``; ``both`` joins the two, English first.

    A missing param raises KeyError."""
    langs = (
        ("en", "zh")
        if lang == "both"
        else ("zh" if str(lang or "").lower().startswith("zh") else "en",)
    )
    parts = [_parts(template, one, params) for one in langs]
    msg = EmailMessage()
    msg["Subject"] = " / ".join(subject for subject, _ in parts)
    msg.set_content("\n\n---\n\n".join(body for _, body in parts))
    return msg


def send_mail(to: str, template: str, lang: str, params: dict) -> None:
    """Render and send one message; MailNotConfigured or MailSendError on failure."""
    if not mail_configured():
        raise MailNotConfigured("mail is not configured")
    msg = render(template, lang, params)
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = to
    BACKENDS[_backend()](msg)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents_memory.memory.mail")
    parser.add_argument(
        "--test-send", metavar="TO", required=True, help="Send the magic-link template to TO."
    )
    args = parser.parse_args(argv)
    try:
        send_mail(
            args.test_send,
            "magic",
            "en",
            {"link": "https://example.invalid/test-link", "minutes": 15},
        )
    except MailNotConfigured:
        print("error: mail is not configured [MAIL_NOT_CONFIGURED]", file=sys.stderr)
        return EXIT_MAIL_NOT_CONFIGURED
    except MailSendError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"sent via {_backend()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
