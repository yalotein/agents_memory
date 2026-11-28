"""Report files of the live A2A fleet run (``tests/test_real_a2a.py``), split out by topic."""

from __future__ import annotations

import json
from datetime import UTC, datetime


def _counts(test_results: list[dict]) -> tuple[int, int]:
    return len(test_results), sum(1 for r in test_results if r["success"])


def write_json_report(report_path: str, test_results: list[dict], total_duration: float) -> None:
    """Sync JSON report writer — runs in a worker thread off the async loop."""
    total_count, success_count = _counts(test_results)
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


def write_md_report(md_report_path: str, test_results: list[dict], total_duration: float) -> None:
    """Sync Markdown report writer — runs in a worker thread off the async loop."""
    total_count, success_count = _counts(test_results)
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
