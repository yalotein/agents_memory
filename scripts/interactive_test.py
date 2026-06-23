#!/usr/bin/env python3
"""
交互式多智能体测试工具

这是一个可以手动测试多智能体对话的交互式工具。
模拟真实的"方案讨论"场景，让用户与多个 Agent 进行对话。

运行前请先启动测试环境:
    docker compose -f docker-compose.test.yml up -d --build

运行测试:
    python scripts/interactive_test.py

命令:
    /help           - 显示帮助
    /agents         - 列出所有 Agent
    /skills         - 列出所有可用 Skills
    /log            - 显示/隐藏日志
    /trace          - 显示/隐藏 Trace ID
    /save           - 保存当前会话
    /load <file>    - 加载会话
    /exit           - 退出

示例交互:
    > 你好，我想测试多智能体系统
    [Agent Alpha] 您好！我是 Alpha，我可以帮助您...
    [Trace: trace-abc123]

    > 请问 Beta 怎么看？
    [Agent Alpha] 我来询问 Beta...
    [Trace: trace-abc123] [A2A Call] Alpha -> Beta: ask_opinion
    [Agent Beta] 我觉得这个问题需要考虑...
"""

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, List
import httpx

# ============== 配置 ==============

AGENTS = {
    "agent_alpha": {"name": "Alpha", "url": "http://localhost:8010"},
    "agent_beta": {"name": "Beta", "url": "http://localhost:8011"},
    "agent_gamma": {"name": "Gamma", "url": "http://localhost:8012"},
}

API_KEYS = {
    "agent_alpha": os.environ.get("A2A_ALPHA_KEY", "sk_a2a_agent_alpha_CHANGEME"),
    "agent_beta": os.environ.get("A2A_BETA_KEY", "sk_a2a_agent_beta_CHANGEME"),
    "agent_gamma": os.environ.get("A2A_GAMMA_KEY", "sk_a2a_agent_gamma_CHANGEME"),
}

COLORS = {
    "user": "\033[94m",  # 蓝色
    "alpha": "\033[92m",  # 绿色
    "beta": "\033[93m",  # 黄色
    "gamma": "\033[95m",  # 紫色
    "system": "\033[96m",  # 青色
    "error": "\033[91m",  # 红色
    "reset": "\033[0m",
}

# ============== 状态管理 ==============


