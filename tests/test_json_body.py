"""A JSON request body the platform parses itself: the nesting bound and the parser's refusals."""

from __future__ import annotations

import json

import pytest

from agents_memory.memory.json_body import MAX_JSON_DEPTH, nested_deeper_than, parse_json_body


def _chain(depth: int, as_list: bool = True) -> object:
    """A value nested ``depth`` deep, built without recursion."""
    value: object = 1
    for _ in range(depth):
        value = [value] if as_list else {"child": value}
    return value


def _chain_text(depth: int) -> bytes:
    return b"[" * depth + b"1" + b"]" * depth


def test_a_value_at_the_bound_is_taken_and_one_level_deeper_is_refused():
    at_limit, deeper = _chain(MAX_JSON_DEPTH), _chain(MAX_JSON_DEPTH + 1)
    assert parse_json_body(json.dumps(at_limit)) == at_limit
    with pytest.raises(ValueError, match=f"deeper than {MAX_JSON_DEPTH} levels"):
        parse_json_body(json.dumps(deeper))


def test_objects_count_like_lists_and_mix_with_them():
    assert not nested_deeper_than(_chain(MAX_JSON_DEPTH, as_list=False))
    assert nested_deeper_than(_chain(MAX_JSON_DEPTH + 1, as_list=False))
    mixed: object = 1
    for level in range(MAX_JSON_DEPTH + 1):  # one container too many, lists and objects mixed
        mixed = [mixed] if level % 2 else {"child": mixed}
    assert nested_deeper_than(mixed)
    assert not nested_deeper_than(
        {"params": {"arguments": {"locator": {"pages": [1, [{"note": "deep enough"}]]}}}}
    )


def test_the_walk_does_not_recurse_where_the_interpreter_cannot_even_repr_the_value():
    """The case the bound exists for. The parser takes a value nested tens of thousands deep, and
    the interpreter cannot ``repr`` one that deep any more, which is where the mcp package's own
    error report gives up and a request is left with no answer. A recursive walk would give up on
    the same value."""
    value = _chain(100_000)
    with pytest.raises(RecursionError):
        repr(value)
    assert nested_deeper_than(value)


def test_an_integer_past_the_digit_limit_is_a_plain_value_error_not_malformed_json():
    """The mcp package answers ``json.JSONDecodeError`` alone. The interpreter's digit limit
    raises a plain ``ValueError``, so ``except ValueError`` let that body on to the package's
    outer handler and a 500."""
    with pytest.raises(ValueError) as raised:
        parse_json_body(b'{"x":' + b"9" * 5000 + b"}")

    assert not isinstance(raised.value, json.JSONDecodeError)


@pytest.mark.parametrize(
    ("raw", "refusal"),
    [
        (b"{not json", json.JSONDecodeError),
        (b'{"a":"\xff"}', UnicodeDecodeError),
        (_chain_text(100_000), RecursionError),
    ],
)
def test_the_parser_s_own_refusals_reach_the_caller_unchanged(raw: bytes, refusal: type[Exception]):
    """A caller that answers malformed JSON another way tells ``json.JSONDecodeError`` from the
    rest by the type the parser raised."""
    with pytest.raises(refusal):
        parse_json_body(raw)
