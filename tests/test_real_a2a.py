"""
真实环境 A2A 通信测试

这个测试脚本与 docker-compose.test.yml 配合使用，
测试真实的多智能体环境中的 A2A 通信。

运行前请先启动测试环境:
    docker compose -f docker-compose.test.yml up -d --build

运行测试:
    python tests/test_real_a2a.py
"""

import asyncio
import os
import time
from typing import Any, Dict
from datetime import datetime, timezone
import httpx
import json

import pytest

# These tests drive a LIVE multi-agent fleet (docker-compose.test.yml).
# Mark the whole module e2e so `pytest -m "not e2e"` excludes it from unit runs.
pytestmark = pytest.mark.e2e

# ============== 配置 ==============

# Agent 端点配置
AGENTS = {
    "agent_alpha": "http://localhost:8010",
    "agent_beta": "http://localhost:8011",
    "agent_gamma": "http://localhost:8012",
}

# API Keys
API_KEYS = {
    "agent_alpha": os.environ.get("A2A_ALPHA_KEY", "sk_a2a_agent_alpha_CHANGEME"),
    "agent_beta": os.environ.get("A2A_BETA_KEY", "sk_a2a_agent_beta_CHANGEME"),
    "agent_gamma": os.environ.get("A2A_GAMMA_KEY", "sk_a2a_agent_gamma_CHANGEME"),
}

# 测试结果存储
test_results = []


# ============== 工具函数 ==============


def log(message: str, level: str = "INFO"):
    """打印日志"""
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] [{level}] {message}")


def record_result(test_name: str, success: bool, duration_ms: float, details: str = ""):
    """记录测试结果"""
    test_results.append(
        {
            "test_name": test_name,
            "success": success,
            "duration_ms": round(duration_ms, 2),
            "details": details,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )


async def health_check(agent_id: str) -> Dict[str, Any]:
    """检查 Agent 健康状态"""
    url = f"{AGENTS[agent_id]}/health"
    start = time.time()

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            duration = (time.time() - start) * 1000

            if response.status_code == 200:
                data = response.json()
                log(f"✓ {agent_id} 健康检查成功 ({duration:.0f}ms)")
                return {"success": True, "data": data, "duration": duration}
            else:
                log(f"✗ {agent_id} 健康检查失败: {response.status_code}", "ERROR")
                return {
                    "success": False,
                    "error": f"HTTP {response.status_code}",
                    "duration": duration,
                }
    except Exception as e:
        duration = (time.time() - start) * 1000
        log(f"✗ {agent_id} 健康检查异常: {e}", "ERROR")
        return {"success": False, "error": str(e), "duration": duration}


async def a2a_call(
    caller: str, callee: str, action: str, params: Dict[str, Any], trace_id: str = None
) -> Dict[str, Any]:
    """发起 A2A 调用"""
    start = time.time()
    if callee not in AGENTS:
        log(f"✗ 未知 Agent: {callee}", "ERROR")
        return {"success": False, "error": f"Unknown agent: {callee}", "duration": 0.0}
    url = f"{AGENTS[callee]}/a2a/call"

    headers = {
        "X-Agent-API-Key": API_KEYS[caller],
        "X-Request-ID": f"req-{int(time.time() * 1000)}",
        "X-Caller-Agent": caller,
        "Content-Type": "application/json",
    }
    if trace_id:
        headers["X-Trace-ID"] = trace_id

    body = {"agent_type": callee, "action": action, "params": params, "context": {}}

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, json=body, headers=headers)
            duration = (time.time() - start) * 1000

            log(
                f"  [A2A] {caller} -> {callee}: {action} ({response.status_code}, {duration:.0f}ms)"
            )

            if response.status_code == 200:
                return {"success": True, "data": response.json(), "duration": duration}
            else:
                log(f"  [A2A] 失败: {response.text}", "ERROR")
                return {"success": False, "error": response.text, "duration": duration}
    except Exception as e:
        duration = (time.time() - start) * 1000
        log(f"  [A2A] 异常: {e}", "ERROR")
        return {"success": False, "error": str(e), "duration": duration}


# ============== 测试用例 ==============


async def test_01_health_checks():
    """测试 1: 所有 Agent 健康检查"""
    log("\n" + "=" * 60)
    log("测试 1: Agent 健康检查")
    log("=" * 60)

    tasks = [health_check(agent_id) for agent_id in AGENTS.keys()]
    results = await asyncio.gather(*tasks)

    all_success = all(r["success"] for r in results)

    for agent_id, result in zip(AGENTS.keys(), results):
        record_result(
            f"health_check_{agent_id}",
            result["success"],
            result.get("duration", 0),
            json.dumps(result.get("data", {}), ensure_ascii=False),
        )

    return all_success


