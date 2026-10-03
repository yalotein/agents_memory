"""CQ-01: the auth-envelope helper is single-sourced in ``envelope.py``.

The closed ``UNAUTHORIZED`` envelope shape is pinned here: both historical
call sites (``server._guard`` and the CLI's ``main()`` error paths) used the
same hand-built mapping, and the extraction must not change a single byte of
what a client sees. These tests lock the shape and the parity of the imports.
"""

from __future__ import annotations

from extensions.auth.apikey import AuthError
from extensions.memory import cli as cli_mod
from extensions.memory import server as server_mod
from extensions.memory.envelope import auth_envelope
from extensions.memory.errors import MemoryErrorCode, MemoryErrorDetail

# Fields every MemoryErrorDetail carries; timestamp/request_id are per-instance
# volatile and pinned only as present, not by value.
_STABLE_ERROR_FIELDS = ("code", "message", "details")


def _stable(res: dict) -> dict:
    return {k: v for k, v in res["error"].items() if k in _STABLE_ERROR_FIELDS}


def _expected(reason: str, message: str) -> dict:
    detail = MemoryErrorDetail(
        code=MemoryErrorCode.UNAUTHORIZED,
        message=message,
        details={"reason": reason},
    )
    return {k: v for k, v in detail.to_dict().items() if k in _STABLE_ERROR_FIELDS}


def test_auth_envelope_shape_pins_closed_unauthorized_contract():
    res = auth_envelope(AuthError("bad key", reason="unknown"))
    assert set(res.keys()) == {"error"}
    assert _stable(res) == _expected("unknown", "bad key")
    # The detail also carries its volatile fields, as it always did.
    assert "timestamp" in res["error"]
    assert "request_id" in res["error"]


def test_auth_envelope_message_falls_back_when_empty():
    res = auth_envelope(AuthError("", reason="missing"))
    assert _stable(res) == _expected("missing", "authentication failed")


def test_auth_envelope_carries_stable_reason_not_the_key():
    res = auth_envelope(AuthError("presented-key-material", reason="revoked"))
    # The stable machine-readable reason travels in details — the envelope
    # adds nothing else there (the presented credential never lands in it).
    assert res["error"]["details"] == {"reason": "revoked"}
    assert "presented-key-material" not in str(res["error"]["details"])
    # message is str(exc) verbatim (historical, byte-identical behavior).
    assert res["error"]["message"] == "presented-key-material"


def test_server_and_cli_import_the_shared_helper():
    """Both historical call sites now bind the SAME function object."""
    assert server_mod._auth_envelope is auth_envelope
    assert cli_mod._auth_envelope is auth_envelope


def test_server_and_cli_envelopes_match_shared_helper_output():
    exc = AuthError("unknown key", reason="unknown")
    expected = _stable(auth_envelope(exc))
    # Compare the stable projection: timestamp/request_id are per-instance
    # volatile and identical by construction, not by call site.
    assert _stable(server_mod._auth_envelope(exc)) == expected
    assert _stable(cli_mod._auth_envelope(exc)) == expected
