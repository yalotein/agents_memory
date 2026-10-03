"""
统一缓存性能基准测试

用于测量和监控本 checkout 中真实存在的缓存组件的性能。

测试范围:
- 统一缓存（UnifiedCache L1）读写性能
- @cached 装饰器缓存命中加速比
- 并发缓存操作吞吐量与命中率

历史范围说明：Embedding / VectorCache / Qdrant 基准此前依赖
`langchain_agent.vector_cache_v2`（编排核心，未 vendored 到本仓库，见根
AGENTS.md "Repository reality"），对应的 9 个永久跳过的死测试已于
2026-10-03 删除（TESTING-03）。设计记录以
docs/architecture/component-status.md 与
docs/issues/2026-10-03-multirole-review-followups.md 为准，不以死测试形式留存。
"""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest

# ========== 基准测试结果 ==========


@dataclass
class BenchmarkResult:
    """基准测试结果"""

    name: str
    operation_count: int
    total_time: float
    avg_time: float
    min_time: float
    max_time: float
    throughput: float  # ops/second
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "operation_count": self.operation_count,
            "total_time": round(self.total_time, 4),
            "avg_time": round(self.avg_time * 1000, 2),  # ms
            "min_time": round(self.min_time * 1000, 2),  # ms
            "max_time": round(self.max_time * 1000, 2),  # ms
            "throughput": round(self.throughput, 2),
            "metadata": self.metadata,
        }


# ========== 基准测试工具 ==========


class BenchmarkRunner:
    """基准测试运行器"""

    def __init__(self):
        self.results: list[BenchmarkResult] = []

    def run_benchmark(
        self, name: str, func, iterations: int = 100, warmup: int = 10, **kwargs
    ) -> BenchmarkResult:
        """
        运行基准测试

        Args:
            name: 测试名称
            func: 要测试的函数
            iterations: 迭代次数
            warmup: 预热次数
            **kwargs: 传递给函数的参数

        Returns:
            BenchmarkResult
        """
        # 预热
        for _ in range(warmup):
            if asyncio.iscoroutinefunction(func):
                asyncio.run(func(**kwargs))
            else:
                func(**kwargs)

        # 正式测试
        times = []

        if asyncio.iscoroutinefunction(func):

            async def _run():
                for _ in range(iterations):
                    start = time.perf_counter()
                    await func(**kwargs)
                    end = time.perf_counter()
                    times.append(end - start)

            asyncio.run(_run())
        else:
            for _ in range(iterations):
                start = time.perf_counter()
                func(**kwargs)
                end = time.perf_counter()
                times.append(end - start)

        # 计算统计
        total_time = sum(times)
        avg_time = total_time / iterations
        min_time = min(times)
        max_time = max(times)
        throughput = iterations / total_time if total_time > 0 else 0

        result = BenchmarkResult(
            name=name,
            operation_count=iterations,
            total_time=total_time,
            avg_time=avg_time,
            min_time=min_time,
            max_time=max_time,
            throughput=throughput,
            metadata={"iterations": iterations, "warmup": warmup},
        )

        self.results.append(result)
        return result

    def print_results(self):
        """打印结果"""
        print("\n" + "=" * 70)
        print("📊 基准测试结果")
        print("=" * 70)

        for result in self.results:
            print(f"\n{result.name}:")
            print(f"  操作数: {result.operation_count}")
            print(f"  总时间: {result.total_time:.4f}s")
            print(f"  平均: {result.avg_time * 1000:.2f}ms")
            print(f"  最小: {result.min_time * 1000:.2f}ms")
            print(f"  最大: {result.max_time * 1000:.2f}ms")
            print(f"  吞吐量: {result.throughput:.2f} ops/s")

        print("\n" + "=" * 70)

    def save_results(self, output_path: str):
        """保存结果到文件"""
        import json

        data = {
            "timestamp": datetime.now(UTC).isoformat(),
            "results": [r.to_dict() for r in self.results],
        }

        with open(output_path, "w") as f:
            json.dump(data, f, indent=2)

        print(f"结果已保存到: {output_path}")


# ========== Pytest Fixtures ==========


@pytest.fixture
def benchmark_runner():
    """提供一个全新的基准测试运行器。

    测试通过 ``benchmark_runner.run_benchmark(name=..., func=..., iterations=...,
    warmup=...)`` 调用，返回的 ``BenchmarkResult`` 暴露
    ``avg_time`` / ``min_time`` / ``max_time`` / ``total_time`` /
    ``throughput`` / ``operation_count`` 等计时字段。
    """
    return BenchmarkRunner()


