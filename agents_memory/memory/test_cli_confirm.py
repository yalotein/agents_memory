"""Destructive confirmation and EN/ZH human output for ``am`` (P4-10).

No database: every destructive command must refuse (exit 3) before any request
when stdin is not a terminal and ``--yes`` is absent. The fixtures come from
``test_cli.py`` (a platform stub, no network).
"""

from __future__ import annotations

import io
import json
import sys

import pytest

from agents_memory.memory.cli import main
from agents_memory.memory.cli.messages import MESSAGES, display_width, pick_cli_lang
from agents_memory.memory.cli.printers import Ctx, print_result
from agents_memory.memory.test_cli import (  # noqa: F401
    fake_remote_error,
    isolated_cli_env,
    no_network,
)
from agents_memory.memory.verbs import VERBS

TEAM = "team_" + "0" * 32
DESTRUCTIVE = [v for v in VERBS if v.destructive]
_POSITIONAL_VALUE = {"team_id": TEAM}


@pytest.fixture(autouse=True)
def _no_ambient_lang(monkeypatch):
    for name in ("LANG", "LC_ALL", "AM_LANG"):
        monkeypatch.delenv(name, raising=False)


def _argv_for(verb) -> list[str]:
    argv = verb.cli_path.split()
    if verb.id == "keys.revoke":
        return [*argv, "--all"]
    if verb.id == "admin.users.disable":
        return [*argv, "--email", "someone@example.com"]
    return [*argv, *(_POSITIONAL_VALUE.get(p.rstrip("?."), "x1") for p in verb.positionals)]


def _fake_tty(monkeypatch, answer: str) -> None:
    stdin = io.StringIO(answer)
    stdin.isatty = lambda: True
    monkeypatch.setattr(sys, "stdin", stdin)


def _ctx(lang: str) -> Ctx:
    return Ctx(lang=lang)


def test_message_table_has_both_languages():
    assert all(set(row) == {"en", "zh"} and all(row.values()) for row in MESSAGES.values())


@pytest.mark.parametrize("verb", DESTRUCTIVE, ids=lambda v: v.cli_path)
def test_non_tty_without_yes_exits_3_before_io(verb, no_network, capsys):  # noqa: F811
    assert main(_argv_for(verb)) == 3  # no_network fails the test on any request
    assert "[CONFIRMATION_REQUIRED]" in capsys.readouterr().err


def test_dry_run_retention_is_not_destructive(fake_remote_error, capsys):  # noqa: F811
    fake_remote_error("OWNER_REQUIRED")  # reached the platform: no confirmation asked
    assert main(["teams", "retention", "run", TEAM, "--dry-run"]) != 3
    assert "CONFIRMATION_REQUIRED" not in capsys.readouterr().err


def test_tty_prompt_defaults_to_no(monkeypatch, no_network, capsys):  # noqa: F811
    _fake_tty(monkeypatch, answer="\n")
    assert main(["keys", "revoke", "--all"]) == 3
    assert "Continue? [y/N]" in capsys.readouterr().err


def test_tty_yes_answer_proceeds(monkeypatch, fake_remote_error, capsys):  # noqa: F811
    _fake_tty(monkeypatch, answer="y\n")
    fake_remote_error("NOT_FOUND")  # the request is sent once confirmed
    assert main(["memory", "forget", "m1"]) == 6
    assert "This forgets memory m1" in capsys.readouterr().err


def test_zh_refusal_line(monkeypatch, no_network, capsys):  # noqa: F811
    monkeypatch.setenv("AM_LANG", "zh")
    assert main(["keys", "revoke", "--all"]) == 3
    err = capsys.readouterr().err
    assert (
        "这将撤销此账户的所有有效访问密钥。" in err
        and "错误：此操作需要确认。 [CONFIRMATION_REQUIRED]" in err
    )
    assert "提示：" in err


def test_json_never_localized(monkeypatch, fake_remote_error, capsys):  # noqa: F811
    monkeypatch.setenv("AM_LANG", "zh")
    fake_remote_error("LAST_OWNER")
    main(["--json", "teams", "leave", TEAM, "--yes"])
    assert (
        json.loads(capsys.readouterr().err)["error"]["message"]
        == "A team needs at least one owner."
    )


def test_cjk_width_alignment(capsys):
    print_result(
        {"workspaces": [{"name": "评审团队", "role": "owner"}, {"name": "QA", "role": "member"}]},
        [("name", "header.workspace"), ("role", "header.role")],
        _ctx("zh"),
    )
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("空间")
    # The second column starts at the same display column on every row.
    assert display_width(lines[1]) - len("owner") == display_width(lines[2]) - len("member")


def test_empty_list_localized(capsys):
    print_result({"keys": []}, None, _ctx("zh"))
    assert capsys.readouterr().out.strip() == "暂无内容。"


@pytest.mark.parametrize(
    "lang_env,want",
    [
        ({"LANG": "zh_CN.UTF-8"}, "zh"),
        ({"LANG": "en_US"}, "en"),
        ({"AM_LANG": "zh", "LANG": "en_US"}, "zh"),
        ({}, "en"),
    ],
)
def test_pick_cli_lang(lang_env, want):
    assert pick_cli_lang(None, lang_env) == want


def test_lang_flag_wins():
    assert pick_cli_lang("en", {"AM_LANG": "zh"}) == "en"


def test_json_refusal_is_one_envelope(no_network, capsys):  # noqa: F811
    assert main(["--json", "keys", "revoke", "--all"]) == 3
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "CONFIRMATION_REQUIRED"


def test_workspaces_list_columns_localized(capsys):
    from agents_memory.memory.cli.printers import COLUMNS

    rows = {
        "workspaces": [
            {
                "workspace_id": "u1",
                "name": None,
                "kind": "personal",
                "role": "owner",
                "dataset_id": None,
                "is_default": True,
            }
        ]
    }
    print_result(rows, COLUMNS["workspaces.list"], _ctx("zh"))
    header = capsys.readouterr().out.splitlines()[0].split()
    assert {"空间", "角色", "知识库", "类型", "默认"} <= set(
        header
    ) and "is_default" not in header  # I18N-06


def test_table_then_the_fields_beside_it(capsys):  # MIFC-11
    print_result(
        {"investigations": [{"id": "i1"}], "next_cursor": "c2", "workspace_id": "team_a"},
        None,
        _ctx("en"),
    )
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ["id", "i1"] and "next_cursor: c2" in out and "workspace_id: team_a" in out


def test_warnings_in_chinese(capsys):  # I18N-06
    from agents_memory.memory.error_catalog import warning

    print_result({"hits": [], "warnings": [warning("RAGFLOW_UNCONFIGURED")]}, None, _ctx("zh"))
    assert (
        capsys.readouterr().err.strip() == "警告：未配置文档检索，结果为空。 [RAGFLOW_UNCONFIGURED]"
    )


def test_error_before_the_credential_resolves_is_localized(monkeypatch, capsys):  # I18N-06
    monkeypatch.setenv("AM_LANG", "zh")
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    assert main(["--api-key-stdin", "workspaces", "list"]) == 3
    assert "错误：部分输入无效。 [VALIDATION_ERROR]" in capsys.readouterr().err
