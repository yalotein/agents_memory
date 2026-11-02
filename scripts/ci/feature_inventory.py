"""Inventory advertised product surfaces without connecting to live services.

Source presence is not runtime acceptance. Every generated entry starts NOT_RUN;
execution reports must bind results to a candidate version and deployment.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    # Direct `python scripts/ci/feature_inventory.py` execution sets sys.path[0]
    # to this script's directory; imports of the product CLI need the repo root.
    sys.path.insert(0, str(ROOT))


def entry(category: str, name: str, source: str, dependency: str) -> dict:
    return {
        "id": f"{category}:{name}",
        "category": category,
        "feature": name,
        "source": source,
        "dependency": dependency,
        "local_result": "NOT_RUN",
        "remote_result": "NOT_RUN",
        "evidence": [],
    }


def source_inventory(root: Path = ROOT) -> list[dict]:
    result = []
    server = "extensions/memory/server.py"
    tree = ast.parse((root / server).read_text())
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "TOOL_ORDER"
        ):
            for name in ast.literal_eval(node.value):
                dependency = "Postgres"
                if name.startswith("corpus_") or name in {"search_corpus", "search_memory"}:
                    dependency += ", RAGFlow/index; embedding/parser where applicable"
                result.append(entry("mcp", name, server, dependency))

    for api in [
        "extensions/custom_services/langchain_agent/app.py",
        "extensions/custom_services/langchain_agent/web_admin.py",
        "extensions/memory/web_api.py",
    ]:
        for node in ast.walk(ast.parse((root / api).read_text())):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id in {"app", "router"}
                    and decorator.args
                    and isinstance(decorator.args[0], ast.Constant)
                ):
                    method = decorator.func.attr.upper()
                    if method in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                        result.append(
                            entry(
                                "http",
                                f"{method} {decorator.args[0].value}",
                                api,
                                "Postgres; Supabase for JWT/login plane",
                            )
                        )

    constants = "ragflow/common/constants.py"
    for node in ast.parse((root / constants).read_text()).body:
        if isinstance(node, ast.ClassDef) and node.name == "ParserType":
            for assignment in node.body:
                if isinstance(assignment, ast.Assign) and isinstance(
                    assignment.value, ast.Constant
                ):
                    result.append(
                        entry(
                            "parser",
                            assignment.value.value,
                            constants,
                            "RAGFlow, object/index stores, embedding; format-specific parser/model",
                        )
                    )

    for category, folder in [
        ("operator", "ragflow/agent/component"),
        ("tool", "ragflow/agent/tools"),
    ]:
        for path in sorted((root / folder).glob("*.py")):
            if path.name in {"__init__.py", "base.py"}:
                continue
            for node in ast.parse(path.read_text()).body:
                # Registry surfaces set component_name. Files may also define
                # exceptions, enums, request DTOs and other helpers; those are
                # not callable operator/tool features and must not inflate the
                # acceptance denominator.
                declares_component_name = isinstance(node, ast.ClassDef) and any(
                    (
                        isinstance(item, ast.Assign)
                        and any(
                            isinstance(target, ast.Name) and target.id == "component_name"
                            for target in item.targets
                        )
                    )
                    or (
                        isinstance(item, ast.AnnAssign)
                        and isinstance(item.target, ast.Name)
                        and item.target.id == "component_name"
                    )
                    for item in node.body
                )
                if (
                    declares_component_name
                    and not node.name.endswith("Param")
                    and not node.name.startswith("_")
                ):
                    result.append(
                        entry(
                            category,
                            node.name,
                            str(path.relative_to(root)),
                            "RAGFlow workflow; external provider credentials/sandbox per tool",
                        )
                    )
    # Keep UI nodes that are offered to users but have no matching runtime
    # component in the acceptance denominator. These are known executable
    # nodes, not Canvas layout/helper nodes (Note/Tool/Placeholder).
    # Their evidence and status must be resolved before release.
    result.extend(
        [
            entry(
                "tool",
                "Bing",
                "ragflow/web/src/pages/agent/form/bing-form; ragflow/agent/templates/web_search_assistant.json",
                "Microsoft Foundry project/model/Bing grounding connection and Entra credentials; paid usage",
            ),
        ]
    )
    return result


def cli_inventory() -> list[dict]:
    from extensions.memory.cli import _parser

    result = []

    def walk(parser: argparse.ArgumentParser, command: str) -> None:
        subactions = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not subactions:
            result.append(
                entry(
                    "cli",
                    command,
                    "extensions/memory/cli.py",
                    "Postgres; authenticated HTTP for account broker; remote transport to verify",
                )
            )
        for action in subactions:
            for name, child in action.choices.items():
                walk(child, f"{command} {name}")

    walk(_parser(), "am")
    return result


def advertised_web_inventory() -> list[dict]:
    features = {
        "datasets": "Create/edit/delete datasets; folders, bulk upload, preview",
        "retrieval-test": "Recall tuning and source inspection",
        "knowledge-graph": "Entity/relation extraction and graph browsing",
        "chats": "Grounded answers, citations, generation parameters, greeting",
        "chat-sharing": "Conversation sharing and widget/iframe/API embedding",
        "canvas": "Create/connect/run workflows, templates, logs and debugging",
        "search-apps": "Dataset scope, mind map, highlights, sharing and embedding",
        "investigations": "Investigations, findings, ruled-out directions, recall and provenance",
        "teams": "Membership, permissions and team-scoped memory/corpus",
        "model-management": "Chat/embedding/rerank/TTS provider configuration",
        "prompt-templates": "Prompt template creation, management and use",
        "admin": "Service status and user management; enterprise claims require separate evidence",
        "sdk": "Documented Python SDK operations against live HTTP",
        "skill": "Skill calls the real authenticated memory tools",
        "full-agent": "Model-backed agent reasoning and persistent memory; deterministic echo is insufficient",
        "a2a": "Multi-agent authenticated skill/chat execution and boundary failures",
        "local-install": "Fresh isolated Linux x86_64 self-hosted deployment using published instructions",
        "remote-install": "Linux backend/data; client needs no backend/database; authenticated private access; measured resource budget",
    }
    return [
        entry("advertised", name, "README.md; README_zh.md", description)
        for name, description in features.items()
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    entries = source_inventory() + cli_inventory() + advertised_web_inventory()
    # The main app has a legacy duplicate member-list route, but it includes
    # web_admin's router before registering that route. FastAPI therefore
    # dispatches this path to web_admin first; report the effective source.
    entries_by_id = {}
    for item in entries:
        if item["id"] == "http:GET /teams/{tenant}/members" and item["source"].endswith(
            "/web_admin.py"
        ):
            entries_by_id[item["id"]] = item
        else:
            entries_by_id.setdefault(item["id"], item)
    entries = list(entries_by_id.values())
    ids = [e["id"] for e in entries]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate feature IDs; inventory cannot be accepted")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "acceptance_status": "NOT_RELEASE_READY",
                "policy": "Source inventory only; NOT_RUN is not PASS. Expand grouped Web claims into cases.",
                "features": entries,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    counts = {
        category: sum(e["category"] == category for e in entries)
        for category in sorted({e["category"] for e in entries})
    }
    print(json.dumps({"feature_count": len(entries), "categories": counts}))


if __name__ == "__main__":
    main()
