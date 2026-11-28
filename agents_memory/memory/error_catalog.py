"""The one error catalog: codes, HTTP statuses, CLI exits and EN/ZH text.

Framework-free on purpose: HTTP, the Web gateway, MCP, the CLI and the Skill
all render errors from this table, and it is the only place Chinese error
text lives (interface contract section 7).
"""

from __future__ import annotations

from typing import Any, Literal

Lang = Literal["en", "zh"]

_ROWS = (
    # code, http, exit, en, zh, hint_en, hint_zh
    (
        "VALIDATION_ERROR",
        400,
        3,
        "Some input is invalid.",
        "部分输入无效。",
        "See details.fields for field names and allowed values.",
        "请查看 details.fields 中的字段名和允许值。",
    ),
    (
        "CONFIRMATION_REQUIRED",
        400,
        3,
        "This action needs confirmation.",
        "此操作需要确认。",
        "Run it in a terminal to confirm, or add --yes.",
        "请在终端中运行以确认，或添加 --yes。",
    ),
    (
        "UNAUTHORIZED",
        401,
        5,
        "Sign-in required, or the access key is not valid.",
        "需要登录，或访问密钥无效。",
        "Set AGENTS_MEMORY_API_KEY to a valid access key, or run am auth login.",
        "请将 AGENTS_MEMORY_API_KEY 设为有效的访问密钥，或运行 am auth login。",
    ),
    (
        "INVALID_CREDENTIALS",
        401,
        5,
        "The email or password is not correct.",
        "邮箱或密码不正确。",
        "Check both and retry, or ask a team owner for a new invite.",
        "请检查后重试，或请团队所有者重新邀请。",
    ),
    (
        "ACCOUNT_DISABLED",
        403,
        5,
        "This account is disabled.",
        "此账户已停用。",
        "Contact the operator.",
        "请联系运维人员。",
    ),
    (
        "TOKEN_INVALID",
        400,
        3,
        "This link is invalid, expired or already used.",
        "此链接无效、已过期或已被使用。",
        "Ask for a new link.",
        "请申请新链接。",
    ),
    (
        "NO_SESSION",
        401,
        5,
        "Your agents-memory session has ended.",
        "agents-memory 会话已结束。",
        "Sign in again in agents-memory.",
        "请在 agents-memory 中重新登录。",
    ),
    (
        "PINNED_KEY_NOT_ALLOWED",
        403,
        5,
        "This key is pinned to one workspace and cannot do this.",
        "此密钥固定于一个空间，无法执行此操作。",
        "Use a personal access key, or sign in.",
        "请使用个人访问密钥或登录。",
    ),
    # 403, not 401: the credential is valid, so a gateway session that lent it is kept (ruling F13).
    (
        "SESSION_REQUIRED",
        403,
        5,
        "Creating or rotating a key needs an email sign-in, not an access key.",
        "创建或轮换密钥需要使用邮箱登录，不能使用访问密钥。",
        "Sign in with your email and password (am auth login), then retry.",
        "请使用邮箱和密码登录（am auth login）后重试。",
    ),
    (
        "OWNER_REQUIRED",
        403,
        5,
        "Only a team owner can do this.",
        "只有团队所有者可以执行此操作。",
        "Ask a team owner.",
        "请联系团队所有者。",
    ),
    (
        "ROUTE_NOT_ALLOWED",
        403,
        5,
        "This RAGFlow feature is not available in agents-memory.",
        "此 RAGFlow 功能在 agents-memory 中不可用。",
        "Use the features in the navigation bar.",
        "请使用导航栏中的功能。",
    ),
    (
        "OUTSIDE_WORKSPACE",
        403,
        5,
        "This item is outside the selected workspace.",
        "此内容不在所选空间内。",
        "Switch to the workspace that owns it.",
        "请切换到该内容所属的空间。",
    ),
    (
        "PEER_ACL_DENIED",
        403,
        5,
        "The peer agent refused this call.",
        "对端智能体拒绝了此调用。",
        "Ask the peer operator to allow this skill.",
        "请联系对端运维人员开放此技能。",
    ),
    (
        "WORKSPACE_NOT_AVAILABLE",
        404,
        6,
        "This workspace is not available to this credential.",
        "此凭据无法访问该空间。",
        "Run list_workspaces (am workspaces list) to see your workspaces.",
        "请运行 list_workspaces（am workspaces list）查看可用空间。",
    ),
    (
        "NOT_FOUND",
        404,
        6,
        "Not found.",
        "未找到。",
        "Check the id; details.object names what was looked up.",
        "请检查 ID；details.object 表示查找的对象类型。",
    ),
    (
        "USER_NOT_FOUND",
        404,
        6,
        "No account uses this email.",
        "没有账户使用此邮箱。",
        "Check the user ID, or add the person by email.",
        "请检查用户 ID，或通过邮箱添加。",
    ),
    (
        "MAIL_NOT_CONFIGURED",
        503,
        4,
        "Email is not set up on this server.",
        "此服务器未配置邮件。",
        "Ask your operator for a one-time sign-in link.",
        "请联系管理员获取一次性登录链接。",
    ),
    (
        "LINK_INVALID",
        400,
        3,
        "This link is invalid, already used or expired.",
        "此链接无效、已使用或已过期。",
        "Request a new link.",
        "请重新申请链接。",
    ),
    (
        "UNKNOWN_TOOL",
        404,
        2,
        "Unknown tool.",
        "未知工具。",
        "GET /am/v1/tools lists the tool names.",
        "GET /am/v1/tools 可列出工具名称。",
    ),
    (
        "METHOD_NOT_ALLOWED",
        405,
        2,
        "This method is not allowed here.",
        "此处不支持该请求方法。",
        "Check the HTTP method.",
        "请检查请求方法。",
    ),
    (
        "CONFLICT",
        409,
        7,
        "This conflicts with existing data.",
        "与现有数据冲突。",
        "Reload and retry.",
        "请刷新后重试。",
    ),
    (
        "LAST_OWNER",
        409,
        7,
        "A team needs at least one owner.",
        "团队至少需要一位所有者。",
        "Make another member an owner first.",
        "请先将另一位成员设为所有者。",
    ),
    (
        "MEMBER_EXISTS",
        409,
        7,
        "This account is already a member.",
        "该账户已是成员。",
        "No action needed.",
        "无需操作。",
    ),
    (
        "INVITE_EXISTS",
        409,
        7,
        "This account already has an open invite.",
        "该账户已有待处理的邀请。",
        "Revoke the open invite first.",
        "请先撤销待处理的邀请。",
    ),
    (
        "DATASET_LIMIT_REACHED",
        409,
        7,
        "This workspace already has 20 datasets.",
        "此空间的知识库数量已达上限（20 个）。",
        "Delete a dataset you no longer need, then retry.",
        "请先删除一个不再使用的知识库，然后重试。",
    ),
    (
        "KEY_LIMIT_REACHED",
        409,
        7,
        "You have reached the access key limit.",
        "访问密钥数量已达上限。",
        "Revoke an unused key first.",
        "请先撤销一个不再使用的密钥。",
    ),
    (
        "PAYLOAD_TOO_LARGE",
        413,
        3,
        "The request is too large.",
        "请求内容过大。",
        "Send at most details.limit_bytes bytes.",
        "请求内容不要超过 details.limit_bytes 字节。",
    ),
    (
        "RATE_LIMITED",
        429,
        4,
        "Too many requests.",
        "请求过于频繁。",
        "Wait Retry-After seconds, then retry.",
        "请等待 Retry-After 指定的秒数后重试。",
    ),
    (
        "INTERNAL_ERROR",
        500,
        1,
        "Something went wrong on the server.",
        "服务器出错。",
        "Retry; if it persists, report the request id.",
        "请重试；如仍失败，请提供请求 ID。",
    ),
    (
        "PEER_UNAVAILABLE",
        502,
        4,
        "The peer agent is unreachable.",
        "无法连接对端智能体。",
        "Retry later.",
        "请稍后重试。",
    ),
    (
        "PEER_CALL_FAILED",
        502,
        4,
        "The peer agent call failed.",
        "对端智能体调用失败。",
        "See details.peer_http_status.",
        "请查看 details.peer_http_status。",
    ),
    (
        "PEER_TRACE_MISMATCH",
        502,
        4,
        "The peer reply does not match this call.",
        "对端回复与本次调用不匹配。",
        "Retry; report the trace id if it repeats.",
        "请重试；如重复出现，请提供追踪 ID。",
    ),
    (
        "STORE_UNAVAILABLE",
        503,
        4,
        "The memory store is unavailable.",
        "记忆存储暂不可用。",
        "Retry shortly.",
        "请稍后重试。",
    ),
    (
        "RAGFLOW_UNAVAILABLE",
        503,
        4,
        "The document service is unavailable.",
        "文档服务暂不可用。",
        "Retry shortly.",
        "请稍后重试。",
    ),
    (
        "WORKSPACE_PREPARING",
        503,
        4,
        "This workspace is being prepared.",
        "此空间正在准备中。",
        "Wait Retry-After seconds, then retry.",
        "请等待 Retry-After 指定的秒数后重试。",
    ),
    # P8-6 row (P10-4 reuses it): details.reason is one of agent_graph.REASONS.
    # details.reason: assistant (P8-6) timeout|rate_limited|bad_response|tool_limit|citation_invalid;
    # tenant model profile (P10-4) provider_rejected|provider_unavailable|ragflow_unavailable; both not_configured.
    (
        "MODEL_UNAVAILABLE",
        503,
        4,
        "The model service is unavailable.",
        "模型服务暂不可用。",
        "See details.reason; retry later, or ask the operator to check the model settings.",
        "请查看 details.reason；稍后重试，或请运维人员检查模型配置。",
    ),
)

