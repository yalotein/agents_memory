"""Mail adapter (P3-11): templates, backend dispatch, Resend and SMTP transports.

No database. The providers are external, so Resend is recorded through
``mail._TRANSPORT`` (an ``httpx.MockTransport``) and SMTP through a fake class.
"""

from __future__ import annotations

import json

import httpx
import pytest

from agents_memory.memory import mail

_PARAMS = {"link": "https://x/l", "minutes": 15, "team": "T", "inviter": "a@b.c"}


@pytest.fixture(autouse=True)
def _mail_env(monkeypatch):
    for name in (
        "MAIL_BACKEND",
        "MAIL_FROM",
        "RESEND_API_KEY",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)


def _resend_recorder(monkeypatch, *, status: int, body: dict) -> list[httpx.Request]:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(mail, "_TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setenv("MAIL_BACKEND", "resend")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    return calls


def _fake_smtp(monkeypatch) -> list[str]:
    order: list[str] = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("smtp.x.example", 587, 10)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context):
            order.append("starttls")

        def login(self, user, password):
            order.append("login")

        def send_message(self, msg):
            order.append("send_message")

    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("MAIL_BACKEND", "smtp")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")
    monkeypatch.setenv("SMTP_HOST", "smtp.x.example")
    monkeypatch.setenv("SMTP_USERNAME", "u")
    monkeypatch.setenv("SMTP_PASSWORD", "p")
    return order


def test_every_template_renders_in_both_languages():
    for t in ("invite", "reset", "magic"):
        for lang in ("en", "zh-CN"):
            m = mail.render(t, lang, _PARAMS)
            assert "https://x/l" in m.get_content() and m["Subject"] and "$" not in m.get_content()
    zh_tw = mail.render("magic", "zh-TW", {"link": "l", "minutes": 15})["Subject"]
    assert zh_tw == mail.render("magic", "zh", {"link": "l", "minutes": 15})["Subject"]
    assert zh_tw != mail.render("magic", "fr", {"link": "l", "minutes": 15})["Subject"]
    with pytest.raises(KeyError):
        mail.render("invite", "en", {"link": "l", "minutes": 15})
    both = mail.render("invite", "both", _PARAMS)  # I18N-11: English first, then Chinese
    assert (
        both["Subject"].startswith("You have been invited")
        and "agents-memory" in both["Subject"].split(" / ")[1]
    )
    body = both.get_content()
    assert body.index("invited you") < body.index("邀请您加入") and body.count("https://x/l") == 2


def test_recording_backend_receives_message(monkeypatch):
    sent = []
    monkeypatch.setitem(mail.BACKENDS, "record", sent.append)
    monkeypatch.setenv("MAIL_BACKEND", "record")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")
    mail.send_mail("u@x.example", "reset", "en", {"link": "https://x/r", "minutes": 60})
    assert [(m["To"], m["From"]) for m in sent] == [("u@x.example", "am <no@x.example>")]


def test_none_raises_mail_not_configured(monkeypatch):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    with pytest.raises(mail.MailNotConfigured) as e:
        mail.send_mail("u@x.example", "magic", "en", {"link": "l", "minutes": 15})
    assert e.value.code == "MAIL_NOT_CONFIGURED"


def test_incomplete_backend_is_not_configured(monkeypatch):
    monkeypatch.setenv("MAIL_BACKEND", "resend")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")
    assert mail.mail_configured() is False  # no RESEND_API_KEY
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    assert mail.mail_configured() is True


def test_resend_posts_json_with_bearer(monkeypatch):
    calls = _resend_recorder(monkeypatch, status=200, body={"id": "e1"})
    mail.send_mail("u@x.example", "magic", "en", {"link": "l", "minutes": 15})
    req = calls[-1]
    assert str(req.url) == "https://api.resend.com/emails"
    assert req.headers["authorization"] == "Bearer re_test" and json.loads(req.content)["to"] == [
        "u@x.example"
    ]


def test_resend_error_raises(monkeypatch):
    _resend_recorder(monkeypatch, status=422, body={"message": "domain not verified"})
    with pytest.raises(mail.MailSendError):
        mail.send_mail("u@x.example", "magic", "en", {"link": "l", "minutes": 15})


def test_smtp_starttls_before_login(monkeypatch):
    order = _fake_smtp(monkeypatch)
    mail.send_mail("u@x.example", "reset", "en", {"link": "l", "minutes": 60})
    assert order == ["starttls", "login", "send_message"]


def test_test_send_unconfigured_exits_4(monkeypatch, capsys):
    monkeypatch.setenv("MAIL_BACKEND", "none")
    assert mail.main(["--test-send", "delivered@resend.dev"]) == 4
    assert "error: mail is not configured [MAIL_NOT_CONFIGURED]" in capsys.readouterr().err
