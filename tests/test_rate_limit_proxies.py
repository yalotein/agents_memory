"""Trusted-proxy defaults: the platform honors X-Forwarded-For only from loopback (native gateway)
or a configured proxy, so each Workbench user gets their own per-IP budget and nobody can spoof one."""

from starlette.requests import Request

from extensions.custom_services.langchain_agent import rate_limit as rl


def _request(xff: str, peer: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "client": (peer, 1234),
                    "headers": [(b"x-forwarded-for", xff.encode())]})


def test_default_trusts_the_loopback_gateway_only(monkeypatch):
    monkeypatch.setenv("AGENT_TRUSTED_PROXIES", "")  # the secrets.env.example blank line
    assert rl.client_ip(_request("203.0.113.7", "127.0.0.1")) == "203.0.113.7"
    assert rl.client_ip(_request("203.0.113.8", "::1")) == "203.0.113.8"
    # A spoofed header from an untrusted peer is ignored.
    assert rl.client_ip(_request("203.0.113.9", "198.51.100.7")) == "198.51.100.7"
    assert rl.MiddlewareConfig().trusted_proxies == rl.DEFAULT_TRUSTED_PROXIES


def test_configured_list_replaces_the_default(monkeypatch):
    monkeypatch.setenv("AGENT_TRUSTED_PROXIES", "10.0.0.0/8")
    assert rl.client_ip(_request("203.0.113.7", "127.0.0.1")) == "127.0.0.1"
    assert rl.client_ip(_request("203.0.113.7", "10.1.2.3")) == "203.0.113.7"


def test_hostname_entry_trusts_its_resolved_address(monkeypatch):
    monkeypatch.setenv("AGENT_TRUSTED_PROXIES", "localhost")  # compose passes "gateway"
    assert rl.client_ip(_request("203.0.113.7", "127.0.0.1")) == "203.0.113.7"
    assert rl.client_ip(_request("203.0.113.7", "198.51.100.7")) == "198.51.100.7"
