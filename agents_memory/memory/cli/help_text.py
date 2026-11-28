"""EN/ZH one-line help for every ``am`` command and global flag (MIFC-09, I18N-06).

A data-plane command's summary is written for a person here; the tool description stays the
agent's prompt. Argument help comes from the tool schema (:mod:`..tool_args`) and stays English,
because agents read the same text.
"""

from __future__ import annotations

# MCP tool name -> (en, zh)
TOOL_HELP: dict[str, tuple[str, str]] = {
    "start_investigation": ("Open a new investigation, or resume one.", "新建或继续一项调查。"),
    "record_finding": ("Record a finding in an investigation.", "在调查中记录一条结论。"),
    "record_ruled_out": (
        "Record a direction you ruled out, with the reason.",
        "记录已排除的方向及原因。",
    ),
    "record_claim_provenance": (
        "Pin a claim to its source and quote.",
        "把一条主张与其来源和引文绑定。",
    ),
    "recall_investigation": (
        "Show an investigation's compressed state.",
        "显示一项调查的压缩状态。",
    ),
    "list_ruled_out": ("List the directions ruled out.", "列出已排除的方向。"),
    "get_provenance": (
        "Show the sources recorded for one claim, or for every claim.",
        "显示一条主张或全部主张记录的来源。",
    ),
    "redact_quote": ("Redact a cited quote (the link stays).", "抹除一条引文（保留关联）。"),
    "list_investigations": ("List investigations, newest first.", "按时间倒序列出调查。"),
    "remember": ("Save a memory.", "保存一条记忆。"),
    "recall_memory": ("Read saved memories, newest first.", "按时间倒序读取已保存的记忆。"),
    "forget": (
        "Forget a memory (content redacted, audit row kept).",
        "删除一条记忆（抹除内容，保留审计记录）。",
    ),
    "list_memory_threads": ("List memory namespaces and threads.", "列出记忆的命名空间和线程。"),
    "search_memory": ("Search saved memories by meaning.", "按语义检索已保存的记忆。"),
    "upload_document": ("Upload a file to the workspace documents.", "上传文件到空间文档。"),
    "parse_document": (
        "Parse an uploaded document into searchable chunks.",
        "解析已上传的文档以便检索。",
    ),
    "list_documents": ("List documents and their parse status.", "列出文档及其解析状态。"),
    "search_documents": ("Search the workspace documents.", "检索空间文档。"),
    "create_annotation": ("Add an annotation to a document.", "为文档添加批注。"),
    "list_annotations": ("List annotations.", "列出批注。"),
    "delete_annotation": ("Delete an annotation.", "删除批注。"),
    "list_workspaces": ("List the workspaces you can use.", "列出你可以使用的空间。"),
    "list_prompt_templates": ("List prompt templates.", "列出提示词模板。"),
    "create_prompt_template": ("Create a prompt template.", "创建提示词模板。"),
    "update_prompt_template": (
        "Change a prompt template's name or text.",
        "修改提示词模板的名称或内容。",
    ),
    "delete_prompt_template": ("Delete a prompt template.", "删除提示词模板。"),
}

