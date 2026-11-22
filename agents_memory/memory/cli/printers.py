"""The one printer for ``am``: results on stdout, error envelopes on stderr.

``--json`` prints the tool result or the ``/am/v1`` body as is
(``ensure_ascii=False``) and the error envelope on stderr, never localized.
Human output is a padded table (CJK-aware widths, localized headers and empty
state) for a result with one list of rows, otherwise ``key: value`` lines.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

from ..error_catalog import hint
from .messages import MESSAGES, display_width, t


@dataclass(frozen=True)
class Ctx:
    """What every command reads from the global flags."""

    json: bool = False
    lang: str = "en"
    yes: bool = False
    verbose: bool = False
    mode: str = "api"  # "api" (platform HTTP) or "local" (AGENTS_MEMORY_DSN in process)
    workspace: str | None = None
    as_user: str | None = None
    api_key: str | None = None  # the resolved credential secret (api mode)
    url: str | None = None  # the profile's platform URL (api mode)
    profile: str = "default"


# verb id -> table columns (field, header or message key); other verbs show their own fields.
COLUMNS: dict[str, list[tuple[str, str]]] = {
    "workspaces.list": [
        ("workspace_id", "header.workspace_id"),
        ("name", "header.workspace"),
        ("kind", "header.kind"),
        ("role", "header.role"),
        ("dataset_id", "header.dataset"),
        ("is_default", "header.default"),
    ],
    "datasets.list": [
        ("dataset_id", "header.dataset"),
        ("name", "header.name"),
        ("is_default", "header.default"),
    ],
}


class CliError(Exception):
    """A catalog error envelope to print; ``main`` exits with its catalog code."""

    def __init__(self, envelope: dict[str, Any]) -> None:
        super().__init__(envelope.get("error", {}).get("code"))
        self.envelope = envelope


def _print_json(value: Any, *, file: Any = None) -> None:
    print(json.dumps(value, ensure_ascii=False, sort_keys=True), file=file or sys.stdout)


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def print_result(obj: dict, columns: list[tuple[str, str]] | None, ctx: Ctx) -> None:
    """Print one command result; ``columns`` are ``(field, header or message key)`` pairs for the table."""
    if ctx.json:
        _print_json(obj)
        return
    for item in obj.get("warnings") or ():
        text = (item.get("message_zh") if ctx.lang == "zh" else None) or item.get("message")
        print(f"{t('label.warning', ctx.lang)}{text} [{item.get('code')}]", file=sys.stderr)
    body = {k: v for k, v in obj.items() if k != "warnings"}
    lists = [k for k, v in body.items() if isinstance(v, list)]
    rows = body[lists[0]] if len(lists) == 1 else None
    if rows is None or not all(isinstance(r, dict) for r in rows):
        for key, value in body.items():
            print(f"{key}: {_cell(value)}")
        return
    if not rows:
        print(t("empty.list", ctx.lang))
    else:
        cols = columns or [(k, k) for k, v in rows[0].items() if not isinstance(v, (dict, list))]
        headers = [t(h, ctx.lang) if h in MESSAGES else h for _, h in cols]
        table = [headers] + [[_cell(r.get(k)) for k, _ in cols] for r in rows]
        widths = [max(display_width(line[i]) for line in table) for i in range(len(cols))]
        for line in table:
            print(
                "  ".join(c + " " * (w - display_width(c)) for c, w in zip(line, widths)).rstrip()
            )
    # The fields beside the list (next_cursor, namespace, workspace_id ...) follow the table (MIFC-11).
    for key, value in body.items():
        if key != lists[0] and value is not None:
            print(f"{key}: {_cell(value)}")


def print_error(error: dict, ctx: Ctx) -> None:
    """Print a catalog envelope: as JSON with ``--json``, else ``error:`` and ``hint:`` lines."""
    if ctx.json:
        _print_json(error, file=sys.stderr)
        return
    body = error.get("error") or {}
    code = body.get("code") or "INTERNAL_ERROR"
    lang = "zh" if ctx.lang == "zh" else "en"
    message = (body.get("message_zh") if lang == "zh" else None) or body.get("message")
    print(f"{t('label.error', lang)}{message} [{code}]", file=sys.stderr)
    print(f"{t('label.hint', lang)}{hint(code, lang)}", file=sys.stderr)
    if ctx.verbose:
        if body.get("request_id"):
            print(f"{t('label.request_id', lang)}{body['request_id']}", file=sys.stderr)
        if body.get("details"):
            print(f"details: {_cell(body['details'])}", file=sys.stderr)
