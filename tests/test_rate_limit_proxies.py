"""Trusted-proxy defaults: the platform honors X-Forwarded-For only from loopback (native gateway)
or a configured proxy, so each Workbench user gets their own per-IP budget and nobody can spoof one."""

from starlette.requests import Request

from agents_memory.platform import rate_limit as rl


def _request(xff: str, peer: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "client": (peer, 1234),
            "headers": [(b"x-forwarded-for", xff.encode())],
        }
    )


def test_default_trusts_the_loopback_gateway_only(monkeypatch):
    monkeypatch.setenv("AGENT_TRUSTED_PROXIES", "")  # the config/secrets.env.example blank line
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


def test_a_spoofed_left_entry_loses_to_what_the_trusted_proxy_appended(monkeypatch):
    monkeypatch.setenv("AGENT_TRUSTED_PROXIES", "10.0.0.0/8")
    assert rl.client_ip(_request("1.2.3.4, 203.0.113.7", "10.1.2.3")) == "203.0.113.7"
    assert rl.client_ip(_request("1.2.3.4, 203.0.113.7, 10.9.9.9", "10.1.2.3")) == "203.0.113.7"


async def test_gateway_takes_the_forwarded_address_only_from_listed_proxies(monkeypatch):
    from agents_memory.platform.gateway.proxy import CLIENT_ADDRESS, ClientAddress

    seen: list = []

    async def app(scope, receive, send):
        seen.append(CLIENT_ADDRESS.get())

    def scope(peer: str) -> dict:
        return {
            "type": "http",
            "method": "GET",
            "path": "/",
            "client": (peer, 1),
            "headers": [(b"x-forwarded-for", b"1.2.3.4, 203.0.113.7")],
        }

    monkeypatch.delenv("AM_GATEWAY_TRUSTED_PROXIES", raising=False)
    await ClientAddress(app)(scope("127.0.0.1"), None, None)  # unset: even loopback is not a proxy
    monkeypatch.setenv("AM_GATEWAY_TRUSTED_PROXIES", "127.0.0.1")
    listed = ClientAddress(app)
    await listed(scope("127.0.0.1"), None, None)
    await listed(scope("198.51.100.7"), None, None)
    assert seen == ["127.0.0.1", "203.0.113.7", "198.51.100.7"]
