"""Per-caller auth, ACL and short-term memory for the demo agent (split from main.py)."""

import logging
import os
from typing import Any

import yaml

try:  # pragma: no cover - import-path shim (package under pytest, top-level in the container)
    from .demo_models import Message
except ImportError:  # pragma: no cover
    from demo_models import Message

logger = logging.getLogger("main")

# Constant-time key comparison lives in the shared extensions/auth helper so the
# A2A fleet and the memory MCP server use ONE audited comparator. Same import
# shim as above: package import under pytest, file/stdlib fallback when baked
# into the container at /app/main.py (where the extensions package is absent).
try:  # pragma: no cover - import-path shim
    from extensions.auth.apikey import compare_secret
except Exception:  # pragma: no cover - container fallback

    import hmac

    def compare_secret(presented: str, expected: str) -> bool:
        """Fallback constant-time compare (mirrors extensions/auth/apikey.py)."""
        if not presented:
            return False
        return hmac.compare_digest(str(presented), str(expected))

class AgentState:
    """Agent 状态管理"""

    def __init__(self):
        self.agent_id = os.getenv("AGENT_ID", "agent_demo")
        self.agent_name = os.getenv("AGENT_NAME", "Demo")
        self.capabilities = []
        # EPHEMERAL conversation memory: in-process only (session_id -> messages).
        # This is NOT persisted — it lives in this process's heap and is lost on
        # restart/redeploy, and is not shared across replicas. It exists only to
        # give the demo agent short-term context within a single run; durable
        # memory is the orchestrator's Supabase-backed store, not this dict.
        self.memory: dict[str, list[Message]] = {}  # session_id -> messages
        self.other_agents: dict[str, dict[str, Any]] = {}
        # Per-caller auth + ACL state (populated by _load_config()).
        # caller_agent_id -> expected X-Agent-API-Key (constant-time compared).
        self.caller_keys: dict[str, str] = {}
        # caller_agent_ids permitted to call THIS agent (empty set => allow any
        # caller with a valid key, i.e. ACL not configured).
        self.allowed_callers: set[str] = set()
        # Optional action-level allowlist for THIS agent. None => all actions
        # allowed (no regression); a set => only those actions are permitted.
        self.allowed_actions: set[str] | None = None
        # Whether an ACL section was present in config (drives 403 enforcement).
        self.acl_configured: bool = False
        self._load_config()

    @staticmethod
    def _env_key_for(agent_id: str) -> str | None:
        """Return the per-agent API key from the environment, if set.

        Mapping: ``agent_alpha`` -> ``A2A_ALPHA_KEY`` (suffix after the leading
        ``agent_`` is upper-cased; docker-compose.test.yml uses exactly this
        scheme). Falls back to the bare ``<AGENT_ID-upper>`` form for ids that
        do not use the ``agent_`` prefix.
        """
        suffix = agent_id.removeprefix("agent_")
        candidates = [f"A2A_{suffix.upper()}_KEY", f"A2A_{agent_id.upper()}_KEY"]
        for name in candidates:
            val = os.getenv(name)
            if val:
                return val
        return None

    def _load_config(self):
        """加载 A2A 配置 (agents, per-caller key map, and ACL)."""
        # This agent's own expected key (callers must present THEIR key, but we
        # also seed the map with self so a self-call works in single-agent mode).
        own_key = self._env_key_for(self.agent_id) or os.getenv("A2A_API_KEY", "sk_test_key")
        self.own_key = own_key  # sent on OUTBOUND calls; peers check it against our id
        self.caller_keys = {self.agent_id: own_key}

        config: dict[str, Any] = {}
        try:
            with open(os.getenv("A2A_CONFIG_PATH", "/app/config/test_agents.yaml")) as f:
                config = yaml.safe_load(f) or {}
        except Exception as e:
            logger.warning(f"Failed to load config: {e}")
            config = {}

        agents = config.get("agents", {}) or {}

        # 加载自己的配置
        my_config = agents.get(self.agent_id, {}) or {}
        self.capabilities = my_config.get("capabilities", [])

        # 加载其他 Agent 的配置 + 构建 per-caller 密钥表
        for agent_id, agent_config in agents.items():
            agent_config = agent_config or {}
            if agent_id != self.agent_id:
                host = agent_config.get("host", agent_id)
                port = agent_config.get("port", 8000)
                self.other_agents[agent_id] = {
                    "name": agent_config.get("name", agent_id),
                    "base_url": f"http://{host}:{port}",
                    "capabilities": agent_config.get("capabilities", []),
                }
            # Expected key for this caller: prefer the per-agent env var, then
            # the yaml api_key placeholder. The yaml placeholders are documented
            # as non-auth fallbacks; the env var is the real source of truth.
            expected = self._env_key_for(agent_id) or agent_config.get("api_key")
            if expected:
                self.caller_keys[agent_id] = expected

        # 加载 ACL：who may call THIS agent
        acl = config.get("acl", {}) or {}
        if acl:
            self.acl_configured = True
            my_acl = acl.get(self.agent_id, {}) or {}
            self.allowed_callers = set(my_acl.get("can_be_called_by", []) or [])
            # Optional per-agent action allowlist. Absent => all actions allowed.
            actions = my_acl.get("allowed_actions")
            self.allowed_actions = set(actions) if actions is not None else None

        logger.info(
            f"Loaded config: {len(self.other_agents)} other agents, "
            f"{len(self.caller_keys)} caller keys, "
            f"acl_configured={self.acl_configured}, "
            f"allowed_callers={sorted(self.allowed_callers)}"
        )

    def auth_configured(self) -> bool:
        """True once a per-caller key map for OTHER agents has been loaded.

        Only the agent's own key is seeded by default; if peers are registered
        (from env keys or the config yaml) we are in "configured" mode and
        enforce strict per-caller verification. Otherwise we fall back to the
        legacy prefix check so the unconfigured/dev path keeps working.
        """
        return any(cid != self.agent_id for cid in self.caller_keys)

    def verify_caller(self, caller_agent: str, presented_key: str) -> bool:
        """Constant-time per-caller key check.

        Configured mode (peers registered): returns True only if
        ``caller_agent`` is known AND the presented key matches its expected key
        (compared with hmac.compare_digest). Unknown callers and key mismatches
        both return False (-> 401).

        Unconfigured/dev mode (no peer keys loaded): falls back to the legacy
        ``sk_a2a_`` prefix check so the demo runs without a config file.
        """
        if not presented_key:
            return False

        expected = self.caller_keys.get(caller_agent)
        if expected is not None:
            return compare_secret(presented_key, expected)

        # Caller has no registered key.
        if self.auth_configured() or self.acl_configured:
            # Strict mode: once ANY peer key or ACL is configured, an
            # unregistered caller is rejected (no prefix bypass). This fails
            # closed for a misconfigured multi-agent deploy.
            return False
        # Dev fallback (truly zero-config single-agent demo only): accept any
        # well-formed A2A key. Unreachable whenever auth/ACL config exists.
        return presented_key.startswith("sk_a2a_")

    def caller_allowed(self, caller_agent: str) -> bool:
        """ACL check: may ``caller_agent`` call THIS agent? (-> 403 if False).

        When no ACL section is configured, any authenticated caller is allowed
        (keeps the existing fleet working when acl is omitted). When an ACL is
        configured, the caller must appear in this agent's ``can_be_called_by``.
        """
        if not self.acl_configured:
            return True
        return caller_agent in self.allowed_callers

    def action_allowed(self, action: str) -> bool:
        """Action-level ACL: may this action be invoked on THIS agent?

        When no action allowlist is configured (the default), every action is
        permitted. When ``allowed_actions`` is set, only listed actions pass
        (others -> 403). This is independent of the unknown-action -> 400 path:
        unknown actions are rejected by the dispatcher AFTER auth/ACL succeed.
        """
        if self.allowed_actions is None:
            return True
        return action in self.allowed_actions

    def add_message(self, session_id: str, role: str, content: str):
        """添加消息到记忆"""
        if session_id not in self.memory:
            self.memory[session_id] = []
        self.memory[session_id].append(Message(role=role, content=content))

    def get_messages(self, session_id: str) -> list[Message]:
        """获取会话消息"""
        return self.memory.get(session_id, [])

    def get_context_str(self, session_id: str) -> str:
        """获取上下文字符串"""
        messages = self.get_messages(session_id)
        if not messages:
            return ""
        return "\n".join([f"{m.role}: {m.content}" for m in messages[-5:]])
