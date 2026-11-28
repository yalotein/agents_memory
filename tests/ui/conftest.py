"""Playwright fixtures for the browser suite against a live gateway (``AM_UI_E2E=1``).

Credentials come from the environment only (``AM_UI_OWNER_KEY``, ``AM_UI_MEMBER_KEY``,
``AM_UI_EMPTY_KEY``: personal keys minted with ``am --profile local --as <name> keys create``;
the empty one belongs to an account with no notes and no documents) and are never printed.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parents[2]
WEB = ROOT / "agents_memory" / "memory" / "web"


def locale(lang: str) -> dict:
    return json.loads((WEB / "locales" / f"{lang}.json").read_text())


@pytest.fixture(scope="session")
def ui_base_url() -> str:
    return os.environ.get("AM_UI_BASE_URL", "http://127.0.0.1:18081").rstrip("/")


@pytest.fixture(scope="session")
def owner_key() -> str:
    return os.environ.get("AM_UI_OWNER_KEY") or pytest.fail("AM_UI_OWNER_KEY is not set")


@pytest.fixture(scope="session")
def member_key() -> str:
    return os.environ.get("AM_UI_MEMBER_KEY") or pytest.fail("AM_UI_MEMBER_KEY is not set")


def _client(base: str, key: str) -> httpx.Client:
    return httpx.Client(base_url=base, headers={"Authorization": f"Bearer {key}"}, timeout=30)


@pytest.fixture
def seeded_team(ui_base_url, owner_key, member_key):
    """A fresh team owned by the owner key with the member key's account as member; deleted afterwards."""
    name = f"UI team {secrets.token_hex(3)}"
    with _client(ui_base_url, owner_key) as owner, _client(ui_base_url, member_key) as member:
        me = member.get("/am/v1/me")
        me.raise_for_status()
        made = owner.post("/am/v1/teams", json={"name": name})
        made.raise_for_status()
        team_id = made.json()["team_id"]
        try:
            invited = owner.post(
                f"/am/v1/teams/{team_id}/members",  # an existing account: 202 invite
                json={"user_id": me.json()["user_id"], "role": "member"},
            )
            invited.raise_for_status()
            member.post(f"/am/v1/invites/{invited.json()['invite_id']}/accept").raise_for_status()
            yield {
                "team_id": team_id,
                "name": name,
                "member_user_id": me.json()["user_id"],
                "member_label": me.json().get("email") or me.json()["user_id"],
            }
        finally:
            owner.request("DELETE", f"/am/v1/teams/{team_id}", json={"confirm_name": name})


def _tool(client: httpx.Client, name: str, **arguments) -> dict:
    response = client.post(f"/am/v1/tools/{name}", json=arguments)
    response.raise_for_status()
    return response.json()


@pytest.fixture
def seeded_document(ui_base_url, owner_key, seeded_team):
    """One text file uploaded to the seeded team's dataset: ``{document_id, name}`` (needs RAGFlow)."""
    name = f"ui-doc-{secrets.token_hex(3)}.txt"
    with _client(ui_base_url, owner_key) as owner:
        made = _tool(
            owner,
            "upload_document",
            filename=name,
            content="UI fixture text.",
            workspace_id=seeded_team["team_id"],
        )
    document = made.get("document") or pytest.fail(f"upload degraded: {made.get('reason')}")
    return {
        "document_id": document["document_id"],
        "name": document["name"],
        "team_id": seeded_team["team_id"],
    }


