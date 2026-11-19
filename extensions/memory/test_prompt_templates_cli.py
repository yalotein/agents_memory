"""CLI prompt-template verbs use only the authenticated remote API."""

from __future__ import annotations

import json

from extensions.memory import cli

TEMPLATE_ID = "8719c87d-80e2-4ced-86ca-f81f33c4ba6a"


def test_prompt_template_cli_crud_uses_authenticated_api(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        cli.remote, "_remote_team_admin_context", lambda *args, **kwargs: ("https://api.test", "token")
    )

    def fake(method, result):
        def call(url, *args, **kwargs):
            calls.append((method, url, args, kwargs))
            return result

        return call

    monkeypatch.setattr(cli.remote, "_http_get", fake("GET", {"templates": []}))
    monkeypatch.setattr(cli.remote, "_http_post", fake("POST", {"template_id": TEMPLATE_ID, "name": "QA"}))
    monkeypatch.setattr(cli.remote, "_http_put", fake("PUT", {"template_id": TEMPLATE_ID, "name": "QA2"}))
    monkeypatch.setattr(
        cli.remote, "_http_delete", fake("DELETE", {"template_id": TEMPLATE_ID, "deleted": True})
    )

    assert cli.main(["prompts", "list", "--json"]) == 0
    assert cli.main(["prompts", "create", "--name", "QA", "--prompt", "Be precise", "--json"]) == 0
    assert (
        cli.main(
            ["prompts", "update", TEMPLATE_ID, "--name", "QA2", "--prompt", "Be exact", "--json"]
        )
        == 0
    )
    assert cli.main(["prompts", "delete", TEMPLATE_ID, "--json"]) == 0
    output = [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    assert [call[0] for call in calls] == ["GET", "POST", "PUT", "DELETE"]
    assert [call[1] for call in calls] == [
        "https://api.test/prompt-templates",
        "https://api.test/prompt-templates",
        f"https://api.test/prompt-templates/{TEMPLATE_ID}",
        f"https://api.test/prompt-templates/{TEMPLATE_ID}",
    ]
    assert all(call[3]["bearer"] == "token" for call in calls)
    assert [item.get("deleted", False) for item in output] == [False, False, False, True]


def test_prompt_template_cli_rejects_non_uuid_before_http(monkeypatch, capsys):
    monkeypatch.setattr(
        cli.remote, "_remote_team_admin_context", lambda *args, **kwargs: ("https://api.test", "token")
    )
    monkeypatch.setattr(
        cli.remote, "_http_delete", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError())
    )

    assert cli.main(["prompts", "delete", "bad-id"]) != 0
    assert "template_id must be a UUID" in capsys.readouterr().err
