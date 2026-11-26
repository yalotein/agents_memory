"""The link routes answer before the mail is sent (final review AMDOOR-7).

``POST /am/v1/auth/magic-link`` and ``/auth/password-reset`` answer 202 for every address, but
the mail used to be sent inside the request, and only for an active account: the provider round
trip made that answer late, which told who has an account. The route now prepares the link
(commits it), answers, and sends in a background task.

No database: ``auth_links.prepare_link`` is replaced by a stand-in that notes when the route
prepares a link and returns a send that notes when it runs. A pure-ASGI spy, innermost in the
app, notes when the route's own answer has been sent on; Starlette runs background tasks only
after that, so the order is exact and needs no clock.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agents_memory.memory import auth_links
from agents_memory.platform import app_routes_auth
from agents_memory.platform.error_handlers import add_error_handlers

ACTIVE = "known@example.invalid"
ROUTES = ["/am/v1/auth/magic-link", "/am/v1/auth/password-reset"]


class AnswerSpy:
    """Pure ASGI, innermost: notes when the route's answer has been sent on."""

    def __init__(self, app, events: list[str]) -> None:
        self.app = app
        self.events = events

    async def __call__(self, scope, receive, send) -> None:
        async def noted(message):
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                self.events.append("answer")

        await self.app(scope, receive, noted)


@contextmanager
def _stand_in_store() -> Iterator[None]:
    yield None  # no database: prepare_link itself is replaced below


def _never():
    raise AssertionError("the link routes take no credential")


@pytest.fixture
def events(monkeypatch) -> list[str]:
    monkeypatch.setenv("MAIL_BACKEND", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("MAIL_FROM", "am <no@x.example>")
    seen: list[str] = []

    def prepare(conn, *, email, purpose, ip, lang):
        seen.append("prepared")
        if email != ACTIVE:  # no active account: nothing to send, the same silence
            return None

        def send():
            seen.append("mail")
            return True

        return send

    monkeypatch.setattr(auth_links, "prepare_link", prepare)
    monkeypatch.setattr(app_routes_auth, "_no_context", _stand_in_store)
    return seen


@pytest.mark.parametrize("path", ROUTES)
@pytest.mark.parametrize("email", [ACTIVE, "unknown@example.invalid"])
def test_the_answer_is_sent_before_the_mail(events: list[str], path: str, email: str) -> None:
    app = FastAPI()
    app.add_middleware(AnswerSpy, events=events)  # added first, so it sits innermost
    add_error_handlers(app)
    app.include_router(
        app_routes_auth.create_router(
            personal_identity=_never, failures=app_routes_auth.LoginThrottle()
        ),
        prefix="/am/v1",
    )

    response = TestClient(app).post(path, json={"email": email})

    assert response.status_code == 202 and response.content == b"{}"
    assert events == ["prepared", "answer"] + (["mail"] if email == ACTIVE else [])
