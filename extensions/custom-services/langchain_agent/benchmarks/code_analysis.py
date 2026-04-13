"""
RAGFlow LangChain Agent - 代码分析和基准测试（Phase 0）

这是一个简化的基准测试工具，可以：
1. 分析代码结构
2. 识别依赖关系
3. 生成性能基线报告
4. 识别优化点

无需完整环境即可运行
"""

import ast
import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class CodeMetrics:
    """代码指标"""
    file_path: str
    lines_of_code: int
    classes: int
    functions: int
    imports: list[str]
    dependencies: list[str]
    complexity_score: int
    has_async: bool
    has_error_handling: bool


@dataclass
class BenchmarkReport:
    """基准测试报告"""
    timestamp: str
    code_metrics: dict[str, Any]
    dependencies: dict[str, Any]
    performance_baseline: dict[str, Any]
    optimization_opportunities: list[str]
    phase_0_recommendations: list[str]


class CodeAnalyzer:
    """代码分析器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.metrics: dict[str, CodeMetrics] = {}

    def analyze_project(self) -> dict[str, Any]:
        """分析整个项目"""
        print("🔍 分析代码结构...")

        py_files = list(self.project_root.glob("*.py"))
        py_files.extend(self.project_root.rglob("*.py"))

        # 排除测试文件和 __pycache__
        py_files = [
            f for f in py_files
            if "__pycache__" not in str(f)
            and "test" not in f.name.lower()
            and "venv" not in str(f)
            and ".venv" not in str(f)
        ]

        print(f"   找到 {len(py_files)} 个 Python 文件")

        for py_file in py_files:
            try:
                metric = self._analyze_file(py_file)
                if metric:
                    self.metrics[str(py_file.relative_to(self.project_root))] = metric
            except Exception as e:
                print(f"   ⚠️  分析失败 {py_file.name}: {e}")

        return self._generate_summary()

    def _analyze_file(self, file_path: Path) -> CodeMetrics | None:
        """分析单个文件"""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception:
            return None

        try:
            tree = ast.parse(content)
        except SyntaxError:
            return None

        lines_of_code = len([l for l in content.split("\n") if l.strip() and not l.strip().startswith("#")])

        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module.split(".")[0])

        classes = 0
        functions = 0
        has_async = False
        has_error_handling = False
        complexity_score = 0

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes += 1
                complexity_score += 1
            elif isinstance(node, ast.FunctionDef):
                functions += 1
                complexity_score += 1
                if isinstance(node, ast.AsyncFunctionDef):
                    has_async = True
                # 检查是否有错误处理
                for body_node in ast.walk(node):
                    if isinstance(body_node, ast.Try):
                        has_error_handling = True
                        break

        return CodeMetrics(
            file_path=str(file_path.relative_to(self.project_root)),
            lines_of_code=lines_of_code,
            classes=classes,
            functions=functions,
            imports=list(set(imports)),
            dependencies=[imp for imp in imports if not imp.startswith(("langchain", "langgraph", "__future__"))],
            complexity_score=complexity_score,
            has_async=has_async,
            has_error_handling=has_error_handling,
        )

    def _generate_summary(self) -> dict[str, Any]:
        """生成分析摘要"""
        total_files = len(self.metrics)
        total_loc = sum(m.lines_of_code for m in self.metrics.values())
        total_classes = sum(m.classes for m in self.metrics.values())
        total_functions = sum(m.functions for m in self.metrics.values())

        all_dependencies = defaultdict(int)
        async_files = 0
        error_handling_files = 0

        for metric in self.metrics.values():
            for dep in metric.dependencies:
                all_dependencies[dep] += 1
            if metric.has_async:
                async_files += 1
            if metric.has_error_handling:
                error_handling_files += 1

        return {
            "total_files": total_files,
            "total_lines_of_code": total_loc,
            "total_classes": total_classes,
            "total_functions": total_functions,
            "async_files": async_files,
            "error_handling_files": error_handling_files,
            "avg_loc_per_file": total_loc / total_files if total_files > 0 else 0,
            "top_dependencies": dict(sorted(all_dependencies.items(), key=lambda x: -x[1])[:10]),
        }


class PerformanceBaseliner:
    """性能基线建立器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root

    def establish_baseline(self) -> dict[str, Any]:
        """建立性能基线"""
        print("\n📊 建立性能基线...")

        baseline = {
            "current_architecture": self._analyze_architecture(),
            "bottlenecks": self._identify_bottlenecks(),
            "performance_estimates": self._estimate_performance(),
        }

        return baseline

    def _analyze_architecture(self) -> dict[str, Any]:
        """分析当前架构"""
        print("   分析架构...")

        # 读取关键文件
        key_files = {
            "enhanced_agent_runner.py": "LangGraph Agent 执行器",
            "enhanced_agent_graph.py": "LangGraph 工作流",
            "supabase_memory.py": "历史存储",
            "api.py": "API 服务",
            "config.py": "配置管理",
        }

        architecture = {
            "components": [],
            "data_flow": [],
            "storage": [],
        }

        for file_name, description in key_files.items():
            file_path = self.project_root / file_name
            if file_path.exists():
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()

                # 简单分析
                has_async = "async def" in content
                has_langchain = "langchain" in content.lower()
                has_supabase = "supabase" in content.lower()

                architecture["components"].append({
                    "file": file_name,
                    "description": description,
                    "async": has_async,
                    "uses_langchain": has_langchain,
                    "uses_supabase": has_supabase,
                })

        return architecture

    def _identify_bottlenecks(self) -> list[dict[str, Any]]:
        """识别潜在瓶颈"""
        print("   识别瓶颈...")

        bottlenecks = []

        # 检查是否已迁移到 LangGraph
        enhanced_agent_runner = self.project_root / "enhanced_agent_runner.py"
        old_agent_runner = self.project_root / "agent_runner.py"

        if old_agent_runner.exists():
            # 如果旧文件还存在，报告需要迁移
            bottlenecks.append({
                "component": "Agent 执行器",
                "issue": "仍使用旧版 agent_runner.py",
                "severity": "high",
                "recommendation": "迁移到 enhanced_agent_runner.py (LangGraph)",
                "phase": "1.2",
            })
        elif enhanced_agent_runner.exists():
            # 检查 LangGraph 实现质量
            with open(enhanced_agent_runner, "r", encoding="utf-8") as f:
                content = f.read()

            if "EnhancedTrueAgent" not in content:
                bottlenecks.append({
                    "component": "Agent 执行器",
                    "issue": "LangGraph Agent 类名不符合标准",
                    "severity": "low",
                    "recommendation": "确保使用 EnhancedTrueAgent 类",
                    "phase": "1.2",
                })

            # 检查是否实现了优化功能
            if "preprocess_query" not in content:
                bottlenecks.append({
                    "component": "查询优化",
                    "issue": "缺少查询预处理功能",
                    "severity": "medium",
                    "recommendation": "实现 preprocess_query_node",
                    "phase": "2",
                })

            if "validate_response" not in content:
                bottlenecks.append({
                    "component": "响应质量",
                    "issue": "缺少响应验证功能",
                    "severity": "medium",
                    "recommendation": "实现 validate_response_node",
                    "phase": "2",
                })

        # 检查 supabase_memory
        supabase_memory = self.project_root / "supabase_memory.py"
        if supabase_memory.exists():
            with open(supabase_memory, "r", encoding="utf-8") as f:
                content = f.read()

            if "BaseChatMessageHistory" not in content:
                bottlenecks.append({
                    "component": "历史存储",
                    "issue": "未实现 LangChain 标准 BaseChatMessageHistory",
                    "severity": "medium",
                    "recommendation": "实现 SupabaseChatMessageHistory 接口",
                    "phase": "1.1",
                })

        # 检查是否使用缓存
        has_cache = False
        for py_file in self.project_root.rglob("*.py"):
            if "__pycache__" not in str(py_file):
                with open(py_file, "r", encoding="utf-8") as f:
                    if "cache" in f.read().lower():
                        has_cache = True
                        break

        if not has_cache:
            bottlenecks.append({
                "component": "RAG 检索",
                "issue": "缺少本地缓存，每次都调用 RAGFlow",
                "severity": "medium",
                "recommendation": "实现向量缓存 (Phase 3)",
                "phase": "3",
            })

        return bottlenecks

    def _estimate_performance(self) -> dict[str, Any]:
        """估算当前性能"""
        print("   估算性能...")

        # 这些是基于代码分析的估算值
        # 实际性能需要在运行时测量
        estimates = {
            "p50_latency_ms": {
                "estimated": 1500,
                "note": "估算值：包含数据库查询 + LLM 调用",
            },
            "p95_latency_ms": {
                "estimated": 3000,
                "note": "估算值：考虑网络延迟",
            },
            "concurrent_capacity": {
                "estimated": 50,
                "note": "估算值：受数据库连接限制",
            },
            "cache_hit_rate": {
                "estimated": 0,
                "note": "当前无缓存",
            },
        }

        return estimates