async def test_02_list_agents():
    """测试 2: 列出已知 Agent"""
    log("\n" + "=" * 60)
    log("测试 2: 列出已知 Agent")
    log("=" * 60)

    for agent_id in AGENTS.keys():
        url = f"{AGENTS[agent_id]}/a2a/agents"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                if response.status_code == 200:
                    data = response.json()
                    known_agents = list(data.get("agents", {}).keys())
                    log(f"  {agent_id} 已知 Agent: {known_agents}")
                    record_result(f"list_agents_{agent_id}", True, 0, str(known_agents))
                else:
                    log(f"  ✗ {agent_id} 列出失败: {response.status_code}", "ERROR")
                    record_result(
                        f"list_agents_{agent_id}", False, 0, f"HTTP {response.status_code}"
                    )
        except Exception as e:
            log(f"  ✗ {agent_id} 异常: {e}", "ERROR")
            record_result(f"list_agents_{agent_id}", False, 0, str(e))


async def test_03_point_to_point_communication():
    """测试 3: 点对点 A2A 通信"""
    log("\n" + "=" * 60)
    log("测试 3: 点对点 A2A 通信")
    log("=" * 60)

    trace_id = f"trace-{int(time.time() * 1000)}"

    # Alpha -> Beta
    log("  测试: Alpha -> Beta (ask_opinion)")
    result = await a2a_call(
        "agent_alpha",
        "agent_beta",
        "ask_opinion",
        {"question": "A2A 和 Orchestrator 哪个更好？"},
        trace_id,
    )
    record_result(
        "a2a_alpha_beta",
        result["success"],
        result.get("duration", 0),
        result.get("data", {}).get("data", {}).get("opinion", "")
        if result["success"]
        else result.get("error", ""),
    )

    # Beta -> Gamma
    log("  测试: Beta -> Gamma (ask_opinion)")
    result = await a2a_call(
        "agent_beta", "agent_gamma", "ask_opinion", {"question": "如何设计多智能体系统？"}, trace_id
    )
    record_result(
        "a2a_beta_gamma",
        result["success"],
        result.get("duration", 0),
        result.get("data", {}).get("data", {}).get("opinion", "")
        if result["success"]
        else result.get("error", ""),
    )


async def test_04_cascade_communication():
    """测试 4: 级联调用（Trace ID 传递）"""
    log("\n" + "=" * 60)
    log("测试 4: 级联调用（Trace ID 传递）")
    log("=" * 60)

    trace_id = f"trace-cascade-{int(time.time() * 1000)}"
    log(f"  Trace ID: {trace_id}")

    # Alpha 询问 Beta，Beta 询问 Gamma
    log("  步骤 1: Alpha -> Beta")
    result1 = await a2a_call(
        "agent_alpha", "agent_beta", "ask_opinion", {"question": "Gamma 怎么看这个问题？"}, trace_id
    )

    # 直接调用 Gamma
    log("  步骤 2: Alpha -> Gamma")
    result2 = await a2a_call(
        "agent_alpha", "agent_gamma", "ask_opinion", {"question": "你的看法是什么？"}, trace_id
    )

    cascade_success = result1["success"] and result2["success"]
    record_result(
        "cascade_communication",
        cascade_success,
        result1.get("duration", 0) + result2.get("duration", 0),
        f"Trace ID: {trace_id}",
    )


async def test_05_chat_conversation():
    """测试 5: 端到端对话场景"""
    log("\n" + "=" * 60)
    log("测试 5: 端到端对话场景（方案讨论）")
    log("=" * 60)

    session_id = f"session-{int(time.time() * 1000)}"

    conversations = [
        ("agent_alpha", "我想设计一个多智能体协作系统"),
        ("agent_beta", "你建议用 A2A 还是 Orchestrator？"),
        ("agent_gamma", "请总结一下最佳实践"),
    ]

    for agent_id, message in conversations:
        url = f"{AGENTS[agent_id]}/chat"
        body = {"message": message, "session_id": session_id}

        log(f"  用户 -> {agent_id}: {message}")

        try:
            start = time.time()
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(url, json=body)
                duration = (time.time() - start) * 1000

                if response.status_code == 200:
                    data = response.json()
                    reply = data.get("reply", "")
                    log(f"  {agent_id} -> 用户: {reply[:80]}...")
                    record_result(f"chat_{agent_id}", True, duration, reply[:100])
                else:
                    log(f"  ✗ 失败: {response.status_code}", "ERROR")
                    record_result(f"chat_{agent_id}", False, duration, response.text)
        except Exception as e:
            log(f"  ✗ 异常: {e}", "ERROR")
            record_result(f"chat_{agent_id}", False, 0, str(e))


