"""DB-free checks of the gateway's owner markers and profile rewrite (pure helpers).

The gateway suites that exercise these through HTTP need the QA database (P5-1), so the
unit step of the local gate would otherwise never run them.
"""

from agents_memory.platform.gateway import ownership as own
from agents_memory.platform.gateway.proxy import (
    _profile_nickname,
    _ragflow_language_code,
)


def test_chat_owner_marker_round_trips_and_respects_the_name_limit():
    marker = own.chat_owner_marker("acct-1")
    assert marker != own.chat_owner_marker("acct-2")
    chat = own._add_chat_owner({"name": "Notes", "description": "mine"}, marker)
    assert chat["description"].startswith(marker) and chat["name"] != "Notes"
    assert own._add_chat_owner(dict(chat), marker) == chat  # idempotent
    long_name = "x" * 250
    assert (
        own._add_chat_owner({"name": long_name}, marker)["name"] == long_name
    )  # no room for the suffix
    listed = own.strip_chat_owner({"data": {"chats": [dict(chat), "junk"]}}, marker)
    assert listed["data"]["chats"][0] == {"name": "Notes", "description": "mine"}
    single = own.strip_chat_owner({"data": dict(chat)}, marker)
    assert single["data"] == {"name": "Notes", "description": "mine"}
    other = own._add_chat_owner(
        {"name": "Theirs", "description": ""}, own.chat_owner_marker("acct-2")
    )
    assert (
        own.strip_chat_owner({"data": dict(other)}, marker)["data"] == other
    )  # another owner's marker stays


def test_chat_paths():
    assert own._is_chat_config_path("/chats/abc") and not own._is_chat_config_path(
        "/chats/abc/sessions"
    )
    assert all(
        own._is_chat_path(p)
        for p in ("/chats", "/chats/a/sessions", "/chat/completions", "/openai/a/chat/completions")
    )
    assert not own._is_chat_path("/datasets")


def test_search_scope_ids_rejects_malformed_scope():
    assert own.search_scope_ids({"search_config": {"kb_ids": ["d1"], "doc_ids": []}}) == (
        {"d1"},
        set(),
    )
    assert own.search_scope_ids({"search_config": {"kb_ids": [1]}}) is None
    assert own.search_scope_ids({"search_config": {"kb_ids": "d1"}}) is None
    assert own.search_scope_ids({}) == (set(), set())
    marker = own.workspace_owner_marker("personal", "acct-1")
    record = {"description": f"{marker}\nsaved"}
    assert own.strip_search_owner({"data": {"search_apps": [dict(record)]}}, marker)["data"][
        "search_apps"
    ][0] == {"description": "saved"}
    assert own.strip_search_owner({"data": dict(record)}, marker)["data"] == {
        "description": "saved"
    }


def test_profile_nickname_names_account_and_workspace():
    team = {"account_label": "a@example.test", "workspace_name": "Team A", "workspace_kind": "team"}
    personal = {**team, "workspace_kind": "personal", "workspace_name": "u_a"}
    assert _profile_nickname(team, "zh") == "a@example.test · Team A"
    assert _profile_nickname(personal, "zh") == "a@example.test · 个人空间"
    assert _profile_nickname(personal, None) == "a@example.test · Personal workspace"
    assert [_ragflow_language_code(x) for x in ("zh", "en", "ja", None)] == [
        "zh-Hans",
        "en",
        None,
        None,
    ]
