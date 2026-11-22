"""Sign in, Workspaces and Team screens in a real browser (live gateway; ``AM_UI_E2E=1``)."""

import json
import os
import secrets
from pathlib import Path

import pytest

if os.environ.get("AM_UI_E2E") != "1":
    pytest.skip("browser suite: set AM_UI_E2E=1 with the live stack up", allow_module_level=True)
import playwright.sync_api  # noqa: F401  # with AM_UI_E2E=1 a missing playwright is an error, not a skip

from agents_memory.memory.error_catalog import CATALOG

pytestmark = pytest.mark.e2e
BASE = os.environ.get("AM_UI_BASE_URL", "http://127.0.0.1:18081").rstrip("/")
OWNER = os.environ.get("AM_UI_OWNER_KEY")
MEMBER = os.environ.get("AM_UI_MEMBER_KEY")
LOCALES = Path(__file__).parents[2] / "agents_memory" / "memory" / "web" / "locales"
T = {lang: json.loads((LOCALES / f"{lang}.json").read_text()) for lang in ("en", "zh")}
PW = f"ui-{secrets.token_urlsafe(12)}"


def test_console_is_absent(ui_page):
    page = ui_page("en", "light", OWNER)
    assert page.locator("#workspace-tools, [data-group], [name=api_key]").count() == 0


def test_remove_dialog_names_the_member(ui_page, seeded_team):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/teams/{seeded_team['team_id']}")
    page.get_by_role("button", name="Remove…").click()
    assert seeded_team["member_label"] in page.get_by_role("dialog").inner_text()
    assert page.evaluate("document.activeElement.textContent") == "Cancel"


def test_leave_shows_only_on_own_row(ui_page, seeded_team):  # member's view: exactly one Leave team
    page = ui_page("en", "dark", MEMBER)
    page.goto(f"{BASE}/workbench#/teams/{seeded_team['team_id']}")
    page.get_by_role("heading", name=seeded_team["name"]).wait_for()
    assert page.get_by_role("button", name="Leave team").count() == 1


def test_last_owner_message_in_zh(ui_page, seeded_team):
    page = ui_page("zh", "light", OWNER)
    page.goto(f"{BASE}/workbench#/teams/{seeded_team['team_id']}")
    page.get_by_role("button", name="退出团队").click()
    page.get_by_role("dialog").get_by_role("button", name="退出").click()
    assert (
        page.get_by_role("alert").inner_text().endswith(CATALOG["LAST_OWNER"]["zh"])
    )  # after the word 错误


def test_document_title_in_zh(ui_page, shot):
    page = ui_page("zh", "dark", OWNER)
    assert page.title() == "agents-memory · 空间"
    shot(page, "workspaces-zh-dark")


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_reset_link_sets_password_en_zh(ui_page, operator_link, lang):  # MAIL_BACKEND=none
    page = ui_page(lang, "light", None)
    page.goto(operator_link("reset"))
    page.get_by_label(T[lang]["signin.newPassword"]).wait_for()
    assert "token=" not in page.url  # replaceState dropped it
    page.get_by_label(T[lang]["signin.newPassword"]).fill(PW)
    page.get_by_label(T[lang]["signin.confirmPassword"]).fill(PW)
    page.get_by_role("button", name=T[lang]["signin.setPassword"]).click()
    page.wait_for_url("**#/workspaces")
