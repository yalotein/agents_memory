"""A team's name reaches the platform's own mail, so what it may hold is bounded (AMDOOR-8).

The invite mail substitutes the stored display name into its plain-text body. A name with line
breaks let a team owner put a paragraph of their own text, a link included, into a mail the
platform sends from its sender. ``POST /am/v1/teams`` now refuses control characters; the send
folds whatever whitespace a name stored before this rule still holds onto one line
(``agents_memory/memory/test_auth_links.py``).
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agents_memory.platform import app_routes_teams
from agents_memory.platform.app_routes_teams import CreateTeamRequest
from agents_memory.platform.error_handlers import add_error_handlers

INJECTED = 'Research"\n\nURGENT: your account is locked. Confirm your password at https://evil.example/ now'


@pytest.mark.parametrize(
    "name",
    [
        INJECTED,
        "line\n",
        "\nline",
        "two\r\nlines",
        "a\rb",
        "a\x0bb",
        "a\x0cc",
        "a\tb",
        "a\x00b",
        "a\x7fb",
        "a\x1fb",
    ],
)
def test_a_team_name_holds_no_control_character(name: str) -> None:
    with pytest.raises(ValidationError):
        CreateTeamRequest(name=name)


@pytest.mark.parametrize("name", ["Research", "研究 小组", "R&D (2026)", "a" * 256])
def test_an_ordinary_team_name_is_accepted(name: str) -> None:
    assert CreateTeamRequest(name=name).name == name


def _store_is_never_reached():
    raise AssertionError("validation must refuse the name before any store call")


@pytest.fixture
def client() -> TestClient:
    """The real teams router over a store that fails loudly when it is reached."""
    app = FastAPI()
    add_error_handlers(app)
    app.include_router(
        app_routes_teams.create_router(
            engine=_store_is_never_reached,
            index=_store_is_never_reached,
            personal_identity=lambda: (None, {}),
        ),
        prefix="/am/v1",
    )
    return TestClient(app, raise_server_exceptions=False)


def test_a_team_name_with_line_breaks_is_refused_before_the_store_is_reached(
    client: TestClient,
) -> None:
    response = client.post("/am/v1/teams", json={"name": INJECTED})

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"] == {"fields": [{"field": "name", "reason": "string_pattern_mismatch"}]}
    assert "evil.example" not in response.text  # the refused value is never echoed


def test_an_ordinary_team_name_passes_validation(client: TestClient) -> None:
    response = client.post("/am/v1/teams", json={"name": "Research"})

    assert response.status_code == 500  # the stand-in store raised: validation let it through
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
