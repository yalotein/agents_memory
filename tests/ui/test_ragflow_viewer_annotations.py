"""Annotations inside the RAGFlow PDF and text viewers in a real browser (live gateway + RAGFlow; ``AM_UI_E2E=1``).

Uses the standalone viewer route ``/document/<id>?ext=pdf|txt``: it renders the same leaf previewers
as the chunk page without a parsed document, so the run spends no embedding tokens.
"""

import os

import httpx
import pytest

if os.environ.get("AM_UI_E2E") != "1":
    pytest.skip("browser suite: set AM_UI_E2E=1 with the live stack up", allow_module_level=True)
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e
HIGHLIGHTS = "() => CSS.highlights.get('am-annotation')?.size ?? 0"


def _enter(page, base, team_id):
    r = page.request.put(
        f"{base}/workbench/session",
        data={"workspace_id": team_id},
        headers={"X-AM-Workbench": "1", "Origin": base},
    )
    assert r.status == 200


def _rpc(base, key, tool, **args):
    return httpx.post(
        f"{base}/am/v1/tools/{tool}",
        json=args,
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
    ).json()


def _delete_all(base, key, team_id, doc_id):
    for row in _rpc(base, key, "list_annotations", workspace_id=team_id, document_id=doc_id)[
        "annotations"
    ]:
        if row.get("can_delete"):
            _rpc(
                base,
                key,
                "delete_annotation",
                workspace_id=team_id,
                annotation_id=row["annotation_id"],
            )


def _drag(page, box):
    """A real mouse selection across ``box`` (the previewers listen for mouseup and selectionchange)."""
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 1, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 1, y, steps=8)
    page.mouse.up()


def _annotate(page, comment):
    page.wait_for_timeout(600)  # react-pdf-highlighter debounces the selection by 500 ms
    page.get_by_role("button", name="Annotate", exact=True).click()
    popover = page.locator(".am-annotations-popover")
    popover.get_by_label("Comment").fill(comment)
    with page.expect_response(lambda r: r.url.endswith("/am/v1/tools/create_annotation")) as saved:
        popover.get_by_role("button", name="Save").click()
    assert saved.value.status == 200
    expect(popover).to_have_count(0)


def test_owner_annotates_pdf_and_highlight_survives_reload(
    ui_page, ui_base_url, owner_key, seeded_team, seeded_viewer_documents
):
    page = ui_page("en", "light", owner_key)
    _enter(page, ui_base_url, seeded_team["team_id"])
    try:
        page.goto(f"{ui_base_url}/document/{seeded_viewer_documents['pdf_id']}?ext=pdf")
        span = page.locator(".textLayer span").filter(has_text="alpha").first
        span.wait_for(timeout=30000)
        _drag(page, span.bounding_box())
        _annotate(page, "pdf-note")
        expect(page.locator(".Highlight__part").first).to_be_visible()
        page.reload()
        part = page.locator(".Highlight__part").first
        part.wait_for(timeout=30000)
        part.hover()
        expect(page.locator(".Highlight__popup")).to_have_text("pdf-note")
    finally:
        _delete_all(
            ui_base_url, owner_key, seeded_team["team_id"], seeded_viewer_documents["pdf_id"]
        )


def test_text_note_reanchors_after_reload(
    ui_page, ui_base_url, owner_key, seeded_team, seeded_viewer_documents
):
    page = ui_page("en", "dark", owner_key)
    _enter(page, ui_base_url, seeded_team["team_id"])
    try:
        page.goto(f"{ui_base_url}/document/{seeded_viewer_documents['txt_id']}?ext=txt")
        page.locator("pre").filter(has_text="beta").wait_for(timeout=30000)
        page.locator("pre").evaluate(
            "(el) => { const t = el.firstChild, i = t.data.indexOf('beta'); const r = document.createRange();"
            " r.setStart(t, i); r.setEnd(t, i + 4); const s = getSelection(); s.removeAllRanges(); s.addRange(r);"
            " el.dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); }"
        )
        _annotate(page, "txt-note")
        page.reload()
        page.locator("pre").filter(has_text="beta").wait_for(timeout=30000)
        page.wait_for_function(f"({HIGHLIGHTS})() === 1", timeout=20000)
        assert page.evaluate("[...CSS.highlights.get('am-annotation')][0].toString()") == "beta"
    finally:
        _delete_all(
            ui_base_url, owner_key, seeded_team["team_id"], seeded_viewer_documents["txt_id"]
        )


def test_member_cannot_delete_owner_team_note_and_owner_can_delete_member_note(
    ui_page, ui_base_url, owner_key, member_key, seeded_team, seeded_viewer_documents
):
    team, doc = seeded_team["team_id"], seeded_viewer_documents["txt_id"]
    _rpc(
        ui_base_url,
        owner_key,
        "create_annotation",
        workspace_id=team,
        document_id=doc,
        quote="alpha",
        body="owner-note",
        visibility="team",
    )
    _rpc(
        ui_base_url,
        member_key,
        "create_annotation",
        workspace_id=team,
        document_id=doc,
        quote="gamma",
        body="member-note",
        visibility="team",
    )
    try:
        member = ui_page("en", "light", member_key)
        _enter(member, ui_base_url, team)
        member.goto(f"{ui_base_url}/document/{doc}?ext=txt")
        member.get_by_role("button", name="Annotations", exact=True).click()
        own_row = member.get_by_role("listitem").filter(has_text="owner-note")
        own_row.wait_for(timeout=20000)
        assert own_row.get_by_role("button", name="Delete…").count() == 0
        expect(
            member.get_by_role("listitem")
            .filter(has_text="member-note")
            .get_by_role("button", name="Delete…")
        ).to_have_count(1)

        owner = ui_page("en", "light", owner_key)
        _enter(owner, ui_base_url, team)
        owner.goto(f"{ui_base_url}/document/{doc}?ext=txt")
        owner.get_by_role("button", name="Annotations", exact=True).click()
        owner.get_by_role("listitem").filter(has_text="member-note").get_by_role(
            "button", name="Delete…"
        ).click()
        dialog = owner.get_by_role("alertdialog")
        expect(dialog).to_contain_text("audit log")
        dialog.get_by_role("button", name="Delete", exact=True).click()
        expect(owner.get_by_role("status").filter(has_text="Annotation deleted")).to_have_count(1)
        expect(owner.get_by_text("member-note")).to_have_count(0)
    finally:
        _delete_all(ui_base_url, owner_key, team, doc)
        _delete_all(ui_base_url, member_key, team, doc)


def test_zh_keyboard_path_creates_a_note(
    ui_page, ui_base_url, member_key, seeded_team, seeded_viewer_documents
):
    page = ui_page("zh", "light", member_key)
    _enter(page, ui_base_url, seeded_team["team_id"])
    try:
        page.goto(f"{ui_base_url}/document/{seeded_viewer_documents['txt_id']}?ext=txt")
        toggle = page.get_by_role("button", name="批注", exact=True)
        toggle.focus()
        page.keyboard.press("Enter")
        new = page.get_by_role("button", name="新建批注", exact=True)
        new.focus()
        page.keyboard.press("Enter")
        panel = page.get_by_role("region", name="批注")
        panel.get_by_label("评论").fill("kbd-note")
        panel.get_by_role("button", name="保存", exact=True).press("Enter")
        expect(page.get_by_role("status").filter(has_text="批注已保存")).to_have_count(1)
        expect(page.get_by_text("kbd-note")).to_have_count(1)
    finally:
        _delete_all(
            ui_base_url, member_key, seeded_team["team_id"], seeded_viewer_documents["txt_id"]
        )