# Control-plane verb id -> (en, zh)
CONTROL_HELP: dict[str, tuple[str, str]] = {
    "admin.index_stats": (
        "Operator: projection index counters (local only).",
        "运维：检索索引计数（仅本地）。",
    ),
    "auth.login": ("Sign in and save an access key.", "登录并保存访问密钥。"),
    "auth.logout": ("Revoke the saved key and sign out.", "撤销已保存的密钥并退出登录。"),
    "auth.whoami": ("Show who the credential is.", "显示当前凭据的身份。"),
    "auth.language_set": (
        "Save your language (en or zh) for mail.",
        "保存你的语言（en 或 zh），邮件将使用该语言。",
    ),
    "admin.users.create": ("Operator: create an account.", "运维：创建账户。"),
    "admin.users.disable": ("Operator: disable an account.", "运维：停用账户。"),
    "admin.users.reset_password": ("Operator: reset a password.", "运维：重置密码。"),
    "keys.list": ("List your access keys.", "列出你的访问密钥。"),
    "keys.create": (
        "Create an access key (--workspace pins it).",
        "创建访问密钥（--workspace 将其固定到空间）。",
    ),
    "keys.revoke": ("Revoke access keys.", "撤销访问密钥。"),
    "keys.rotate": ("Replace a key with a new one.", "用新密钥替换旧密钥。"),
    "workspaces.use": ("Check and select a workspace.", "检查并选择空间。"),
    "teams.create": ("Create a team.", "创建团队。"),
    "teams.list": ("List your teams.", "列出你的团队。"),
    "teams.show": ("Show one team.", "显示一个团队。"),
    "teams.delete": ("Delete a team (archive, then purge).", "删除团队（先归档，后清除）。"),
    "members.leave": ("Leave a team.", "退出团队。"),
    "teams.transfer": ("Hand team ownership to a member.", "把团队所有权转给一位成员。"),
    "members.list": ("List team members.", "列出团队成员。"),
    "members.add": ("Add a member by email or user id.", "通过邮箱或用户 ID 添加成员。"),
    "members.update_role": ("Change a member's role.", "修改成员角色。"),
    "members.remove": ("Remove a member.", "移除成员。"),
    "invites.create": ("Invite an account.", "邀请一个账户。"),
    "invites.list": ("List a team's invites, or your own.", "列出团队的邀请，或你收到的邀请。"),
    "invites.revoke": ("Revoke an invite.", "撤销邀请。"),
    "invites.accept": ("Accept an invite.", "接受邀请。"),
    "invites.decline": ("Decline an invite.", "拒绝邀请。"),
    "retention.show": ("Show a team's retention policy.", "显示团队的保留策略。"),
    "retention.set": ("Set a team's retention policy.", "设置团队的保留策略。"),
    "retention.run": (
        "Run retention (purges; --dry-run only counts).",
        "执行保留策略（会清除数据；--dry-run 仅计数）。",
    ),
    "mcp.serve": ("Serve MCP over stdio.", "通过 stdio 提供 MCP 服务。"),
    "datasets.list": ("List the workspace's datasets.", "列出空间的知识库。"),
    "datasets.create": ("Create a named dataset (owner).", "创建命名知识库（所有者）。"),
    "datasets.update": ("Rename a dataset (owner).", "重命名知识库（所有者）。"),
    "datasets.delete": (
        "Delete a dataset and its annotations (owner).",
        "删除知识库及其批注（所有者）。",
    ),
    "accounts.link": (
        "Operator: mail or print a one-time sign-in, invite or reset link.",
        "运维：发送或打印一次性登录、邀请或重置链接。",
    ),
    "admin.teams.list": (
        "Operator: every live team (local only, over AGENTS_MEMORY_MIGRATE_DSN).",
        "运维：列出所有现存团队（仅本地，使用 AGENTS_MEMORY_MIGRATE_DSN）。",
    ),
}

# Global flag dest -> (en, zh)
GLOBAL_HELP: dict[str, tuple[str, str]] = {
    "profile": (
        (
            "Profile: 'default' (api) or 'local' (in process over AGENTS_MEMORY_DSN). "
            "Default $AM_PROFILE, then 'default'."
        ),
        "配置：'default'（API）或 'local'（通过 AGENTS_MEMORY_DSN 在本进程运行）。默认 $AM_PROFILE，否则 'default'。",
    ),
    "workspace": (
        "Workspace for this call ('personal' or a team id). Default $AGENTS_MEMORY_WORKSPACE_ID.",
        "本次调用的空间（'personal' 或团队 ID）。默认 $AGENTS_MEMORY_WORKSPACE_ID。",
    ),
    "json": ("Print JSON (errors as JSON on stderr).", "输出 JSON（错误以 JSON 写到 stderr）。"),
    "lang": ("Language of human output.", "人类可读输出的语言。"),
    "yes": ("Confirm destructive commands.", "确认破坏性命令。"),
    "api_key_stdin": (
        "Read the access key from the first stdin line.",
        "从标准输入第一行读取访问密钥。",
    ),
    "as_user": ("Local mode: act as this user.", "本地模式：以该用户身份执行。"),
    "verbose": ("Print request ids and details.", "输出请求 ID 和详情。"),
    "version": ("Print the version and git sha.", "输出版本号和 git 提交。"),
    "commands": ("{group} commands", "{group} 命令"),
}


def text(table: dict[str, tuple[str, str]], key: str, lang: str) -> str:
    """The ``lang`` line of ``key`` (``""`` when there is none)."""
    pair = table.get(key)
    return "" if pair is None else pair[1 if lang == "zh" else 0]