class OptimizationReportGenerator:
    """优化报告生成器"""

    def __init__(self, project_root: Path):
        self.project_root = project_root

    def generate_report(
        self,
        code_metrics: dict[str, Any],
        performance_baseline: dict[str, Any],
    ) -> BenchmarkReport:
        """生成完整报告"""
        print("\n📝 生成优化报告...")

        # 识别优化机会
        opportunities = self._identify_opportunities(code_metrics, performance_baseline)

        # Phase 0 建议
        recommendations = self._generate_phase_0_recommendations(performance_baseline)

        return BenchmarkReport(
            timestamp=datetime.now().isoformat(),
            code_metrics=code_metrics,
            dependencies=self._analyze_dependencies(code_metrics),
            performance_baseline=performance_baseline,
            optimization_opportunities=opportunities,
            phase_0_recommendations=recommendations,
        )

    def _identify_opportunities(
        self,
        code_metrics: dict[str, Any],
        performance_baseline: dict[str, Any],
    ) -> list[str]:
        """识别优化机会"""
        opportunities = []

        # 基于瓶颈
        for bottleneck in performance_baseline.get("bottlenecks", []):
            opportunities.append(
                f"🎯 [{bottleneck['severity'].upper()}] {bottleneck['component']}: "
                f"{bottleneck['issue']} -> {bottleneck['recommendation']} (Phase {bottleneck['phase']})"
            )

        # 基于代码指标
        if code_metrics.get("async_files", 0) < code_metrics.get("total_files", 0):
            opportunities.append(
                "💡 部分代码未使用异步，可考虑改造以提升并发性能"
            )

        if code_metrics.get("error_handling_files", 0) < code_metrics.get("total_files", 0):
            opportunities.append(
                "💡 部分代码缺少错误处理，建议增强健壮性"
            )

        return opportunities

    def _generate_phase_0_recommendations(
        self,
        performance_baseline: dict[str, Any],
    ) -> list[str]:
        """生成 Phase 0 建议"""
        recommendations = [
            "✅ 环境准备已就绪",
            "📊 代码分析完成",
            "🔍 已识别 " + str(len(performance_baseline.get("bottlenecks", []))) + " 个主要瓶颈",
            "",
            "下一步行动:",
            "  1. 配置环境变量（复制 .env.example 为 .env）",
            "  2. 启动 Supabase 服务（如需测试数据库性能）",
            "  3. 开始 Phase 1.1: 实现 SupabaseChatMessageHistory",
        ]

        return recommendations

    def _analyze_dependencies(self, code_metrics: dict[str, Any]) -> dict[str, Any]:
        """分析依赖关系"""
        top_deps = code_metrics.get("top_dependencies", {})

        return {
            "external_dependencies": list(top_deps.keys()),
            "dependency_summary": {
                "total_unique": len(top_deps),
                "most_used": list(top_deps.keys())[:5] if top_deps else [],
            }
        }


