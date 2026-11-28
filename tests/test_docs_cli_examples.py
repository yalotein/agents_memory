"""Every documented ``am`` command and tool name matches the verb registry (no database needed)."""

import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from agents_memory.memory.cli.tree import EXTRA_VERBS, build_parser
from agents_memory.memory.verbs import VERBS

ROOT = Path(__file__).parents[1]
DOCS = sorted(
    # Dated runbooks and upgrade notes are migration records: they name the old spellings.
    [
        p
        for p in (ROOT / "docs/usage").glob("*.md")
        if not p.name.startswith(("20", "upgrading-to-"))
    ]
    + [
        ROOT / "README.md",
        ROOT / "docs/README_zh.md",
        ROOT / "docs/architecture/component-status.md",
        ROOT / "docs/architecture/tool-surface-parity.md",
    ]
)
CANONICAL = {tuple(v.cli_path.split()) for v in (*VERBS, *EXTRA_VERBS) if v.cli_path}
GROUPS = {p[:i] for p in CANONICAL for i in range(1, len(p))}
NAMES = {v.mcp for v in VERBS if v.mcp} | {v.skill for v in VERBS if v.skill}
# Backticked names that match a verb stem but are not tools.
NOT_TOOLS = frozenset(
    {
        # result, audit and column fields
        "corpus_failures",
        "corpus_purged",
        "corpus_retention_purged",
        "create_time",
        "created_at",
        "deleted_stale",
        "index_failures",
        "index_purged",
        "index_warning",
        "start_offset",
        "what_matters_now",
        # Python functions
        "delete_corpus_document",
        "get_demo_a2a_skills",
        "get_tenant_default_model_by_type",
        "list_corpus_documents",
        "list_keys",
        "record_memory",
        # Postgres settings
        "search_path",
    }
)

_VALUE_FLAGS = {"--profile", "--workspace", "--lang", "--as"}
_BOOL_FLAGS = {"--json", "--yes", "-y", "--verbose", "--api-key-stdin"}
_COMMAND = re.compile(
    r"^(?:[A-Z_][A-Z0-9_]*=\S*\s+)*(?:am|python -m agents_memory\.memory(?:\.cli)?)\s+(.*)$"
)
_STEMS = (
    "start|record|list|recall|get|redact|remember|search|forget|upload|parse|create|update|"
    "delete|what|provenance|corpus|index"
)
_SNAKE = re.compile(rf"`((?:{_STEMS})[a-z0-9_]*)`")
_KEBAB = re.compile(rf"`((?:{_STEMS})(?:-[a-z0-9]+)+)`")


def _text(doc: Path) -> str:
    text = doc.read_text()
    # The generated parity block is pinned by tests/test_surface_parity.py.
    return re.sub(r"<!-- parity:begin -->.*?<!-- parity:end -->", "", text, flags=re.DOTALL)


def am_paths(text: str) -> list[tuple[str, ...]]:
    """The command path of every ``am`` example: backticked spans and code lines."""
    candidates = re.findall(r"`([^`\n]+)`", text) + [
        line.strip().removeprefix("$ ") for line in text.splitlines()
    ]
    paths = []
    for candidate in candidates:
        m = _COMMAND.match(candidate.strip())
        if not m:
            continue
        try:
            words = shlex.split(m.group(1).split(" #")[0])
        except ValueError:
            words = m.group(1).split()
        path, i = (), 0
        while i < len(words):
            word = words[i]
            if word in _VALUE_FLAGS:
                i += 2
                continue
            if word.split("=")[0] in _VALUE_FLAGS or word in _BOOL_FLAGS:
                i += 1
                continue
            # Stop at the leaf: anything after it (positionals, options) is not part of the path.
            if not re.fullmatch(r"[a-z][a-z-]*", word) or (path and path not in GROUPS):
                break
            path += (word,)
            i += 1
        if path:
            paths.append(path)
    return paths


def doc_tool_names(text: str) -> list[tuple[str, str]]:
    """``(token, line)`` for every backticked tool-like name (and Skill verb) in the text."""
    found = []
    for line in text.splitlines():
        found += [(t, line) for t in _SNAKE.findall(line) if "_" in t or t in NAMES]
        if "skill" in line.lower():
            found += [(t, line) for t in _KEBAB.findall(line)]
    return found


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_am_examples_are_canonical_and_parse(doc):
    for path in am_paths(_text(doc)):
        assert path in CANONICAL | GROUPS, f"{doc.name}: am {' '.join(path)}"
        with pytest.raises(SystemExit) as exc:
            build_parser().parse_args([*path, "--help"])
        assert exc.value.code == 0


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_tool_names_in_docs_exist_in_registry(doc):
    for token, _line in doc_tool_names(_text(doc)):
        assert token in NAMES or token in NOT_TOOLS, f"{doc.name}: {token}"


def test_am_entry_point_help():
    r = subprocess.run(
        [sys.executable, "-m", "agents_memory.memory.cli", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=ROOT,
        check=False,
    )
    assert r.returncode == 0 and "teams" in r.stdout


def test_parsers_on_known_lines():
    assert am_paths(
        "`am --profile local --as you keys create`\nam --json workspaces list\n"
        "AM_PROFILE=local am teams members add t u\n`am workspaces use personal`"
    ) == [
        ("keys", "create"),
        ("workspaces", "use"),
        ("workspaces", "list"),
        ("teams", "members", "add"),
    ]
    assert am_paths("`am keys mint --local`") == [("keys", "mint")]
    assert doc_tool_names("Skill `corpus-upload` and `recall_memory`") == [
        ("recall_memory", "Skill `corpus-upload` and `recall_memory`"),
        ("corpus-upload", "Skill `corpus-upload` and `recall_memory`"),
    ]