CATALOG: dict[str, dict] = {
    code: {"http": http, "exit": exit_, "en": en, "zh": zh, "hint_en": hint_en, "hint_zh": hint_zh}
    for code, http, exit_, en, zh, hint_en, hint_zh in _ROWS
}

WARNINGS: dict[str, tuple[str, str]] = {
    "RAGFLOW_UNCONFIGURED": (
        "Document search is not configured; results are empty.",
        "未配置文档检索，结果为空。",
    ),
    "RAGFLOW_UNAVAILABLE": (
        "The document service did not answer; results are empty.",
        "文档服务无响应，结果为空。",
    ),
    "DATASET_UNAVAILABLE": ("This workspace has no dataset yet.", "此空间尚无知识库。"),
    "WORKSPACE_PREPARING": (
        "This workspace is being prepared; document results are empty.",
        "此空间正在准备中，文档结果为空。",
    ),
    "INDEX_PURGE_SKIPPED": ("The search index copy was not purged.", "未清除检索索引中的副本。"),
    "INDEX_PURGE_FAILED": ("Purging the search index copy failed.", "清除检索索引副本失败。"),
    "NEAR_MATCHES": (
        "No exact match; see details.candidates.",
        "无精确匹配，请查看 details.candidates。",
    ),
    "NARRATIVE_FALLBACK": (
        "The model summary was unavailable; showing the structured summary.",
        "模型摘要不可用，显示结构化摘要。",
    ),
    "MIXED_EMBEDDINGS": (
        (
            "Some datasets use different embedding models; each was searched separately and the scores "
            "are approximate."
        ),
        "部分知识库使用不同的嵌入模型；已分别检索后合并，分数仅供参考。",
    ),
}