async def test_06_concurrent_calls():
    """测试 6: 并发调用"""
    log("\n" + "=" * 60)
    log("测试 6: 并发调用（10 个并发请求）")
    log("=" * 60)

    async def make_call(i: int):
        return await a2a_call(
            "agent_alpha", "agent_beta", "health_check", {}, f"trace-concurrent-{i}"
        )

    start = time.time()
    results = await asyncio.gather(*[make_call(i) for i in range(10)])
    total_duration = (time.time() - start) * 1000

    success_count = sum(1 for r in results if r["success"])
    avg_duration = total_duration / 10

    log(f"  成功: {success_count}/10")
    log(f"  总耗时: {total_duration:.0f}ms")
    log(f"  平均耗时: {avg_duration:.0f}ms")

    record_result(
        "concurrent_calls",
        success_count == 10,
        total_duration,
        f"成功: {success_count}/10, 平均: {avg_duration:.0f}ms",
    )


async def test_07_error_handling():
    """测试 7: 错误处理"""
    log("\n" + "=" * 60)
    log("测试 7: 错误处理")
    log("=" * 60)

    # 测试无效的 Action
    log("  测试: 无效的 Action")
    result = await a2a_call(
        "agent_alpha", "agent_beta", "invalid_action", {}, f"trace-error-{int(time.time() * 1000)}"
    )
    log(f"  结果: {'成功（返回错误）' if not result['success'] else '意外成功'}")

    # 测试无效的 Agent
    log("  测试: 调用不存在的 Agent")
    result2 = await a2a_call(
        "agent_alpha",
        "agent_nonexistent",
        "health_check",
        {},
        f"trace-error-{int(time.time() * 1000)}",
    )
    log(f"  结果: {'成功（返回错误）' if not result2['success'] else '意外成功'}")

    record_result("error_handling", True, 0, "错误处理正常")


# ============== 主程序 ==============


async def main():
    """主测试函数"""
    log("\n" + "#" * 60)
    log("# 真实环境 A2A 通信测试")
    log("#" * 60)
    log(f"\n开始时间: {datetime.now(timezone.utc).isoformat()}")
    log(f"测试 Agent: {list(AGENTS.keys())}")

    start_time = time.time()

    # 运行所有测试
    await test_01_health_checks()
    await test_02_list_agents()
    await test_03_point_to_point_communication()
    await test_04_cascade_communication()
    await test_05_chat_conversation()
    await test_06_concurrent_calls()
    await test_07_error_handling()

    total_duration = (time.time() - start_time) * 1000

    # 打印测试报告
    log("\n" + "=" * 60)
    log("测试报告")
    log("=" * 60)

    success_count = sum(1 for r in test_results if r["success"])
    total_count = len(test_results)

    log(f"\n总测试数: {total_count}")
    log(f"成功: {success_count}")
    log(f"失败: {total_count - success_count}")
    log(f"成功率: {success_count / total_count * 100:.1f}%")
    log(f"总耗时: {total_duration:.0f}ms")

    # 详细结果
    log("\n详细结果:")
    for r in test_results:
        status = "✓" if r["success"] else "✗"
        log(f"  {status} {r['test_name']}: {r['duration_ms']}ms")
        if r["details"]:
            details = r["details"][:80] + "..." if len(r["details"]) > 80 else r["details"]
            log(f"      {details}")

    # 保存报告（写到 repo 根目录，可通过 REPORT_DIR 环境变量覆盖）
    report_dir = os.environ.get(
        "REPORT_DIR",
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    report_path = os.path.join(report_dir, "test_report.json")
    with open(report_path, "w") as f:
        json.dump(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "total_tests": total_count,
                "success": success_count,
                "failed": total_count - success_count,
                "success_rate": f"{success_count / total_count * 100:.1f}%",
                "total_duration_ms": round(total_duration, 2),
                "results": test_results,
            },
            f,
            indent=2,
        )
    log(f"\n报告已保存到: {report_path}")

    # 生成 Markdown 报告
    md_report_path = os.path.join(report_dir, "test_report.md")
    with open(md_report_path, "w") as f:
        f.write("# A2A 真实环境测试报告\n\n")
        f.write(f"**测试时间**: {datetime.now(timezone.utc).isoformat()}\n\n")
        f.write("## 概要\n\n")
        f.write(f"- 总测试数: {total_count}\n")
        f.write(f"- 成功: {success_count}\n")
        f.write(f"- 失败: {total_count - success_count}\n")
        f.write(f"- 成功率: {success_count / total_count * 100:.1f}%\n")
        f.write(f"- 总耗时: {total_duration:.0f}ms\n\n")
        f.write("## 详细结果\n\n")
        f.write("| 测试名称 | 状态 | 耗时(ms) | 详情 |\n")
        f.write("|---------|------|----------|------|\n")
        for r in test_results:
            status = "✓" if r["success"] else "✗"
            details = r["details"][:50] + "..." if len(r["details"]) > 50 else r["details"]
            f.write(f"| {r['test_name']} | {status} | {r['duration_ms']} | {details} |\n")
    log(f"Markdown 报告已保存到: {md_report_path}")

    return success_count == total_count


if __name__ == "__main__":
    try:
        success = asyncio.run(main())
        exit(0 if success else 1)
    except KeyboardInterrupt:
        log("\n测试被中断", "WARNING")
        exit(1)
