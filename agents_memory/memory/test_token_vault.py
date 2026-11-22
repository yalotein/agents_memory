"""TokenVault: AES-GCM sealing of per-workspace RAGFlow tokens (P10-2)."""

from __future__ import annotations

import base64
import os

import pytest

from agents_memory.memory.token_vault import TokenVault, parse_key_ring

K1, K0 = os.urandom(32), os.urandom(32)


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def test_round_trip_binds_scope():
    v = TokenVault({"k1": K1}, "k1")
    s = v.seal("team_a", "ragflow-tok")
    assert s.startswith("k1:") and "ragflow-tok" not in s and v.open("team_a", s) == "ragflow-tok"
    with pytest.raises(ValueError):
        v.open("team_b", s)


def test_tamper_and_unknown_kid_raise():
    v = TokenVault({"k1": K1}, "k1")
    _kid, body = v.seal("u_a", "t").split(":", 1)
    for bad in (f"k1:{body[:-4]}AAAA", f"k9:{body}", "k1:not-base64!", "nokid"):
        with pytest.raises(ValueError):
            v.open("u_a", bad)


def test_old_key_opens_and_needs_rekey():
    old = TokenVault({"k0": K0}, "k0").seal("u_a", "t")
    v = TokenVault({"k1": K1, "k0": K0}, "k1")
    assert (
        v.open("u_a", old) == "t" and v.needs_rekey(old) and not v.needs_rekey(v.seal("u_a", "t"))
    )


def test_from_env(monkeypatch):
    monkeypatch.delenv("AM_RAGFLOW_TOKEN_KEYS", raising=False)
    assert TokenVault.from_env() is None
    with pytest.raises(ValueError):
        parse_key_ring("k1:" + b64(os.urandom(16)))
    with pytest.raises(ValueError):
        parse_key_ring(f"k1:{b64(K1)},k1:{b64(K0)}")
    with pytest.raises(ValueError):
        parse_key_ring(f"K-1:{b64(K1)}")
    keys, active = parse_key_ring(f"k1:{b64(K1)},k0:{b64(K0)}")
    assert active == "k1" and set(keys) == {"k1", "k0"}
    monkeypatch.setenv("AM_RAGFLOW_TOKEN_KEYS", f"k1:{b64(K1)}")
    vault = TokenVault.from_env()
    assert vault is not None and vault.open("u_a", vault.seal("u_a", "t")) == "t"
