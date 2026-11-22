"""scripts/chat_with_agent.py posts to the 0.3 agent route with the body it expects."""

from agents_memory.platform.app_routes_agent import AgentMessageRequest
from scripts import chat_with_agent


def test_send_message_targets_the_v1_agent_route(monkeypatch):
    calls = []
    monkeypatch.setattr(chat_with_agent.httpx, "post", lambda url, **kw: calls.append((url, kw)))
    chat_with_agent.send_message("sk_am_test", "thread-1", "hello")
    ((url, kw),) = calls
    assert url.endswith("/am/v1/agent/messages")
    assert kw["headers"] == {"Authorization": "Bearer sk_am_test"}
    AgentMessageRequest.model_validate(kw["json"])  # the route accepts this body
    assert kw["json"] == {"thread_id": "thread-1", "message": "hello"}
