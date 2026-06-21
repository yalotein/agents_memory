"""
向量操作性能基准测试

用于测量和监控向量缓存、embedding 等操作的性能。

测试范围:
- Embedding 生成性能
- 向量缓存读写性能
- Qdrant 向量搜索性能
- 缓存命中率统计
"""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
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
            "metadata": self.metadata
        }


# ========== 基准测试工具 ==========

class BenchmarkRunner:
    """基准测试运行器"""

    def __init__(self):
        self.results: list[BenchmarkResult] = []

    def run_benchmark(
        self,
        name: str,
        func,
        iterations: int = 100,
        warmup: int = 10,
        **kwargs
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
            metadata={"iterations": iterations, "warmup": warmup}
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
            "timestamp": datetime.now().isoformat(),
            "results": [r.to_dict() for r in self.results]
        }

        with open(output_path, 'w') as f:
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


# ========== Embedding 性能测试 ==========

class TestEmbeddingPerformance:
    """Embedding 性能测试"""

    @pytest.fixture
    def embedding_provider(self):
        """创建 Embedding Provider"""
        # 编排核心尚未 vendored 到本仓库（absent orchestrator core）：跳过依赖它的测试
        vc2 = pytest.importorskip(
            "langchain_agent.vector_cache_v2",
            reason="absent orchestrator core: langchain_agent.vector_cache_v2 not vendored",
        )

        return vc2.EmbeddingProvider(
            vector_size=1024
        )

    def test_embedding_generation_performance(self, embedding_provider, benchmark_runner):
        """测试 Embedding 生成性能"""
        async def generate_embedding():
            return await embedding_provider.get_embedding("测试查询文本")

        result = benchmark_runner.run_benchmark(
            name="Embedding Generation (hash-based)",
            func=generate_embedding,
            iterations=50,
            warmup=5
        )

        # hash-based embedding 应该非常快
        assert result.avg_time < 0.001  # < 1ms

    @pytest.mark.skipif(True, reason="需要真实的 embedding API")
    def test_real_embedding_performance(self):
        """测试真实 Embedding 性能（需要 API key）"""
        import os

        if not os.environ.get("OPENAI_API_KEY"):
            pytest.skip("需要 OPENAI_API_KEY")

        from langchain_agent.vector_cache_v2 import EmbeddingProvider

        provider = EmbeddingProvider(
            openai_api_key=os.environ["OPENAI_API_KEY"],
            vector_size=1536  # OpenAI embedding dimension
        )

        runner = BenchmarkRunner()

        async def generate_embedding():
            return await provider.get_embedding("测试查询文本")

        result = runner.run_benchmark(
            name="Real Embedding Generation (OpenAI)",
            func=generate_embedding,
            iterations=10,
            warmup=2
        )

        # 真实 API 调用应该 < 500ms
        assert result.avg_time < 0.5

    def test_batch_embedding_performance(self, embedding_provider, benchmark_runner):
        """测试批量 Embedding 性能"""
        texts = ["查询文本 " + str(i) for i in range(10)]

        async def generate_batch():
            tasks = [embedding_provider.get_embedding(text) for text in texts]
            return await asyncio.gather(*tasks)

        result = benchmark_runner.run_benchmark(
            name="Batch Embedding (10 texts)",
            func=generate_batch,
            iterations=20,
            warmup=3
        )

        # 批量应该更快
        assert result.avg_time < 0.01  # < 10ms for 10 texts


# ========== 向量缓存性能测试 ==========