# UI labels the platform writes into RAGFlow (EN, ZH); P10-10 names the history export folder with both.
LABELS: dict[str, tuple[str, str]] = {
    "MIGRATED_CHAT_HISTORY": ("Chat history (migrated)", "聊天记录（已迁移）"),
    "DEFAULT_DATASET": ("General", "通用"),  # the unnamed default documents dataset (P11-3)
}
DEFAULT_DATASET_NAME: dict[Lang, str] = dict(
    zip(("en", "zh"), LABELS["DEFAULT_DATASET"], strict=True)
)


def _lang_of(tag: str) -> Lang | None:
    primary = tag.strip().split("-", 1)[0].split("_", 1)[0].lower()
    return primary if primary in ("en", "zh") else None  # type: ignore[return-value]


def pick_lang(accept_language: str | None, cookie: str | None = None, default: str = "en") -> Lang:
    """``Accept-Language`` (by q-value) wins, then the ``am_ui_language`` cookie, then ``default`` (EN)."""
    ranked = []
    for index, part in enumerate((accept_language or "").split(",")):
        tag, _, params = part.partition(";")
        q = 1.0
        if params.strip().startswith("q="):
            try:
                q = float(params.strip()[2:])
            except ValueError:
                q = 0.0
        ranked.append((-q, index, tag))
    for neg_q, _, tag in sorted(ranked):
        lang = _lang_of(tag)
        if lang and neg_q < 0:
            return lang
    return _lang_of(cookie or "") or default  # type: ignore[return-value]


def _row(code: str) -> dict:
    return CATALOG.get(code) or CATALOG["INTERNAL_ERROR"]


def error_body(
    code: str, lang: Lang = "en", details: dict | None = None, request_id: str | None = None
) -> dict:
    """``{"error": {code, message, message_zh, request_id, details}}``; unknown codes become INTERNAL_ERROR.

    ``VALIDATION_ERROR`` details always carry ``fields: [{field, reason, allowed?}]``.
    """
    if code not in CATALOG:
        code = "INTERNAL_ERROR"
    row = CATALOG[code]
    details = dict(details or {})
    if code == "VALIDATION_ERROR" and "field" in details and "fields" not in details:
        # One shape on every surface: a singular field folds into details.fields.
        item = {"field": details.pop("field"), "reason": details.pop("reason", "invalid")}
        if "allowed" in details:
            item["allowed"] = details.pop("allowed")
        details["fields"] = [item]
    return {
        "error": {
            "code": code,
            "message": row["zh"] if lang == "zh" else row["en"],
            "message_zh": row["zh"],
            "request_id": request_id,
            "details": details,
        }
    }


def warning(code: str, details: dict | None = None) -> dict[str, Any]:
    en, zh = WARNINGS[code]
    return {"code": code, "message": en, "message_zh": zh, "details": dict(details or {})}


def hint(code: str, lang: Lang) -> str:
    return _row(code)["hint_zh" if lang == "zh" else "hint_en"]


def http_status(code: str) -> int:
    return _row(code)["http"]


def exit_code(code: str) -> int:
    return _row(code)["exit"]
