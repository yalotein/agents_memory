"""EN/ZH human text for ``am`` and the destructive-command confirmation (P4-10).

``--json`` output never goes through this table: it is the raw result or the
catalog envelope. Language: ``--lang``, then ``$AM_LANG``, then ``$LANG``
(``zh*`` means Chinese, anything else English).
"""

from __future__ import annotations

import sys
import unicodedata
from collections.abc import Mapping

from ..error_catalog import Lang
from ..team_lifecycle import normalize_confirm_name

MESSAGES: dict[str, dict[str, str]] = {
    "impact.keys.revoke_all": {"en": "This revokes every active access key on this account.",
                               "zh": "这将撤销此账户的所有有效访问密钥。"},
    "impact.keys.revoke": {"en": "This revokes access key {ids}.", "zh": "这将撤销访问密钥 {ids}。"},
    "impact.teams.delete": {"en": "This deletes team workspace {team}. Irreversible.",
                            "zh": "这将删除团队空间 {team}。此操作不可撤销。"},
    "impact.teams.leave": {"en": "You leave team workspace {team}.", "zh": "你将退出团队空间 {team}。"},
    "impact.teams.transfer": {"en": "You hand ownership of {team} to {user} and become a member.",
                              "zh": "你将把 {team} 的所有权转给 {user}，你将成为成员。"},
    "impact.members.remove": {"en": "This removes {user} from {team} and revokes their pinned keys.",
                              "zh": "这将从 {team} 移除 {user}，并撤销其固定空间密钥。"},
    "impact.retention.run": {"en": "This permanently deletes expired memories and documents in {team}.",
                             "zh": "这将永久删除 {team} 中已过期的记忆和文档。"},
    "impact.memory.forget": {"en": "This forgets memory {id} (content redacted, audit row kept).",
                             "zh": "这将删除记忆 {id}（内容已抹除，保留审计记录）。"},
    "impact.provenance.redact": {"en": "This redacts the quote of source {id} (audit row kept).",
                                 "zh": "这将抹除出处 {id} 的引文（保留审计记录）。"},
    "impact.annotations.delete": {"en": "This deletes annotation {id}. Irreversible.",
                                  "zh": "这将删除批注 {id}。此操作不可撤销。"},
    "impact.prompts.delete": {"en": "This deletes prompt template {id}. Irreversible.",
                              "zh": "这将删除提示词模板 {id}。此操作不可撤销。"},
    "impact.auth.logout": {"en": "This signs out and revokes the saved access key {id}.",
                           "zh": "这将退出登录并撤销已保存的访问密钥 {id}。"},
    "impact.users.disable": {"en": "This disables account {user} and revokes every session and access key.",
                             "zh": "这将停用账户 {user}，并撤销其所有会话和访问密钥。"},
    "impact.datasets.delete": {"en": "This deletes dataset {name} and its annotations. Irreversible.",
                               "zh": "这将删除知识库 {name} 及其批注。此操作不可撤销。"},
    "prompt.confirm": {"en": "Continue? [y/N]", "zh": "是否继续？[y/N]"},
    "prompt.typeName": {"en": "Type the dataset name to confirm:", "zh": "请输入知识库名称以确认："},
    "prompt.email": {"en": "Email: ", "zh": "邮箱："},
    "prompt.password": {"en": "Password: ", "zh": "密码："},
    # Labels carry their own separator: "error: msg" vs "错误：msg".
    "label.error": {"en": "error: ", "zh": "错误："},
    "label.hint": {"en": "hint: ", "zh": "提示："},
    "label.warning": {"en": "warning: ", "zh": "警告："},
    "label.request_id": {"en": "request id: ", "zh": "请求 ID："},
    "empty.list": {"en": "Nothing here yet.", "zh": "暂无内容。"},
    "header.workspace": {"en": "Workspace", "zh": "空间"},
    "header.workspace_id": {"en": "Workspace ID", "zh": "空间 ID"},
    "header.kind": {"en": "Kind", "zh": "类型"},
    "header.role": {"en": "Role", "zh": "角色"},
    "header.dataset": {"en": "Dataset", "zh": "知识库"},
    "header.name": {"en": "Name", "zh": "名称"},
    "header.default": {"en": "Default", "zh": "默认"},
    "what.dataset": {"en": "dataset", "zh": "知识库"},
    "value.personal": {"en": "personal", "zh": "个人"},
    "value.pinned": {"en": "pinned", "zh": "固定"},
    "done.created": {"en": "Created {what} {id}.", "zh": "已创建{what} {id}。"},
    "done.deleted": {"en": "Deleted {what} {id}.", "zh": "已删除{what} {id}。"},
}


class Refused(Exception):
    """A destructive command was not confirmed; ``main`` exits 3 with CONFIRMATION_REQUIRED."""


def pick_cli_lang(flag: str | None, env: Mapping[str, str]) -> Lang:
    """``--lang``, then ``$AM_LANG``, then ``$LANG``: ``zh*`` -> zh, else en."""
    raw = flag or env.get("AM_LANG") or env.get("LANG") or ""
    return "zh" if raw.lower().startswith("zh") else "en"


def t(key: str, lang: Lang, **kw: str) -> str:
    """The ``lang`` text of ``key``, formatted with ``kw``."""
    return MESSAGES[key][lang].format(**kw)


def confirm(impact_key: str, lang: Lang, *, yes: bool, tty: bool, **kw: str) -> None:
    """Print the impact line; pass with ``yes``, ask on a terminal (default No), else raise :class:`Refused`."""
    print(t(impact_key, lang, **kw), file=sys.stderr)
    if yes:
        return
    if tty:
        print(t("prompt.confirm", lang), end=" ", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip().lower() in ("y", "yes"):
            return
    raise Refused(impact_key)


def confirm_typed(impact_key: str, expected: str, lang: Lang, *, yes: bool, tty: bool, **kw: str) -> None:
    """Print the impact line; pass with ``yes``, on a terminal ask for ``expected`` typed, else raise :class:`Refused`."""
    print(t(impact_key, lang, **kw), file=sys.stderr)
    if yes:
        return
    if tty:
        print(t("prompt.typeName", lang), end=" ", file=sys.stderr, flush=True)
        if normalize_confirm_name(sys.stdin.readline()) == normalize_confirm_name(expected):
            return
    raise Refused(impact_key)


def display_width(text: str) -> int:
    """Terminal columns: east-asian wide (W) and full-width (F) characters count 2."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)
