"""
真实环境 A2A 通信测试

这个测试脚本与 deploy/docker-compose.test.yml 配合使用，
测试真实的多智能体环境中的 A2A 通信。

运行前请先启动测试环境:
    docker compose -f deploy/docker-compose.test.yml up -d --build

运行测试:
    python tests/test_real_a2a.py
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

# These tests drive a LIVE multi-agent fleet (deploy/docker-compose.test.yml).
# Mark the whole module e2e so `pytest -m "not e2e"` excludes it from unit runs.
pytestmark = pytest.mark.e2e

# ============== 配置 ==============

# Agent 端点配置
AGENTS = {
    "agent_alpha": "http://localhost:8010",
    "agent_beta": "http://localhost:8011",
    "agent_gamma": "http://localhost:8012",
}

# The suite authenticates against the fleet with the A2A_*_KEY env vars. Running
# it with unset or CHANGEME-placeholder keys fails every authenticated call
# with 401 and no hint why — skip up front instead. Skip ONLY on unset/CHANGEME:
# a future CI job may inject synthetic (non-CHANGEME) keys and must still run.
_A2A_KEY_ENV_VARS = {
    "agent_alpha": "A2A_ALPHA_KEY",
    "agent_beta": "A2A_BETA_KEY",
    "agent_gamma": "A2A_GAMMA_KEY",
}


def _unusable_key_env_vars() -> list[str]:
    return [
        env_var
        for env_var in _A2A_KEY_ENV_VARS.values()
        if not os.environ.get(env_var) or "CHANGEME" in os.environ[env_var]
    ]


_unusable_keys = _unusable_key_env_vars()
if _unusable_keys:
    _skip_reason = (
        "A2A fleet keys unset or still CHANGEME placeholders "
        f"({', '.join(_unusable_keys)}): bootstrap with ./scripts/gen_secrets.sh, "
        "load with `source scripts/secrets.sh` "
        "(compose path: --env-file secrets.env)"
    )
    if sys.argv[0].endswith("test_real_a2a.py"):
        # Direct `python tests/test_real_a2a.py` run: a pytest.skip traceback
        # would bury the hint — print it and exit nonzero instead.
        print(f"SKIP: {_skip_reason}", file=sys.stderr)
        sys.exit(2)
    pytest.skip(_skip_reason, allow_module_level=True)

# API Keys (guaranteed present and non-placeholder after the check above)
API_KEYS = {
    "agent_alpha": os.environ["A2A_ALPHA_KEY"],
    "agent_beta": os.environ["A2A_BETA_KEY"],
    "agent_gamma": os.environ["A2A_GAMMA_KEY"],
}

# 测试结果存储
test_results = []


# ============== 工具函数 ==============


def log(message: str, level: str = "INFO"):
    """打印日志"""
    timestamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] [{level}] {message}")


def record_result(test_name: str, success: bool, duration_ms: float, details: str = ""):
    """记录测试结果"""
    test_results.append(
        {
            "test_name": test_name,
            "success": success,
            "duration_ms": round(duration_ms, 2),
            "details": details,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )


async def health_check(agent_id: str) -> dict[str, Any]:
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
    caller: str, callee: str, action: str, params: dict[str, Any], trace_id: str | None = None
) -> dict[str, Any]:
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

    tasks = [health_check(agent_id) for agent_id in AGENTS]
    results = await asyncio.gather(*tasks)

    all_success = all(r["success"] for r in results)

    for agent_id, result in zip(AGENTS.keys(), results):
        record_result(
            f"health_check_{agent_id}",
            result["success"],
            result.get("duration", 0),
            json.dumps(result.get("data", {}), ensure_ascii=False),
        )

    assert all_success, "部分 Agent 健康检查失败"


async def test_02_list_agents():
    """测试 2: 列出已知 Agent"""
    log("\n" + "=" * 60)
    log("测试 2: 列出已知 Agent")
    log("=" * 60)

    list_ok: list[bool] = []
    for agent_id, base_url in AGENTS.items():
        url = f"{base_url}/a2a/agents"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                if response.status_code == 200:
                    data = response.json()
                    known_agents = list(data.get("agents", {}).keys())
                    log(f"  {agent_id} 已知 Agent: {known_agents}")
                    record_result(f"list_agents_{agent_id}", True, 0, str(known_agents))
                    list_ok.append(True)
                else:
                    log(f"  ✗ {agent_id} 列出失败: {response.status_code}", "ERROR")
                    record_result(
                        f"list_agents_{agent_id}", False, 0, f"HTTP {response.status_code}"
                    )
                    list_ok.append(False)
        except Exception as e:
            log(f"  ✗ {agent_id} 异常: {e}", "ERROR")
            record_result(f"list_agents_{agent_id}", False, 0, str(e))
            list_ok.append(False)

    assert all(list_ok), "部分 Agent 列出失败"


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
    result2 = await a2a_call(
        "agent_beta", "agent_gamma", "ask_opinion", {"question": "如何设计多智能体系统？"}, trace_id
    )
    record_result(
        "a2a_beta_gamma",
        result2["success"],
        result2.get("duration", 0),
        result2.get("data", {}).get("data", {}).get("opinion", "")
        if result2["success"]
        else result2.get("error", ""),
    )

    assert result["success"] and result2["success"], "点对点 A2A 通信失败"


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

    assert cascade_success, "级联调用失败"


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

    chat_ok: list[bool] = []
    for agent_id, message in conversations:
        url = f"{AGENTS[agent_id]}/chat"
        body = {"message": message, "session_id": session_id}

        log(f"  用户 -> {agent_id}: {message}")

        try:
            start = time.time()
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    url,
                    json=body,
                    headers={"X-Agent-API-Key": API_KEYS[agent_id]},
                )
                duration = (time.time() - start) * 1000

                if response.status_code == 200:
                    data = response.json()
                    reply = data.get("reply", "")
                    log(f"  {agent_id} -> 用户: {reply[:80]}...")
                    record_result(f"chat_{agent_id}", True, duration, reply[:100])
                    chat_ok.append(True)
                else:
                    log(f"  ✗ 失败: {response.status_code}", "ERROR")
                    record_result(f"chat_{agent_id}", False, duration, response.text)
                    chat_ok.append(False)
        except Exception as e:
            log(f"  ✗ 异常: {e}", "ERROR")
            record_result(f"chat_{agent_id}", False, 0, str(e))
            chat_ok.append(False)

    assert all(chat_ok), "部分对话场景失败"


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

    assert success_count == 10, f"并发调用成功 {success_count}/10"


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

    # 两种错误都必须被正确拒绝（返回 success == False），场景才算通过
    error_handling_ok = not result["success"] and not result2["success"]
    record_result(
        "error_handling",
        error_handling_ok,
        result.get("duration", 0) + result2.get("duration", 0),
        f"无效 Action: {'已拒绝' if not result['success'] else '意外成功'}; "
        f"不存在 Agent: {'已拒绝' if not result2['success'] else '意外成功'}",
    )

    assert error_handling_ok, "错误处理未正确拒绝无效请求"


# ============== 主程序 ==============


def _write_json_report(
    report_path: str, total_count: int, success_count: int, total_duration: float
) -> None:
    """Sync JSON report writer — runs in a worker thread off the async loop."""
    with open(report_path, "w") as f:
        json.dump(
            {
                "timestamp": datetime.now(UTC).isoformat(),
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


def _write_md_report(
    md_report_path: str, total_count: int, success_count: int, total_duration: float
) -> None:
    """Sync Markdown report writer — runs in a worker thread off the async loop."""
    with open(md_report_path, "w") as f:
        f.write("# A2A 真实环境测试报告\n\n")
        f.write(f"**测试时间**: {datetime.now(UTC).isoformat()}\n\n")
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


async def main():
    """主测试函数"""
    log("\n" + "#" * 60)
    log("# 真实环境 A2A 通信测试")
    log("#" * 60)
    log(f"\n开始时间: {datetime.now(UTC).isoformat()}")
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

    # 保存报告（默认写到系统临时目录，不落在 repo 根目录；可通过 REPORT_DIR 环境变量覆盖）
    report_dir = os.environ.get("REPORT_DIR", tempfile.gettempdir())
    report_path = os.path.join(report_dir, "test_report.json")
    await asyncio.to_thread(
        _write_json_report, report_path, total_count, success_count, total_duration
    )
    log(f"\n报告已保存到: {report_path}")

    # 生成 Markdown 报告
    md_report_path = os.path.join(report_dir, "test_report.md")
    await asyncio.to_thread(
        _write_md_report, md_report_path, total_count, success_count, total_duration
    )
    log(f"Markdown 报告已保存到: {md_report_path}")

    return success_count == total_count


if __name__ == "__main__":
    try:
        success = asyncio.run(main())
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        log("\n测试被中断", "WARNING")
        sys.exit(1)