class TestSession:
    """测试会话状态"""

    def __init__(self):
        self.current_agent = "agent_alpha"
        self.session_id = f"session-{int(datetime.now(timezone.utc).timestamp())}"
        self.trace_id = None
        self.show_log = True
        self.show_trace = True
        self.history: List[Dict[str, Any]] = []
        self.save_path = Path(__file__).parent.parent / "test_sessions"

    def add_message(self, role: str, content: str, agent_id: str = None):
        """添加消息到历史"""
        self.history.append(
            {
                "role": role,
                "content": content,
                "agent_id": agent_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def save(self, filename: str = None):
        """保存会话"""
        if filename is None:
            filename = f"session_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"

        self.save_path.mkdir(parents=True, exist_ok=True)
        filepath = self.save_path / filename

        with open(filepath, "w") as f:
            json.dump(
                {
                    "session_id": self.session_id,
                    "current_agent": self.current_agent,
                    "history": self.history,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
                f,
                indent=2,
                ensure_ascii=False,
            )

        return filepath

    def load(self, filename: str):
        """加载会话"""
        filepath = self.save_path / filename
        if not filepath.exists():
            print(f"{COLORS['error']}文件不存在: {filepath}{COLORS['reset']}")
            return False

        with open(filepath) as f:
            data = json.load(f)
            self.session_id = data.get("session_id", self.session_id)
            self.current_agent = data.get("current_agent", self.current_agent)
            self.history = data.get("history", [])

        return True


session = TestSession()

# ============== 工具函数 ==============


def print_colored(text: str, color: str = "reset"):
    """打印彩色文本"""
    color_code = COLORS.get(color, COLORS["reset"])
    print(f"{color_code}{text}{COLORS['reset']}")


def log(message: str, level: str = "INFO"):
    """打印日志"""
    if session.show_log:
        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        print_colored(f"  [{timestamp}] [{level}] {message}", "system")


def get_agent_color(agent_id: str) -> str:
    """获取 Agent 颜色"""
    return agent_id.replace("agent_", "")


# ============== Agent 通信 ==============


async def chat_with_agent(agent_id: str, message: str) -> Optional[str]:
    """与 Agent 聊天"""
    url = f"{AGENTS[agent_id]['url']}/chat"
    body = {"message": message, "session_id": session.session_id}

    log(f"POST {url}")
    log(f"Body: {message[:50]}...")

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, json=body)

            if response.status_code == 200:
                data = response.json()
                reply = data.get("reply", "")
                trace = data.get("trace_id")

                if trace and not session.trace_id:
                    session.trace_id = trace

                return reply
            else:
                log(f"Error: HTTP {response.status_code}", "ERROR")
                log(f"Response: {response.text}", "ERROR")
                return None
    except Exception as e:
        log(f"Exception: {e}", "ERROR")
        return None


async def a2a_call(caller: str, callee: str, action: str, params: Dict[str, Any]) -> Optional[Dict]:
    """发起 A2A 调用"""
    url = f"{AGENTS[callee]['url']}/a2a/call"

    headers = {
        "X-Agent-API-Key": API_KEYS[caller],
        "X-Request-ID": f"req-{int(datetime.now(timezone.utc).timestamp() * 1000)}",
        "X-Caller-Agent": caller,
        "Content-Type": "application/json",
    }
    if session.trace_id:
        headers["X-Trace-ID"] = session.trace_id
    else:
        session.trace_id = f"trace-{int(datetime.now(timezone.utc).timestamp() * 1000)}"

    body = {
        "agent_type": callee,
        "action": action,
        "params": params,
        "context": {"session_id": session.session_id},
    }

    log(f"[A2A] {caller} -> {callee}: {action}")

    if session.show_trace:
        print_colored(
            f"  [Trace: {session.trace_id}] [A2A Call] {caller} -> {callee}: {action}", "system"
        )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, json=body, headers=headers)

            if response.status_code == 200:
                return response.json()
            else:
                log(f"A2A Error: HTTP {response.status_code}", "ERROR")
                return None
    except Exception as e:
        log(f"A2A Exception: {e}", "ERROR")
        return None


async def get_agent_info(agent_id: str) -> Optional[Dict]:
    """获取 Agent 信息"""
    url = f"{AGENTS[agent_id]['url']}/health"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            if response.status_code == 200:
                return response.json()
    except Exception:
        pass
    return None


async def list_agents(agent_id: str = None) -> List[Dict]:
    """列出所有 Agent"""
    results = []

    if agent_id:
        url = f"{AGENTS[agent_id]['url']}/a2a/agents"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                if response.status_code == 200:
                    data = response.json()
                    for aid, info in data.get("agents", {}).items():
                        results.append(
                            {
                                "id": aid,
                                "name": info.get("name", aid),
                                "capabilities": info.get("capabilities", []),
                            }
                        )
        except Exception:
            pass
    else:
        # 从本地配置获取
        for aid, info in AGENTS.items():
            health = await get_agent_info(aid)
            results.append(
                {
                    "id": aid,
                    "name": info["name"],
                    "url": info["url"],
                    "health": health is not None,
                    "capabilities": health.get("capabilities", []) if health else [],
                }
            )

    return results


async def list_skills(agent_id: str) -> List[Dict]:
    """列出 Agent 的 Skills"""
    url = f"{AGENTS[agent_id]['url']}/a2a/skills"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            if response.status_code == 200:
                data = response.json()
                return data.get("skills", [])
    except Exception:
        pass
    return []


# ============== 命令处理 ==============


async def process_command(cmd: str) -> bool:
    """处理命令"""
    parts = cmd.strip().split()
    command = parts[0].lower()

    if command == "/help":
        print_colored(
            """
可用命令:
  /help           - 显示帮助
  /agents         - 列出所有 Agent
  /skills [agent] - 列出 Skills（可指定 Agent）
  /switch <agent> - 切换当前 Agent
  /log            - 显示/隐藏日志
  /trace          - 显示/隐藏 Trace ID
  /save [file]    - 保存当前会话
  /load <file>    - 加载会话
  /history        - 显示对话历史
  /clear          - 清空屏幕
  /exit           - 退出

使用方式:
  直接输入消息与当前 Agent 对话
  提及其他 Agent 名称会自动触发 A2A 询问
        """,
            "system",
        )
        return True

    elif command == "/agents":
        agents = await list_agents()
        print_colored("\n可用 Agent:", "system")
        for agent in agents:
            health = "✓" if agent.get("health", True) else "✗"
            print_colored(
                f"  {health} {agent['id']}: {agent['name']}", get_agent_color(agent["id"])
            )
            if agent.get("capabilities"):
                print_colored(f"      Skills: {', '.join(agent['capabilities'])}", "system")
        print()
        return True

    elif command == "/skills":
        target = parts[1] if len(parts) > 1 else session.current_agent
        skills = await list_skills(target)
        print_colored(f"\n{AGENTS[target]['name']} 的 Skills:", "system")
        for skill in skills:
            print_colored(f"  • {skill['name']}: {skill['description']}", get_agent_color(target))
            params = skill.get("parameters", {})
            if params:
                print_colored(f"      参数: {params}", "system")
        print()
        return True

    elif command == "/switch":
        if len(parts) < 2:
            print_colored("用法: /switch <agent_id>", "error")
            return True
        target = parts[1]
        if target not in AGENTS:
            print_colored(f"未知的 Agent: {target}", "error")
            return True
        session.current_agent = target
        print_colored(f"已切换到 {AGENTS[target]['name']} ({target})", get_agent_color(target))
        return True

    elif command == "/log":
        session.show_log = not session.show_log
        print_colored(f"日志输出: {'启用' if session.show_log else '禁用'}", "system")
        return True

    elif command == "/trace":
        session.show_trace = not session.show_trace
        print_colored(f"Trace ID 显示: {'启用' if session.show_trace else '禁用'}", "system")
        return True

    elif command == "/save":
        filename = parts[1] if len(parts) > 1 else None
        filepath = session.save(filename)
        print_colored(f"会话已保存到: {filepath}", "system")
        return True

    elif command == "/load":
        if len(parts) < 2:
            print_colored("用法: /load <filename>", "error")
            return True
        if session.load(parts[1]):
            print_colored(f"会话已加载: {parts[1]}", "system")
            # 显示历史
            for msg in session.history:
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                agent_id = msg.get("agent_id", "")
                if role == "user":
                    print_colored(f"[你] {content}", "user")
                else:
                    print_colored(
                        f"[{AGENTS[agent_id]['name']}] {content}", get_agent_color(agent_id)
                    )
        return True

    elif command == "/history":
        print_colored("\n对话历史:", "system")
        for i, msg in enumerate(session.history):
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            print(f"{i + 1}. [{role}] {content[:100]}...")
        print()
        return True

    elif command == "/clear":
        print("\033c", end="")
        return True

    elif command == "/exit":
        return False

    return False


async def process_message(message: str):
    """处理用户消息"""
    # 检查是否需要询问其他 Agent
    message_lower = message.lower()
    target_agent = None

    for agent_id, agent_info in AGENTS.items():
        if agent_info["name"].lower() in message_lower and agent_id != session.current_agent:
            target_agent = agent_id
            break

    if target_agent:
        # 通过 A2A 询问其他 Agent
        print_colored(
            f"[{AGENTS[session.current_agent]['name']}] 我来询问 {AGENTS[target_agent]['name']}...",
            get_agent_color(session.current_agent),
        )

        result = await a2a_call(
            session.current_agent, target_agent, "ask_opinion", {"question": message}
        )

        if result and result.get("status") == "success":
            reply = result.get("data", {}).get("opinion", "")
            print_colored(
                f"[{AGENTS[target_agent]['name']}] {reply}", get_agent_color(target_agent)
            )
            session.add_message("assistant", reply, target_agent)
        else:
            print_colored(f"询问 {AGENTS[target_agent]['name']} 失败", "error")
    else:
        # 与当前 Agent 直接对话
        reply = await chat_with_agent(session.current_agent, message)
        if reply:
            print_colored(
                f"[{AGENTS[session.current_agent]['name']}] {reply}",
                get_agent_color(session.current_agent),
            )
            session.add_message("assistant", reply, session.current_agent)
        else:
            print_colored("没有收到回复", "error")

    session.add_message("user", message)


# ============== 主程序 ==============


async def main():
    """主循环"""
    print_colored("#" * 60, "system")
    print_colored("# 交互式多智能体测试工具", "system")
    print_colored("#" * 60, "system")
    print()
    print_colored(
        f"当前 Agent: {AGENTS[session.current_agent]['name']} ({session.current_agent})",
        get_agent_color(session.current_agent),
    )
    print_colored(f"Session ID: {session.session_id}", "system")
    print_colored("输入 /help 查看帮助", "system")
    print()

    # 检查 Agent 连接
    print_colored("检查 Agent 连接...", "system")
    for agent_id, info in AGENTS.items():
        health = await get_agent_info(agent_id)
        status = "✓" if health else "✗"
        color = get_agent_color(agent_id) if health else "error"
        print_colored(f"  {status} {agent_id}: {info['name']}", color)
    print()

    # 主循环
    while True:
        try:
            user_input = input("> ").strip()

            if not user_input:
                continue

            if user_input.startswith("/"):
                should_continue = await process_command(user_input)
                if not should_continue:
                    break
            else:
                await process_message(user_input)

        except KeyboardInterrupt:
            print_colored("\n测试中断", "error")
            break
        except EOFError:
            break

    # 退出前保存
    print_colored("\n保存会话...", "system")
    session.save()
    print_colored("再见！", "system")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nBye!")
        sys.exit(0)