class TestVectorCachePerformance:
    """向量缓存性能测试"""

    @pytest.fixture
    def vector_cache(self):
        """创建向量缓存"""
        # 编排核心尚未 vendored 到本仓库（absent orchestrator core）：跳过依赖它的测试
        vc2 = pytest.importorskip(
            "langchain_agent.vector_cache_v2",
            reason="absent orchestrator core: langchain_agent.vector_cache_v2 not vendored",
        )

        return vc2.VectorCache(force_memory_mode=True)

    def test_cache_write_performance(self, vector_cache, benchmark_runner):
        """测试缓存写入性能"""
        async def cache_write():
            await vector_cache.update(
                query="测试查询",
                result={"data": "test result"},
                dataset_ids=["dataset-1"],
                version=1
            )

        result = benchmark_runner.run_benchmark(
            name="Cache Write",
            func=cache_write,
            iterations=100,
            warmup=10
        )

        # 缓存写入应该 < 1ms
        assert result.avg_time < 0.001

    def test_cache_read_performance(self, vector_cache, benchmark_runner):
        """测试缓存读取性能"""
        # 先写入一些数据
        async def setup():
            for i in range(10):
                await vector_cache.update(
                    query=f"查询 {i}",
                    result={"data": f"result {i}"},
                    dataset_ids=["dataset-1"],
                    version=1
                )

        asyncio.run(setup())

        async def cache_read():
            return await vector_cache.query(
                query="查询 5",
                dataset_ids=["dataset-1"],
                top_k=5
            )

        result = benchmark_runner.run_benchmark(
            name="Cache Read",
            func=cache_read,
            iterations=100,
            warmup=10
        )

        # 缓存读取应该 < 1ms
        assert result.avg_time < 0.001

    def test_cache_hit_rate(self, vector_cache):
        """测试缓存命中率"""
        # 写入 100 个查询
        async def setup():
            for i in range(100):
                await vector_cache.update(
                    query=f"查询 {i}",
                    result={"data": f"result {i}"},
                    dataset_ids=["dataset-1"],
                    version=1
                )

        asyncio.run(setup())

        # 测试命中
        hits = 0
        misses = 0

        for i in range(100):
            result = asyncio.run(vector_cache.query(
                query=f"查询 {i}",
                dataset_ids=["dataset-1"],
                top_k=5
            ))

            if result:
                hits += 1
            else:
                misses += 1

        hit_rate = hits / (hits + misses)
        print(f"\n缓存命中率: {hit_rate * 100:.1f}%")

        # 命中率应该 > 95%
        assert hit_rate > 0.95


# ========== Qdrant 性能测试 ==========

class TestQdrantPerformance:
    """Qdrant 向量搜索性能测试"""

    @pytest.fixture
    def qdrant_cache(self):
        """创建 Qdrant 缓存"""
        # 编排核心尚未 vendored 到本仓库（absent orchestrator core）：跳过依赖它的测试
        vc2 = pytest.importorskip(
            "langchain_agent.vector_cache_v2",
            reason="absent orchestrator core: langchain_agent.vector_cache_v2 not vendored",
        )

        # 尝试连接 Qdrant
        try:
            cache = vc2.VectorCache(
                qdrant_url="http://localhost:6333",
                force_memory_mode=False
            )
            return cache
        except Exception:
            pytest.skip("Qdrart 不可用")

    def test_qdrant_write_performance(self, qdrant_cache, benchmark_runner):
        """测试 Qdrant 写入性能"""
        async def qdrant_write():
            await qdrant_cache.update(
                query=f"测试查询 {time.time()}",
                result={"data": "test"},
                dataset_ids=["dataset-1"],
                version=1
            )

        result = benchmark_runner.run_benchmark(
            name="Qdrant Write",
            func=qdrant_write,
            iterations=20,
            warmup=3
        )

        print(f"Qdrant 写入平均时间: {result.avg_time * 1000:.2f}ms")

    def test_qdrant_search_performance(self, qdrant_cache, benchmark_runner):
        """测试 Qdrant 搜索性能"""
        # 先写入一些数据
        async def setup():
            for i in range(50):
                await qdrant_cache.update(
                    query=f"查询文本 {i} 这是测试内容",
                    result={"id": i, "text": f"result {i}"},
                    dataset_ids=["dataset-1"],
                    version=1
                )

        asyncio.run(setup())

        async def qdrant_search():
            return await qdrant_cache.query(
                query="查询文本 25",
                dataset_ids=["dataset-1"],
                top_k=5
            )

        result = benchmark_runner.run_benchmark(
            name="Qdrant Search",
            func=qdrant_search,
            iterations=50,
            warmup=5
        )

        print(f"Qdrant 搜索平均时间: {result.avg_time * 1000:.2f}ms")


# ========== 统一缓存性能测试 ==========

