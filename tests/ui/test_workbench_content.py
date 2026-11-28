"""Annotations, Memory and Access keys screens in a real browser (live gateway + RAGFlow; ``AM_UI_E2E=1``)."""

import json
import os
import re
from pathlib import Path

import httpx
import pytest

if os.environ.get("AM_UI_E2E") != "1":
    pytest.skip("browser suite: set AM_UI_E2E=1 with the live stack up", allow_module_level=True)
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e
BASE = os.environ.get("AM_UI_BASE_URL", "http://127.0.0.1:18081").rstrip("/")
OWNER = os.environ.get("AM_UI_OWNER_KEY")
MEMBER = os.environ.get("AM_UI_MEMBER_KEY")
EMPTY_KEY = os.environ.get("AM_UI_EMPTY_KEY")
LOCALES = Path(__file__).parents[2] / "agents_memory" / "memory" / "web" / "locales"
LOCALE = {lang: json.loads((LOCALES / f"{lang}.json").read_text()) for lang in ("en", "zh")}


def annotations_in(page, team_id):
    page.goto(f"{BASE}/workbench#/annotations")
    page.get_by_role("combobox", name="Workspaces").select_option(team_id)
    page.get_by_role("table").wait_for()


def test_annotation_form_has_no_raw_id_or_json_inputs(ui_page, seeded_document):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/annotations")
    page.get_by_role("combobox", name="Workspaces").select_option(seeded_document["team_id"])
    expect(page.get_by_role("combobox", name="Document")).to_contain_text(seeded_document["name"])
    page.get_by_role("button", name="New annotation").click()
    dlg = page.get_by_role("dialog")
    assert seeded_document["name"] in dlg.locator("select[name=document]").inner_text()
    assert dlg.locator("[name=document_id], [name=locator], textarea[name=json]").count() == 0


def test_delete_only_on_own_rows_and_owner_sees_team_rows(ui_page, seeded_annotations):
    # seeded: owner team row, member team row, member private row
    member = ui_page("en", "light", MEMBER)
    annotations_in(member, seeded_annotations["team_id"])
    owner = ui_page("en", "dark", OWNER)
    annotations_in(owner, seeded_annotations["team_id"])
    expect(member.get_by_role("button", name="Delete…")).to_have_count(2)  # own team + own private
    expect(owner.get_by_role("button", name="Delete…")).to_have_count(2)  # own + member's team row
    assert seeded_annotations["member_private_body"] not in owner.content()


def test_key_plaintext_shown_once_behind_saved_it(ui_page):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/keys")
    page.get_by_role("button", name="Create key…").click()
    page.get_by_label("Name").fill("ui-once")
    page.get_by_role("dialog").get_by_role("button", name="Create key…").click()
    assert page.locator("dialog.once input[readonly]").first.input_value().startswith("sk_am_")
    page.keyboard.press("Escape")  # the dialog closes only on "I saved it"
    expect(page.locator("dialog.once[open]")).to_have_count(1)
    page.get_by_role("button", name="I saved it").click()
    expect(page.locator("dialog.once")).to_have_count(0)
    assert "sk_am_" not in page.content()
    with httpx.Client(
        base_url=BASE, headers={"Authorization": f"Bearer {OWNER}"}, timeout=30
    ) as owner:
        for key in owner.get("/am/v1/keys?limit=200").json()["keys"]:
            if key["label"] == "ui-once":
                owner.delete(f"/am/v1/keys/{key['key_id']}")


def test_forget_by_id_removes_the_note(ui_page):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/memory")
    page.get_by_role("button", name="Add note").click()
    page.get_by_label("Text").fill("ui-forget-probe")
    page.get_by_role("dialog").get_by_role("button", name="Add note").click()
    row = page.get_by_role("row", name=re.compile("ui-forget-probe"))
    row.get_by_role("button", name="Delete…").click()
    page.get_by_role("dialog").get_by_role("button", name="Delete…").click()
    expect(page.get_by_text("ui-forget-probe")).to_have_count(0)


def test_investigations_tab_is_read_only(ui_page):
    page = ui_page("en", "light", OWNER)
    page.goto(f"{BASE}/workbench#/memory")
    page.get_by_role("link", name="Investigations", exact=True).click()
    page.get_by_text(LOCALE["en"]["memory.readOnly"]).wait_for()
    assert page.get_by_role("region").locator("form, input, textarea").count() == 0


@pytest.mark.parametrize(
    "lang,theme", [("en", "light"), ("en", "dark"), ("zh", "light"), ("zh", "dark")]
)
def test_empty_states_are_localized(ui_page, shot, lang, theme):  # a fresh personal workspace
    page = ui_page(lang, theme, EMPTY_KEY or pytest.fail("AM_UI_EMPTY_KEY is not set"))
    page.goto(f"{BASE}/workbench#/annotations")
    expect(page.get_by_text(LOCALE[lang]["annotations.noDocuments"])).to_have_count(1)
    page.goto(f"{BASE}/workbench#/memory")
    expect(page.get_by_text(LOCALE[lang]["memory.empty"])).to_have_count(1)
    shot(page, f"memory-empty-{lang}-{theme}")