# ========== 统一缓存性能测试 ==========


class TestUnifiedCachePerformance:
    """统一缓存性能测试"""

    @pytest.fixture
    def unified_cache(self):
        """创建统一缓存"""
        from extensions.custom_services.langchain_agent.unified_cache import (
            UnifiedCache,
            UnifiedCacheConfig,
        )

        config = UnifiedCacheConfig(
            l1_enabled=True,
            l2_enabled=False,  # 跳过 Redis 测试
            l3_enabled=False,
        )

        return UnifiedCache(config)

    def test_unified_cache_get_set(self, unified_cache, benchmark_runner):
        """测试统一缓存读写"""

        # 写入测试
        async def cache_set():
            await unified_cache.set(
                key="test_key", value={"data": "test value"}, ttl=3600, namespace="benchmark"
            )

        write_result = benchmark_runner.run_benchmark(
            name="Unified Cache Set", func=cache_set, iterations=100, warmup=10
        )

        # 读取测试
        async def cache_get():
            return await unified_cache.get(
                key="test_key", fetch_func=lambda: {"data": "fallback"}, namespace="benchmark"
            )

        read_result = benchmark_runner.run_benchmark(
            name="Unified Cache Get", func=cache_get, iterations=100, warmup=10
        )

        print(f"\n写入性能: {write_result.throughput:.2f} ops/s")
        print(f"读取性能: {read_result.throughput:.2f} ops/s")

    def test_cached_decorator_performance(self, unified_cache, benchmark_runner):
        """测试 @cached 装饰器性能"""
        from extensions.custom_services.langchain_agent.unified_cache import cached

        call_count = {"count": 0}

        @cached(ttl=60, namespace="decorator_test")
        async def expensive_function(x: int) -> int:
            call_count["count"] += 1
            return x * 2

        # 第一次调用（未缓存）
        async def first_call():
            return await expensive_function(42)

        result1 = benchmark_runner.run_benchmark(
            name="Cached Function (first call)", func=first_call, iterations=10, warmup=0
        )

        # 第二次调用（缓存命中）
        async def cached_call():
            return await expensive_function(42)

        result2 = benchmark_runner.run_benchmark(
            name="Cached Function (cached)", func=cached_call, iterations=100, warmup=5
        )

        # 缓存命中应该快得多
        print(f"\n首次调用: {result1.avg_time * 1000:.2f}ms")
        print(f"缓存命中: {result2.avg_time * 1000:.2f}ms")
        print(f"加速比: {result1.avg_time / result2.avg_time:.2f}x")

        # 验证缓存生效
        assert call_count["count"] <= 10  # 只有首次调用会执行


# ========== 综合性能测试 ==========


class TestComprehensivePerformance:
    """综合性能测试"""

    @pytest.mark.asyncio
    async def test_concurrent_cache_operations(self):
        """并发缓存操作测试"""
        from extensions.custom_services.langchain_agent.unified_cache import (
            UnifiedCache,
            UnifiedCacheConfig,
        )

        config = UnifiedCacheConfig(l1_enabled=True)
        cache = UnifiedCache(config)

        # 并发写入
        async def concurrent_writes():
            tasks = []
            for i in range(100):
                task = cache.set(key=f"key_{i}", value={"id": i}, namespace="concurrent_test")
                tasks.append(task)

            start = time.perf_counter()
            await asyncio.gather(*tasks)
            return time.perf_counter() - start

        write_time = await concurrent_writes()
        print(f"\n并发写入 100 个条目: {write_time * 1000:.2f}ms")

        # 并发读取
        async def concurrent_reads():
            tasks = []
            for i in range(100):
                task = cache.get(key=f"key_{i}", namespace="concurrent_test")
                tasks.append(task)

            start = time.perf_counter()
            results = await asyncio.gather(*tasks)
            return time.perf_counter() - start, results

        read_time, results = await concurrent_reads()
        hit_count = sum(1 for r in results if r.hit)
        print(f"并发读取 100 个条目: {read_time * 1000:.2f}ms")
        print(f"命中数: {hit_count}/100")

        # 命中率应该很高
        assert hit_count >= 95
