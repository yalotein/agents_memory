"""A JSON request body the platform parses itself: the tools RPC and the MCP mount.

Two rules the parser does not give. How deep a value may nest: the parser takes one nested tens
of thousands deep, and so deep that the interpreter can no longer ``repr`` it, which is where
the ``mcp`` package's own error report gives up and leaves a request with no answer. And which
of its refusals are for the caller to answer: it raises ``json.JSONDecodeError`` for malformed
JSON and a plain ``ValueError`` for an integer literal past the interpreter's digit limit.
"""

from __future__ import annotations

import json
from typing import Any

# Levels of lists and objects a request body may nest. A tool's arguments fit in a few, and the
# mcp package itself refuses a value nested 255 deep.
MAX_JSON_DEPTH = 64
_CONTAINER_TYPES = (dict, list)
_CONTAINERS = frozenset(_CONTAINER_TYPES)


def nested_deeper_than(value: Any, limit: int = MAX_JSON_DEPTH) -> bool:
    """Whether ``value`` nests lists or objects deeper than ``limit``.

    Walked with a stack of its own: a recursive walk gives up on the very value it is asked
    about, as the package's error report does. A level that holds scalars only, which most do,
    is skipped by one pass in C.
    """
    stack = [(value, 1)]
    while stack:
        item, level = stack.pop()
        children = (
            item.values() if isinstance(item, dict) else item if isinstance(item, list) else ()
        )
        if _CONTAINERS.isdisjoint(map(type, children)):
            continue
        for child in children:
            if isinstance(child, _CONTAINER_TYPES):
                if level >= limit:  # this child would sit one level past the limit
                    return True
                stack.append((child, level + 1))
    return False


def parse_json_body(raw: bytes) -> Any:
    """Parse a request body, or raise.

    The parser's own exceptions propagate: ``json.JSONDecodeError`` for malformed JSON,
    ``ValueError`` for an integer literal past the interpreter's digit limit,
    ``UnicodeDecodeError`` for bytes that are not text and ``RecursionError`` for JSON nested past
    the parser's depth. A value the parser takes but that nests deeper than ``MAX_JSON_DEPTH``
    raises ``ValueError``. A caller that answers malformed JSON another way tells
    ``json.JSONDecodeError`` from the rest.
    """
    value = json.loads(raw)
    if nested_deeper_than(value):
        raise ValueError(f"the body nests lists or objects deeper than {MAX_JSON_DEPTH} levels")
    return value
