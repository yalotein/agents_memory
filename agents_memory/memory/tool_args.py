"""One description per MCP tool argument (MIFC-09), written once and read by every surface.

:func:`describe` copies these into each registered tool's input schema, so ``tools/list``,
``GET /am/v1/tools``, ``am ... --help`` and the Skill driver's help all show the same text.
A name shared by several tools is described once in :data:`ARGS`; a tool whose argument means
something narrower gets a ``(tool, name)`` row in :data:`BY_TOOL`. ``test_tool_args`` fails on
an undescribed argument and on a row no tool uses.
"""

from __future__ import annotations

from typing import Any

ARGS: dict[str, str] = {
    "workspace_id": "Workspace to act in: 'personal' or a team id from list_workspaces. Default: the key's own.",
    "idempotency_key": "Any string unique to this write; a retry with the same key returns the first result.",
    "investigation_id": "The investigation's id, from start_investigation or list_investigations.",
    "since": "Only items at or after this ISO-8601 time.",
    "until": "Only items before this ISO-8601 time.",
    "limit": "Page size, 1 to 200.",
    "cursor": "next_cursor from the previous page; omit for the first page.",
    "dataset_id": "One dataset from list_workspaces; omitted, the workspace's datasets.",
    "query": "What to search for, in plain words.",
    "top_k": "How many hits to return at most.",
    "kind": "Memory kind: preference, fact, episode, decision, note or summary.",
    "namespace": "Group of related memories, for example a project name.",
    "thread_id": "Session or topic inside the namespace.",
    "claim": "The claim, in plain words.",
    "quote": "The verbatim passage from the source.",
    "locator": "Where in the source: page, figure, table or offsets, as a JSON object.",
    "document_id": "The document's id, from list_documents or search_documents.",
    "template_id": "The template's id, from list_prompt_templates.",
    "name": "Template name, unique in the workspace.",
    "prompt": "The template text.",
    "title": "Short title shown in lists.",
    "summary": "The finding in one short sentence.",
    "detail": "Nuance as a JSON object; detail.risk high or critical ranks it higher in recall.",
    "status": "open while live; decided, closed or resolved once settled.",
    "direction": "The direction or hypothesis that was dropped.",
    "reason": "Why it was dropped.",
    "source_ref": "The source: a URL, file name or citation key.",
    "stance": "Whether the source supports, contradicts or leaves the claim uncertain.",
    "source_version": "Version or edition of the source.",
    "source_title": "Title of the source.",
    "source_metadata": "Extra facts about the source, as a JSON object.",
    "patent_claim_no": "Patent claim number, for patent sources.",
    "confidence": "Your confidence in the claim, 0 to 1.",
    "jurisdiction": "Legal jurisdiction the claim applies to, for example US or EP.",
    "claim_id": "The claim's id, from record_claim_provenance.",
    "provenance_id": "The citation's id, from record_claim_provenance or get_provenance.",
    "budget_chars": "Size bound in characters; the least important items are dropped whole.",
    "with_items": (
        "Also return items: the axes again as codes (tags, kind, gap) for a client that words them "
        "itself. A still_open line is its summary alone; its gap (no_provenance or weak_evidence) "
        "is the code here, beside the summary."
    ),
    "narrative": "False skips the model and words the summary deterministically, which is faster.",
    "text": "What to remember, in plain words.",
    "tags": 'Labels as a JSON object, for example {"topic": "pricing"}.',
    "contains": "Only memories whose text contains this.",
    "all_threads": "Read every namespace and thread at once.",
    "memory_id": "The memory's id, from remember, recall_memory or a search_memory hit.",
    "min_score": "Drop hits scoring below this, 0 to 1.",
    "filename": "File name; its suffix selects the parser (.pdf, .docx, .md, .txt ...).",
    "content": "The file's text.",
    "content_base64": "The file's bytes in base64, for binary files.",
    "offset": "Rows to skip before this page.",
    "document_ids": "Only search these documents.",
    "body": "Your comment.",
    "visibility": "team (members see it) or private; default team in a team workspace.",
    "annotation_id": "The annotation's id, from create_annotation or list_annotations.",
}

BY_TOOL: dict[tuple[str, str], str] = {
    (
        "start_investigation",
        "investigation_id",
    ): "Omit to open a new investigation; pass an id to resume it.",
    (
        "get_provenance",
        "claim",
    ): "The claim text (case and spacing ignored); pass this, claim_id, or neither for all.",
    ("list_annotations", "document_id"): "Only annotations on this document; omit for all.",
    ("search_memory", "query"): "What to look for in saved memories (semantic search).",
    ("update_prompt_template", "name"): "New name; omit to keep it.",
    ("update_prompt_template", "prompt"): "New text; omit to keep it.",
    ("recall_memory", "thread_id"): "Thread to read; omit for the most recently active one.",
    ("recall_memory", "namespace"): "Namespace to read; omit for any.",
    ("search_documents", "top_k"): "How many passages to return at most.",
    ("list_documents", "limit"): "Page size.",
}


def describe(mcp: Any) -> None:
    """Write the descriptions into every registered tool's input schema."""
    for tool in mcp._tool_manager.list_tools():
        for name, prop in tool.parameters.get("properties", {}).items():
            text = BY_TOOL.get((tool.name, name)) or ARGS.get(name)
            if text:
                prop["description"] = text
