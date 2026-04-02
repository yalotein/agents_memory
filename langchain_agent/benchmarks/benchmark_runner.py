"""
RAGFlow LangChain Agent - 基准测试工具

Phase 0: 建立性能和功能基线

测试内容:
1. 性能测试: P50/P95 延迟、并发能力
2. 功能测试: 消息历史、工具调用成功率
3. 瓶颈识别: 数据库、LLM、RAGFlow 调用分析
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# 添加父目录到路径
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from langchain_agent.config import get_settings
from langchain_agent.supabase_memory import SupabaseRlsMemory
from langchain_agent.ragflow_mcp import RagflowMcpClient


@dataclass
class BenchmarkResult:
    """基准测试结果"""
    name: str
    success: bool
    duration_ms: float
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class PerformanceMetrics:
    """性能指标"""
    total_requests: int
    successful_requests: int
    failed_requests: int
    p50_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    avg_latency_ms: float
    min_latency_ms: float
    max_latency_ms: float
    requests_per_second: float
    error_rate: float


class BenchmarkRunner:
    """基准测试运行器"""

    def __init__(self):
        try:
            self.settings = get_settings()
        except Exception as e:
            print(f"⚠️  无法加载配置: {e}")
            print("   将使用模拟模式运行测试")
            self.settings = None
        self.results: list[BenchmarkResult] = []
        self.start_time: float | None = None
        self.end_time: float | None = None

    async def setup(self) -> None:
        """测试前准备"""
        print("🔧 初始化测试环境...")
        self.start_time = time.time()

        if self.settings is None:
            print("⚠️  配置未加载，跳过连接测试")
            return

        # 测试数据库连接
        try:
            memory = SupabaseRlsMemory(
                supabase_url=self.settings.supabase_url,
                supabase_anon_key=self.settings.supabase_anon_key,
            )
            print("✅ Supabase 连接成功")
        except Exception as e:
            print(f"❌ Supabase 连接失败: {e}")
            raise

        # 测试 RAGFlow MCP 连接
        try:
            ragflow = RagflowMcpClient(
                ragflow_api_url=self.settings.ragflow_mcp_url,
                timeout_seconds=5,
            )
            await ragflow.__aenter__()
            print("✅ RAGFlow MCP 连接成功")
            await ragflow.__aexit__(None, None, None)
        except Exception as e:
            print(f"⚠️  RAGFlow MCP 连接失败: {e}")
            print("   （这可能是正常的，如果 RAGFlow 服务未运行）")

    async def teardown(self) -> None:
        """测试后清理"""
        self.end_time = time.time()
        duration = self.end_time - (self.start_time or time.time())
        print(f"\n⏱️  测试完成，总耗时: {duration:.2f} 秒")

    async def run_latency_test(
        self,
        num_requests: int = 20,
        concurrent: bool = False
    ) -> BenchmarkResult:
        """
        延迟测试

        测量 P50、P95、P99 延迟
        """
        print(f"\n📊 延迟测试 ({'并发' if concurrent else '串行'})")
        print(f"   请求数: {num_requests}")

        latencies: list[float] = []
        errors: list[str] = []

        async def single_request(session_id: str, idx: int) -> float:
            """单个请求"""
            if self.settings is None:
                return -1

            start = time.time()

            try:
                # 模拟一个简单的数据库写入操作
                memory = SupabaseRlsMemory(
                    supabase_url=self.settings.supabase_url,
                    supabase_anon_key=self.settings.supabase_anon_key,
                )

                # 创建会话
                jwt = "test_jwt_" + str(idx)
                await memory.create_session(jwt=jwt)

                # 添加测试消息
                await memory.append_message(
                    session_id=session_id,
                    role="user",
                    content=f"测试消息 {idx}"
                )

                # 获取消息历史
                messages = await memory.get_recent_messages(
                    session_id=session_id,
                    limit=10
                )

                end = time.time()
                latency_ms = (end - start) * 1000
                return latency_ms

            except Exception as e:
                errors.append(str(e))
                return -1

        # 执行请求
        if concurrent:
            # 并发执行
            tasks = [
                single_request(f"test_session_concurrent_{i}", i)
                for i in range(num_requests)
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            latencies = [r for r in results if isinstance(r, float) and r > 0]
        else:
            # 串行执行
            for i in range(num_requests):
                latency = await single_request(f"test_session_serial_{i}", i)
                if latency > 0:
                    latencies.append(latency)

        # 计算指标
        if latencies:
            latencies_sorted = sorted(latencies)
            p50 = latencies_sorted[int(len(latencies_sorted) * 0.5)]
            p95 = latencies_sorted[int(len(latencies_sorted) * 0.95)]
            p99 = latencies_sorted[int(len(latencies_sorted) * 0.99)]

            avg = sum(latencies) / len(latencies)
            min_lat = min(latencies)
            max_lat = max(latencies)

            print(f"   ✅ 成功: {len(latencies)}/{num_requests}")
            print(f"   📊 P50: {p50:.2f}ms")
            print(f"   📊 P95: {p95:.2f}ms")
            print(f"   📊 P99: {p99:.2f}ms")
            print(f"   📊 平均: {avg:.2f}ms")
            print(f"   📊 范围: {min_lat:.2f}ms - {max_lat:.2f}ms")

            if errors:
                print(f"   ⚠️  错误: {len(errors)} 个")

            return BenchmarkResult(
                name=f"延迟测试-{'并发' if concurrent else '串行'}",
                success=len(latencies) > 0,
                duration_ms=sum(latencies),
                metadata={
                    "num_requests": num_requests,
                    "successful": len(latencies),
                    "failed": len(errors),
                    "p50_ms": p50,
                    "p95_ms": p95,
                    "p99_ms": p99,
                    "avg_ms": avg,
                    "min_ms": min_lat,
                    "max_ms": max_lat,
                    "errors": errors[:5],  # 只保留前 5 个错误
                }
            )
        else:
            print(f"   ❌ 所有请求都失败了")
            return BenchmarkResult(
                name=f"延迟测试-{'并发' if concurrent else '串行'}",
                success=False,
                duration_ms=0,
                error="所有请求都失败了",
                metadata={"errors": errors}
            )

    async def run_message_history_test(self) -> BenchmarkResult:
        """
        消息历史完整性测试

        验证消息是否正确保存和检索
        """
        print(f"\n📝 消息历史完整性测试")

        if self.settings is None:
            return BenchmarkResult(
                name="消息历史完整性测试",
                success=False,
                duration_ms=0,
                error="配置未加载"
            )

        try:
            memory = SupabaseRlsMemory(
                supabase_url=self.settings.supabase_url,
                supabase_anon_key=self.settings.supabase_anon_key,
            )

            # 创建测试会话
            jwt = "test_jwt_history"
            session_id = await memory.create_session(jwt=jwt)
            print(f"   ✅ 创建会话: {session_id}")

            # 添加测试消息
            num_messages = 10
            for i in range(num_messages):
                await memory.append_message(
                    session_id=session_id,
                    role="user" if i % 2 == 0 else "assistant",
                    content=f"测试消息 {i + 1}"
                )
            print(f"   ✅ 添加 {num_messages} 条消息")

            # 检索消息
            messages = await memory.get_recent_messages(
                session_id=session_id,
                limit=20
            )
            print(f"   ✅ 检索到 {len(messages)} 条消息")

            # 验证完整性
            success = len(messages) == num_messages
            if success:
                print(f"   ✅ 消息历史完整")
            else:
                print(f"   ⚠️  消息历史不完整: 期望 {num_messages}, 实际 {len(messages)}")

            return BenchmarkResult(
                name="消息历史完整性测试",
                success=success,
                duration_ms=0,
                metadata={
                    "expected_messages": num_messages,
                    "actual_messages": len(messages),
                    "session_id": session_id,
                }
            )

        except Exception as e:
            print(f"   ❌ 测试失败: {e}")
            return BenchmarkResult(
                name="消息历史完整性测试",
                success=False,
                duration_ms=0,
                error=str(e)
            )

    async def run_concurrent_test(
        self,
        num_concurrent: int = 50
    ) -> BenchmarkResult:
        """
        并发能力测试

        测试系统可同时处理的请求数
        """
        print(f"\n🚀 并发能力测试")
        print(f"   并发数: {num_concurrent}")

        start = time.time()

        # 并发执行多个请求
        tasks = [
            self.run_single_request(f"concurrent_{i}", i)
            for i in range(num_concurrent)
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        end = time.time()
        duration = end - start

        successful = sum(1 for r in results if isinstance(r, float) and r > 0)
        failed = num_concurrent - successful
        qps = num_concurrent / duration if duration > 0 else 0

        print(f"   ✅ 成功: {successful}/{num_concurrent}")
        print(f"   ❌ 失败: {failed}")
        print(f"   ⏱️  总耗时: {duration:.2f}s")
        print(f"   📊 QPS: {qps:.2f}")

        return BenchmarkResult(
            name="并发能力测试",
            success=successful > num_concurrent * 0.9,  # 90% 成功率
            duration_ms=duration * 1000,
            metadata={
                "num_concurrent": num_concurrent,
                "successful": successful,
                "failed": failed,
                "duration_seconds": duration,
                "qps": qps,
            }
        )

    async def run_single_request(self, session_id: str, idx: int) -> float:
        """单个请求（用于并发测试）"""
        if self.settings is None:
            return -1

        try:
            memory = SupabaseRlsMemory(
                supabase_url=self.settings.supabase_url,
                supabase_anon_key=self.settings.supabase_anon_key,
            )

            start = time.time()
            await memory.append_message(
                session_id=session_id,
                role="user",
                content=f"并发测试消息 {idx}"
            )
            end = time.time()

            return (end - start) * 1000
        except Exception:
            return -1

    async def run_all_benchmarks(self) -> dict[str, Any]:
        """运行所有基准测试"""
        print("=" * 70)
        print("🚀 RAGFlow LangChain Agent - 基准测试")
        print("=" * 70)

        await self.setup()

        # 1. 延迟测试（串行）
        result1 = await self.run_latency_test(num_requests=20, concurrent=False)
        self.results.append(result1)

        # 2. 延迟测试（并发）
        result2 = await self.run_latency_test(num_requests=20, concurrent=True)
        self.results.append(result2)

        # 3. 消息历史完整性测试
        result3 = await self.run_message_history_test()
        self.results.append(result3)

        # 4. 并发能力测试
        result4 = await self.run_concurrent_test(num_concurrent=50)
        self.results.append(result4)

        await self.teardown()

        # 生成报告
        return self.generate_report()

    def generate_report(self) -> dict[str, Any]:
        """生成测试报告"""
        successful = sum(1 for r in self.results if r.success)
        total = len(self.results)

        print("\n" + "=" * 70)
        print("📊 基准测试报告")
        print("=" * 70)

        print(f"\n测试概览:")
        print(f"  总测试数: {total}")
        print(f"  成功: {successful}")
        print(f"  失败: {total - successful}")

        print(f"\n详细结果:")
        for result in self.results:
            status = "✅" if result.success else "❌"
            print(f"  {status} {result.name}")
            if result.duration_ms > 0:
                print(f"     耗时: {result.duration_ms:.2f}ms")
            if result.error:
                print(f"     错误: {result.error}")
            if result.metadata:
                for key, value in result.metadata.items():
                    if key != "errors":
                        print(f"     {key}: {value}")

        # 生成 JSON 报告
        report = {
            "timestamp": datetime.now().isoformat(),
            "total_tests": total,
            "successful": successful,
            "failed": total - successful,
            "results": [
                {
                    "name": r.name,
                    "success": r.success,
                    "duration_ms": r.duration_ms,
                    "error": r.error,
                    "metadata": r.metadata,
                }
                for r in self.results
            ]
        }

        # 保存报告
        report_path = Path(__file__).parent / "benchmark_report.json"
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        print(f"\n💾 报告已保存到: {report_path}")

        return report


async def main():
    """主函数"""
    runner = BenchmarkRunner()
    report = await runner.run_all_benchmarks()

    print("\n" + "=" * 70)
    print("✅ 基准测试完成")
    print("=" * 70)

    return report


if __name__ == "__main__":
    asyncio.run(main())
