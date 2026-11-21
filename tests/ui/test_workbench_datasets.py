"""Workbench Datasets dialog and the Annotations dataset select in a real browser (live gateway + RAGFlow; ``AM_UI_E2E=1``)."""

import json
import os
import secrets
from pathlib import Path

import httpx
import pytest

if os.environ.get("AM_UI_E2E") != "1":
    pytest.skip("browser suite: set AM_UI_E2E=1 with the live stack up", allow_module_level=True)
pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect

from extensions.memory.error_catalog import CATALOG

pytestmark = pytest.mark.e2e
BASE = os.environ.get("AM_UI_BASE_URL", "http://127.0.0.1:18081").rstrip("/")
LOCALES = Path(__file__).parents[2] / "extensions" / "memory" / "web" / "locales"
LOCALE = {lang: json.loads((LOCALES / f"{lang}.json").read_text()) for lang in ("en", "zh")}


def create_dataset(key, team_id, name):
    with httpx.Client(base_url=BASE, headers={"Authorization": f"Bearer {key}"}, timeout=60) as c:
        made = c.post(f"/am/v1/workspaces/{team_id}/datasets", json={"name": name})
        made.raise_for_status()
        return made.json()["dataset_id"]


def open_dialog(page, team, lang="en"):
    page.goto(f"{BASE}/workbench#/workspaces")
    card = page.locator("section.card", has_text=team["name"])
    card.get_by_role("button", name=LOCALE[lang]["datasets.button"]).click()
    dialog = page.get_by_role("dialog")
    dialog.locator("table, .empty").first.wait_for()  # a fresh team has no default dataset until first use
    return dialog


def name_dialog_submit(page, lang, label, value):
    page.get_by_label(LOCALE[lang]["datasets.name"]).fill(value)
    page.locator("dialog").last.get_by_role("button", name=label, exact=True).click()


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_owner_creates_renames_opens_and_deletes(ui_page, seeded_team, owner_key, shot, lang):
    words = LOCALE[lang]
    page = ui_page(lang, "light", owner_key)
    dialog = open_dialog(page, seeded_team, lang)
    name = f"Contracts {secrets.token_hex(2)}"
    dialog.get_by_role("button", name=words["datasets.create"], exact=True).click()
    name_dialog_submit(page, lang, words["datasets.create"], name)
    row = page.locator("dialog tr", has_text=name)
    expect(row).to_have_count(1, timeout=180_000)  # the first write provisions the team's RAGFlow tenant
    expect(page.locator("dialog tr", has_text=words["datasets.default"])).to_have_count(1)  # created first, listed first
    row.get_by_role("button", name=words["datasets.rename"]).click()
    renamed = f"Deals {secrets.token_hex(2)}"
    name_dialog_submit(page, lang, words["datasets.rename"], renamed)
    row = page.locator("dialog tr", has_text=renamed)
    expect(row).to_have_count(1)
    shot(page, f"datasets-dialog-owner-{lang}")
    row.get_by_role("button", name=words["datasets.delete"]).click()
    confirm = page.locator("dialog.confirm").get_by_role("button", name=words["datasets.delete"])
    expect(page.locator("dialog.confirm").get_by_role("button", name=LOCALE[lang]["common.cancel"])).to_be_focused()
    assert confirm.is_disabled()
    page.get_by_label(words["datasets.deleteType"]).fill(renamed)
    confirm.click()
    expect(page.locator("dialog tr", has_text=renamed)).to_have_count(0)
    expect(page.locator("dialog.confirm")).to_have_count(0)


def test_member_sees_list_without_write_buttons(ui_page, seeded_team, member_key, owner_key):
    create_dataset(owner_key, seeded_team["team_id"], f"Member view {secrets.token_hex(2)}")
    page = ui_page("en", "dark", member_key)
    dialog = open_dialog(page, seeded_team)
    expect(dialog.get_by_role("row")).to_have_count(3)  # header, default, named
    expect(dialog.get_by_role("button", name="Open")).to_have_count(2)
    for label in ("Create dataset", "Rename", "Delete dataset…"):
        expect(dialog.get_by_role("button", name=label)).to_have_count(0)


def test_reserved_name_shows_catalog_conflict(ui_page, seeded_team, owner_key):
    page = ui_page("en", "light", owner_key)
    dialog = open_dialog(page, seeded_team)
    dialog.get_by_role("button", name="Create dataset", exact=True).click()
    name_dialog_submit(page, "en", "Create dataset", "General")
    expect(page.locator("dialog").last.get_by_role("alert")).to_have_text(CATALOG["CONFLICT"]["en"])


def test_open_named_dataset_lands_on_its_files(ui_page, seeded_team, owner_key):
    name = f"Openable {secrets.token_hex(2)}"
    named = create_dataset(owner_key, seeded_team["team_id"], name)
    page = ui_page("en", "light", owner_key)
    open_dialog(page, seeded_team)
    page.locator("dialog tr", has_text=name).get_by_role("button", name="Open").click()
    page.wait_for_url(f"**/dataset/files/{named}")
    assert page.url.endswith(f"/dataset/files/{named}")


def test_annotations_dataset_select_filters(ui_page, seeded_team, seeded_document, owner_key, shot):
    name = f"Empty {secrets.token_hex(2)}"
    create_dataset(owner_key, seeded_team["team_id"], name)  # before sign-in, so the directory lists it
    page = ui_page("en", "light", owner_key)
    page.goto(f"{BASE}/workbench#/annotations")
    page.get_by_role("combobox", name="Workspaces").select_option(seeded_team["team_id"])
    picker = page.get_by_role("combobox", name="Dataset")
    expect(picker.locator("option")).to_have_text(["All datasets", "General", name])
    expect(page.get_by_role("combobox", name="Document")).to_contain_text(seeded_document["name"])
    picker.select_option(label=name)
    expect(page.get_by_text(LOCALE["en"]["annotations.noDocuments"])).to_be_visible()
    page.get_by_role("combobox", name="Dataset").select_option(label="General")
    expect(page.get_by_role("combobox", name="Document")).to_contain_text(seeded_document["name"])
    shot(page, "annotations-dataset-select-en")