class TestUnifiedCachePerformance:
    """统一缓存性能测试"""

    @pytest.fixture
    def unified_cache(self):
        """创建统一缓存"""
        from extensions.custom_services.langchain_agent.unified_cache import UnifiedCache, UnifiedCacheConfig

        config = UnifiedCacheConfig(
            l1_enabled=True,
            l2_enabled=False,  # 跳过 Redis 测试
            l3_enabled=False
        )

        return UnifiedCache(config)

    def test_unified_cache_get_set(self, unified_cache, benchmark_runner):
        """测试统一缓存读写"""
        # 写入测试
        async def cache_set():
            await unified_cache.set(
                key="test_key",
                value={"data": "test value"},
                ttl=3600,
                namespace="benchmark"
            )

        write_result = benchmark_runner.run_benchmark(
            name="Unified Cache Set",
            func=cache_set,
            iterations=100,
            warmup=10
        )

        # 读取测试
        async def cache_get():
            return await unified_cache.get(
                key="test_key",
                fetch_func=lambda: {"data": "fallback"},
                namespace="benchmark"
            )

        read_result = benchmark_runner.run_benchmark(
            name="Unified Cache Get",
            func=cache_get,
            iterations=100,
            warmup=10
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
            name="Cached Function (first call)",
            func=first_call,
            iterations=10,
            warmup=0
        )

        # 第二次调用（缓存命中）
        async def cached_call():
            return await expensive_function(42)

        result2 = benchmark_runner.run_benchmark(
            name="Cached Function (cached)",
            func=cached_call,
            iterations=100,
            warmup=5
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

    def test_end_to_end_rag_pipeline(self):
        """端到端 RAG 流程性能测试"""
        # 编排核心尚未 vendored 到本仓库（absent orchestrator core）：跳过依赖它的测试
        vc2 = pytest.importorskip(
            "langchain_agent.vector_cache_v2",
            reason="absent orchestrator core: langchain_agent.vector_cache_v2 not vendored",
        )

        cache = vc2.VectorCache(force_memory_mode=True)
        runner = BenchmarkRunner()

        # 模拟 RAG 流程
        async def rag_pipeline():
            # 1. 生成 embedding
            embedding_provider = cache.embedding_provider
            await embedding_provider.get_embedding("用户查询")

            # 2. 缓存查询
            await cache.query(
                query="用户查询",
                dataset_ids=["dataset-1"],
                top_k=5
            )

            # 3. 缓存更新
            await cache.update(
                query="用户查询",
                result={"documents": ["doc1", "doc2"]},
                dataset_ids=["dataset-1"],
                version=1
            )

            return True

        result = runner.run_benchmark(
            name="RAG Pipeline (hash-based)",
            func=rag_pipeline,
            iterations=20,
            warmup=3
        )

        print(f"\nRAG 流程平均时间: {result.avg_time * 1000:.2f}ms")
        print(f"RAG 流程吞吐量: {result.throughput:.2f} ops/s")

    @pytest.mark.asyncio
    async def test_concurrent_cache_operations(self):
        """并发缓存操作测试"""
        from extensions.custom_services.langchain_agent.unified_cache import UnifiedCache, UnifiedCacheConfig

        config = UnifiedCacheConfig(l1_enabled=True)
        cache = UnifiedCache(config)

        # 并发写入
        async def concurrent_writes():
            tasks = []
            for i in range(100):
                task = cache.set(
                    key=f"key_{i}",
                    value={"id": i},
                    namespace="concurrent_test"
                )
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
                task = cache.get(
                    key=f"key_{i}",
                    namespace="concurrent_test"
                )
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


# ========== 运行所有基准测试 ==========

def run_all_benchmarks():
    """运行所有基准测试"""
    print("\n" + "=" * 70)
    print("🚀 开始向量操作性能基准测试")
    print("=" * 70)

    runner = BenchmarkRunner()

    # 1. Embedding 生成
    print("\n1️⃣ Embedding 生成性能")
    from langchain_agent.vector_cache_v2 import EmbeddingProvider

    provider = EmbeddingProvider()

    async def embedding_test():
        return await provider.get_embedding("测试查询")

    runner.run_benchmark(
        "Hash-based Embedding",
        embedding_test,
        iterations=100
    )

    # 2. 缓存操作
    print("\n2️⃣ 缓存操作性能")
    from langchain_agent.vector_cache_v2 import VectorCache

    cache = VectorCache(force_memory_mode=True)

    async def cache_write_test():
        await cache.update(
            query="测试查询",
            result={"data": "test"},
            dataset_ids=["dataset-1"],
            version=1
        )

    runner.run_benchmark(
        "Cache Write",
        cache_write_test,
        iterations=100
    )

    async def cache_read_test():
        await cache.update(
            query="test",
            result={"data": "value"},
            dataset_ids=["dataset-1"],
            version=1
        )
        return await cache.query("test", ["dataset-1"])

    runner.run_benchmark(
        "Cache Read",
        cache_read_test,
        iterations=100
    )

    # 3. 统一缓存
    print("\n3️⃣ 统一缓存性能")
    from extensions.custom_services.langchain_agent.unified_cache import UnifiedCache, UnifiedCacheConfig

    unified = UnifiedCache(UnifiedCacheConfig(l1_enabled=True))

    async def unified_get_set():
        await unified.set("key", {"value": "data"}, namespace="bench")
        return await unified.get("key", namespace="bench")

    runner.run_benchmark(
        "Unified Cache Get/Set",
        unified_get_set,
        iterations=100
    )

    # 打印结果
    runner.print_results()

    # 保存结果
    output_path = Path(__file__).parent / "benchmark_results.json"
    runner.save_results(str(output_path))

    return runner.results


if __name__ == "__main__":
    run_all_benchmarks()