@pytest.fixture
def seeded_viewer_documents(ui_base_url, owner_key, seeded_team, tmp_path):
    """A one-page text PDF and a ``.txt`` in the seeded team, never parsed (no embedding cost)."""
    from scripts.acceptance.builders import build_pdf

    build_pdf(tmp_path / "viewer.pdf", ["alpha beta gamma delta", "The viewer annotation fixture."])
    tag, team = secrets.token_hex(3), seeded_team["team_id"]
    with _client(ui_base_url, owner_key) as owner:
        pdf = _tool(
            owner,
            "upload_document",
            filename=f"ui-viewer-{tag}.pdf",
            workspace_id=team,
            content_base64=base64.b64encode((tmp_path / "viewer.pdf").read_bytes()).decode(),
        )
        txt = _tool(
            owner,
            "upload_document",
            filename=f"ui-viewer-{tag}.txt",
            workspace_id=team,
            content="alpha beta gamma delta\nThe viewer annotation fixture.\n",
        )
    ids = [
        (made.get("document") or pytest.fail(f"upload degraded: {made.get('reason')}"))[
            "document_id"
        ]
        for made in (pdf, txt)
    ]
    return {"pdf_id": ids[0], "txt_id": ids[1]}


@pytest.fixture
def seeded_annotations(ui_base_url, owner_key, member_key, seeded_document):
    """An owner team row, a member team row and a member private row on the seeded document."""
    tag = secrets.token_hex(3)
    doc = {
        "document_id": seeded_document["document_id"],
        "workspace_id": seeded_document["team_id"],
    }
    with _client(ui_base_url, owner_key) as owner, _client(ui_base_url, member_key) as member:
        _tool(owner, "create_annotation", body=f"owner team {tag}", visibility="team", **doc)
        _tool(member, "create_annotation", body=f"member team {tag}", visibility="team", **doc)
        _tool(
            member, "create_annotation", body=f"member private {tag}", visibility="private", **doc
        )
    return {"member_private_body": f"member private {tag}", **seeded_document}


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright  # a missing package is an error, not a skip

    with sync_playwright() as p:
        launched = p.chromium.launch()
        yield launched
        launched.close()


@pytest.fixture
def ui_page(browser, ui_base_url):
    """``ui_page(lang, theme, key)``: a new context in that language and theme, signed in with ``key`` if given."""
    contexts = []

    def make(lang: str, theme: str, key: str | None):
        context = browser.new_context(locale="zh-CN" if lang == "zh" else "en-US")
        contexts.append(context)
        lng = "zh-Hans" if lang == "zh" else "en"
        context.add_init_script(
            f"localStorage.setItem('lng', {json.dumps(lng)});"
            f"localStorage.setItem('ragflow-ui-theme', {json.dumps(theme)});"
        )
        page = context.new_page()
        page.goto(f"{ui_base_url}/workbench#/signin")
        if key:
            words = locale(lang)
            page.get_by_text(words["signin.useKey"]).click()
            page.get_by_label(words["signin.key"]).fill(key)
            page.get_by_role("button", name=words["signin.keySubmit"]).click()
            page.wait_for_url("**#/workspaces")
            page.get_by_role("heading", name=words["workspaces.title"], exact=True).wait_for()
        return page

    yield make
    for context in contexts:
        context.close()


@pytest.fixture
def operator_link(ui_base_url):
    """``operator_link(purpose)``: a one-time link for a fresh pending account, printed with MAIL_BACKEND=none."""
    email = f"ui-{secrets.token_hex(4)}@example.test"
    env = {
        **os.environ,
        "MAIL_BACKEND": "none",
        "AM_PUBLIC_URL": ui_base_url,
        "AM_AUTH_LINK_BASE": "",
    }
    am = [sys.executable, "-m", "agents_memory.memory.cli", "--profile", "local"]
    subprocess.run(
        [*am, "admin", "users", "create", "--email", email],
        check=True,
        env=env,
        capture_output=True,
    )

    def make(purpose: str) -> str:
        out = subprocess.run(
            [*am, "accounts", "link", email, "--purpose", purpose],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )
        return out.stdout.strip().splitlines()[-1]

    return make


@pytest.fixture
def shot():
    """``shot(page, name)``: a PNG under ``AM_UI_SHOT_DIR`` (default ``docs/review/<today>-ui-rescue/``)."""
    folder = Path(
        os.environ.get("AM_UI_SHOT_DIR")
        or ROOT / "docs" / "review" / f"{datetime.now(UTC).date()}-ui-rescue"
    )

    def take(page, name: str) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.png"
        page.screenshot(path=str(path), full_page=True)
        return path

    return take
