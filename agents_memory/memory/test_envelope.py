"""CQ-01: the auth-envelope helper is single-sourced in ``envelope.py``.

The closed ``UNAUTHORIZED`` envelope is pinned here: ``server._guard`` and the
CLI's ``main()`` error paths share one mapping, rendered from the error catalog
(P4-2). These tests lock the shape and the parity of the imports.
"""

from __future__ import annotations

from agents_memory.auth.apikey import AuthError
from agents_memory.memory import cli as cli_mod
from agents_memory.memory import server as server_mod
from agents_memory.memory.envelope import auth_envelope
from agents_memory.memory.error_catalog import hint

_UNAUTHORIZED_EN = "Sign-in required, or the access key is not valid."


def test_auth_envelope_shape_is_the_catalog_unauthorized_body():
    res = auth_envelope(AuthError("bad key", reason="unknown"))
    assert res == {
        "error": {
            "code": "UNAUTHORIZED",
            "message": _UNAUTHORIZED_EN,
            "message_zh": "需要登录，或访问密钥无效。",
            "request_id": None,
            "details": {"reason": "unknown"},
        }
    }
    # The hint names the env var a client should set (Review Focus 5).
    assert "AGENTS_MEMORY_API_KEY" in hint("UNAUTHORIZED", "en")


def test_auth_envelope_carries_stable_reason_not_the_key():
    res = auth_envelope(AuthError("presented-key-material", reason="revoked"))
    # Only the stable reason travels; neither the exception text nor the key does.
    assert res["error"]["details"] == {"reason": "revoked"}
    assert "presented-key-material" not in str(res)
    assert res["error"]["message"] == _UNAUTHORIZED_EN


def test_server_and_cli_import_the_shared_helper():
    """Both historical call sites now bind the SAME function object."""
    assert server_mod._auth_envelope is auth_envelope
    assert cli_mod._auth_envelope is auth_envelope


def test_server_and_cli_envelopes_match_shared_helper_output():
    exc = AuthError("unknown key", reason="unknown")
    expected = auth_envelope(exc)
    assert server_mod._auth_envelope(exc) == expected
    assert cli_mod._auth_envelope(exc) == expected