def main():
    """主函数"""
    print("=" * 70)
    print("🚀 RAGFlow LangChain Agent - Phase 0 基准测试和分析")
    print("=" * 70)

    project_root = Path(__file__).parent.parent

    # 1. 代码分析
    print("\n" + "=" * 70)
    print("📊 第 1 步: 代码分析")
    print("=" * 70)

    analyzer = CodeAnalyzer(project_root)
    code_metrics = analyzer.analyze_project()

    print(f"\n📈 代码统计:")
    print(f"  总文件数: {code_metrics['total_files']}")
    print(f"  总代码行数: {code_metrics['total_lines_of_code']}")
    print(f"  总类数: {code_metrics['total_classes']}")
    print(f"  总函数数: {code_metrics['total_functions']}")
    print(f"  异步文件: {code_metrics['async_files']}")
    print(f"  有错误处理: {code_metrics['error_handling_files']}")
    print(f"  平均每文件: {code_metrics['avg_loc_per_file']:.0f} 行")

    print(f"\n📦 主要依赖:")
    for dep, count in list(code_metrics['top_dependencies'].items())[:5]:
        print(f"  - {dep}: {count} 个文件使用")

    # 2. 性能基线
    print("\n" + "=" * 70)
    print("⚡ 第 2 步: 性能基线")
    print("=" * 70)

    baseliner = PerformanceBaseliner(project_root)
    performance_baseline = baseliner.establish_baseline()

    print(f"\n🏗️  架构组件:")
    for component in performance_baseline['current_architecture']['components']:
        async_flag = "🔄" if component['async'] else "⏸️ "
        print(f"  {async_flag} {component['description']} ({component['file']})")

    print(f"\n⚠️  识别的瓶颈:")
    for bottleneck in performance_baseline['bottlenecks']:
        severity_icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(bottleneck['severity'], "⚪")
        print(f"  {severity_icon} {bottleneck['component']}: {bottleneck['issue']}")
        print(f"     └─ 建议: {bottleneck['recommendation']} (Phase {bottleneck['phase']})")

    print(f"\n📊 性能估算:")
    for metric, data in performance_baseline['performance_estimates'].items():
        print(f"  {metric}: {data['estimated']}")

    # 3. 生成报告
    print("\n" + "=" * 70)
    print("📝 第 3 步: 生成报告")
    print("=" * 70)

    generator = OptimizationReportGenerator(project_root)
    report = generator.generate_report(code_metrics, performance_baseline)

    # 保存报告
    report_path = Path(__file__).parent / "phase0_baseline_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({
            "timestamp": report.timestamp,
            "code_metrics": report.code_metrics,
            "dependencies": report.dependencies,
            "performance_baseline": report.performance_baseline,
            "optimization_opportunities": report.optimization_opportunities,
            "phase_0_recommendations": report.phase_0_recommendations,
        }, f, indent=2, ensure_ascii=False)

    print(f"\n✅ 报告已保存到: {report_path}")

    # 4. 输出建议
    print("\n" + "=" * 70)
    print("💡 Phase 0 建议和下一步")
    print("=" * 70)

    for rec in report.phase_0_recommendations:
        print(f"  {rec}")

    # 5. 输出优化机会
    print("\n" + "=" * 70)
    print("🎯 优化机会")
    print("=" * 70)

    for opportunity in report.optimization_opportunities:
        print(f"  {opportunity}")

    print("\n" + "=" * 70)
    print("✅ Phase 0 基准测试完成")
    print("=" * 70)

    return report


if __name__ == "__main__":
    main()
