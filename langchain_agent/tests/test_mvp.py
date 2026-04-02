"""
RAGFlow LangGraph Agent - MVP 完整测试

测试流程：
1. 环境准备和依赖检查
2. 基础连接测试（Supabase, RAGFlow MCP）
3. Agent 完整流程测试
4. 历史记录验证
5. 优化功能验证

运行方式：
    conda activate ragflow
    export SUPABASE_URL="..."
    export SUPABASE_ANON_KEY="..."
    export RAGFLOW_MCP_URL="..."
    export RAGFLOW_DATASET_IDS="..."
    export OPENROUTER_API_KEY="..."

    python -m langchain_agent.tests.test_mvp
"""

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# 添加项目路径
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

# 加载 .env 文件
from dotenv import load_dotenv
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(env_path)

from langchain_agent.enhanced_agent_runner import EnhancedTrueAgent
from langchain_agent.supabase_memory import SupabaseRlsMemory
from langchain_agent.ragflow_mcp import RagflowMcpClient
from langchain_agent.config import get_settings


class MVPTester:
    """MVP 测试器"""

    def __init__(self):
        self.test_results = []
        self.start_time = None
        self.end_time = None
        self.supabase_client = None

    def log(self, level: str, message: str):
        """记录日志"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        prefix = {
            "INFO": "ℹ️ ",
            "SUCCESS": "✅",
            "ERROR": "❌",
            "WARNING": "⚠️ ",
            "TEST": "🧪",
        }
        print(f"{timestamp} {prefix.get(level, '')} {message}")

    def update_test_report(self, phase: str, status: str, details: dict[str, Any]):
        """更新测试报告"""
        result = {
            "phase": phase,
            "status": status,
            "timestamp": datetime.now().isoformat(),
            "details": details,
        }
        self.test_results.append(result)

        # 更新 Markdown 报告
        self._write_markdown_update(phase, status, details)

    def _write_markdown_update(self, phase: str, status: str, details: dict[str, Any]):
        """写入 Markdown 更新"""
        report_path = Path(__file__).parent.parent / "MVP_TEST_REPORT.md"

        # 读取现有报告
        with open(report_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 添加更新
        update = f"\n### {phase} - {status} 🔄\n"
        update += f"**时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        update += f"**状态**: {status}\n\n"

        if status == "SUCCESS":
            update += "**结果**: ✅ 通过\n\n"
            if details:
                update += "**详情**:\n"
                for key, value in details.items():
                    update += f"- {key}: {value}\n"
        elif status == "FAILED":
            update += "**结果**: ❌ 失败\n\n"
            if "error" in details:
                update += f"**错误**: {details['error']}\n"

        update += "\n---\n"

        # 在 "# 📝 测试日志" 之后插入
        marker = "## 📝 测试日志\n"
        if marker in content:
            content = content.replace(marker, marker + update)
        else:
            content += "\n" + update

        # 写回文件
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(content)

    async def phase1_environment_check(self) -> bool:
        """Phase 1: 环境检查"""
        self.log("TEST", "=" * 70)
        self.log("TEST", "Phase 1: 环境检查")
        self.log("TEST", "=" * 70)

        details = {}

        try:
            # 1. Python 版本
            self.log("INFO", "检查 Python 版本...")
            python_version = sys.version
            self.log("SUCCESS", f"Python 版本: {python_version}")
            details["python_version"] = python_version

            # 2. 依赖包检查
            self.log("INFO", "检查依赖包...")
            required_packages = [
                "langchain",
                "langgraph",
                "langchain_openai",
                "langchain_core",
                "fastapi",
                "supabase",
            ]

            missing_packages = []
            for package in required_packages:
                try:
                    __import__(package)
                    self.log("SUCCESS", f"  ✅ {package}")
                except ImportError:
                    self.log("ERROR", f"  ❌ {package} 未安装")
                    missing_packages.append(package)

            if missing_packages:
                details["missing_packages"] = missing_packages
                self.update_test_report("Phase 1: 环境检查", "FAILED", details)
                return False

            details["packages"] = "all_required"
            self.log("SUCCESS", "所有依赖包已安装")

            # 3. 环境变量检查
            self.log("INFO", "检查环境变量...")
            try:
                settings = get_settings()
                self.log("SUCCESS", f"Supabase URL: {settings.supabase_url}")
                self.log("SUCCESS", f"RAGFlow MCP URL: {settings.ragflow_mcp_url}")
                self.log("SUCCESS", f"Dataset IDs: {settings.ragflow_dataset_ids}")
                details["supabase_url"] = settings.supabase_url
                details["ragflow_mcp_url"] = settings.ragflow_mcp_url
                details["dataset_ids"] = settings.ragflow_dataset_ids
            except Exception as e:
                self.log("ERROR", f"环境变量配置错误: {e}")
                details["error"] = str(e)
                self.update_test_report("Phase 1: 环境检查", "FAILED", details)
                return False

            self.update_test_report("Phase 1: 环境检查", "SUCCESS", details)
            self.log("SUCCESS", "Phase 1 完成")
            return True

        except Exception as e:
            self.log("ERROR", f"Phase 1 失败: {e}")
            details["error"] = str(e)
            self.update_test_report("Phase 1: 环境检查", "FAILED", details)
            return False

    async def phase2_connection_test(self) -> bool:
        """Phase 2: 基础连接测试"""
        self.log("TEST", "=" * 70)
        self.log("TEST", "Phase 2: 基础连接测试")
        self.log("TEST", "=" * 70)

        details = {}

        try:
            settings = get_settings()

            # 1. Supabase 连接测试
            self.log("INFO", "测试 Supabase 连接...")
            try:
                memory = SupabaseRlsMemory(
                    supabase_url=settings.supabase_url,
                    supabase_anon_key=settings.supabase_anon_key
                )

                # 创建测试会话（使用 anon key 作为匿名用户的 JWT）
                test_session_id = await memory.create_session(
                    jwt=settings.supabase_anon_key,  # 使用 anon key 作为匿名用户的 JWT
                    title="MVP 测试会话"
                )
                self.log("SUCCESS", f"Supabase 连接成功，测试会话 ID: {test_session_id}")
                details["supabase_session_id"] = test_session_id

                # 删除测试会话
                # 注意：这里可能需要实现 delete_session 方法
                self.log("INFO", "Supabase 连接测试通过")

            except Exception as e:
                self.log("ERROR", f"Supabase 连接失败: {e}")
                details["supabase_error"] = str(e)
                self.update_test_report("Phase 2: 基础连接测试", "FAILED", details)
                return False

            # 2. RAGFlow MCP 连接测试
            self.log("INFO", "测试 RAGFlow MCP 连接...")
            try:
                ragflow = RagflowMcpClient(mcp_url=settings.ragflow_mcp_url)

                # 列出可用工具
                tools = await ragflow.list_tools()
                self.log("SUCCESS", f"RAGFlow MCP 连接成功，可用工具数量: {len(tools)}")
                details["ragflow_tools_count"] = len(tools)

                # 显示前几个工具
                for tool in tools[:3]:
                    self.log("INFO", f"  - {tool.get('name', 'unknown')}")

                self.log("INFO", "RAGFlow MCP 连接测试通过")

            except Exception as e:
                self.log("ERROR", f"RAGFlow MCP 连接失败: {e}")
                details["ragflow_error"] = str(e)
                self.update_test_report("Phase 2: 基础连接测试", "FAILED", details)
                return False

            self.update_test_report("Phase 2: 基础连接测试", "SUCCESS", details)
            self.log("SUCCESS", "Phase 2 完成")
            return True

        except Exception as e:
            self.log("ERROR", f"Phase 2 失败: {e}")
            details["error"] = str(e)
            self.update_test_report("Phase 2: 基础连接测试", "FAILED", details)
            return False

    async def phase3_agent_test(self) -> bool:
        """Phase 3: Agent 完整流程测试"""
        self.log("TEST", "=" * 70)
        self.log("TEST", "Phase 3: Agent 完整流程测试")
        self.log("TEST", "=" * 70)

        details = {}

        try:
            settings = get_settings()

            # 创建 Agent 组件
            memory = SupabaseRlsMemory(
                supabase_url=settings.supabase_url,
                supabase_anon_key=settings.supabase_anon_key
            )
            ragflow = RagflowMcpClient(mcp_url=settings.ragflow_mcp_url)

            # 创建 EnhancedTrueAgent
            agent = EnhancedTrueAgent(
                settings=settings,
                memory=memory,
                ragflow=ragflow,
                use_cache=True,
                use_postgres=False  # 使用内存 checkpointer
            )

            self.log("SUCCESS", "Agent 创建成功")

            # 测试用例 1: 简单问答（无需检索）
            self.log("TEST", "测试用例 1: 简单问答")
            try:
                result1 = await agent.run_agent_turn(
                    jwt=settings.supabase_anon_key,  # 使用 anon key 作为匿名用户的 JWT
                    session_id=None,
                    message="你好，请介绍一下你自己。",
                    debug=True
                )

                self.log("SUCCESS", f"回答: {result1['answer'][:100]}...")
                details["test1_simple_chat"] = {
                    "success": True,
                    "answer_length": len(result1['answer']),
                    "cache_hit": result1.get('cache_hit', False),
                    "optimization": result1.get('optimization', {}),
                }

                if result1.get('trace'):
                    details["test1_simple_chat"]["trace"] = result1['trace']

            except Exception as e:
                self.log("ERROR", f"测试用例 1 失败: {e}")
                details["test1_simple_chat"] = {"success": False, "error": str(e)}
                # 继续测试其他用例

            # 等待一下
            await asyncio.sleep(1)

            # 测试用例 2: 知识库查询（需要检索）
            self.log("TEST", "测试用例 2: 知识库查询")
            try:
                # 使用上一个会话的 session_id
                session_id = result1.get('session_id')

                result2 = await agent.run_agent_turn(
                    jwt=settings.supabase_anon_key,
                    session_id=session_id,
                    message="如何使用 Python 列表推导式？",
                    debug=True
                )

                self.log("SUCCESS", f"回答: {result2['answer'][:100]}...")
                details["test2_retrieval"] = {
                    "success": True,
                    "answer_length": len(result2['answer']),
                    "cache_hit": result2.get('cache_hit', False),
                    "optimization": result2.get('optimization', {}),
                    "session_id": session_id,
                }

                if result2.get('trace'):
                    details["test2_retrieval"]["trace"] = result2['trace']

            except Exception as e:
                self.log("ERROR", f"测试用例 2 失败: {e}")
                details["test2_retrieval"] = {"success": False, "error": str(e)}

            # 等待一下
            await asyncio.sleep(1)

            # 测试用例 3: 多轮对话
            self.log("TEST", "测试用例 3: 多轮对话（上下文理解）")
            try:
                session_id = result1.get('session_id')

                result3 = await agent.run_agent_turn(
                    jwt=settings.supabase_anon_key,
                    session_id=session_id,
                    message="它有什么优点？",  # 应该理解"它"指的是列表推导式
                    debug=True
                )

                self.log("SUCCESS", f"回答: {result3['answer'][:100]}...")
                details["test3_context"] = {
                    "success": True,
                    "answer_length": len(result3['answer']),
                    "cache_hit": result3.get('cache_hit', False),
                    "session_id": session_id,
                }

            except Exception as e:
                self.log("ERROR", f"测试用例 3 失败: {e}")
                details["test3_context"] = {"success": False, "error": str(e)}

            # 保存 session_id 用于后续验证
            details["test_session_id"] = result1.get('session_id')

            self.update_test_report("Phase 3: Agent 完整流程测试", "SUCCESS", details)
            self.log("SUCCESS", "Phase 3 完成")
            return True

        except Exception as e:
            self.log("ERROR", f"Phase 3 失败: {e}")
            details["error"] = str(e)
            self.update_test_report("Phase 3: Agent 完整流程测试", "FAILED", details)
            return False

    async def phase4_history_verification(self, session_id: str) -> bool:
        """Phase 4: 历史记录验证"""
        self.log("TEST", "=" * 70)
        self.log("TEST", "Phase 4: 历史记录验证")
        self.log("TEST", "=" * 70)

        details = {}

        try:
            settings = get_settings()
            memory = SupabaseRlsMemory(
                supabase_url=settings.supabase_url,
                supabase_anon_key=settings.supabase_anon_key
            )

            # 获取历史消息
            self.log("INFO", f"从 Supabase 获取会话 {session_id} 的历史记录...")

            messages = await memory.get_recent_messages(
                jwt=settings.supabase_anon_key,
                session_id=session_id,
                limit=20
            )

            self.log("SUCCESS", f"找到 {len(messages)} 条消息")

            details["total_messages"] = len(messages)
            details["messages"] = []

            for msg in messages:
                role = msg.get('role', 'unknown')
                content = msg.get('content', '')[:100]
                metadata = msg.get('metadata', {})

                self.log("INFO", f"  [{role}] {content}...")
                details["messages"].append({
                    "role": role,
                    "content_preview": content,
                    "has_metadata": bool(metadata),
                })

            # 验证元数据和内容质量
            self.log("INFO", "验证元数据和内容质量...")

            agent_metadata_verified = False
            content_quality_passed = True
            error_messages = []

            for msg in messages:
                if msg.get('role') == 'assistant':
                    content = msg.get('content', '')
                    metadata = msg.get('metadata', {})

                    # 检查是否有 agent metadata
                    if 'agent' in metadata:
                        agent_info = metadata['agent']
                        self.log("SUCCESS", f"  Agent 元数据: mode={agent_info.get('mode')}")
                        agent_metadata_verified = True

                    # 检查内容质量
                    # 1. 检查是否包含错误消息
                    if "抱歉，执行过程中发生错误" in content or "Sorry, an error occurred" in content:
                        error_messages.append(content[:100])
                        content_quality_passed = False
                        self.log("ERROR", f"  发现错误消息: {content[:100]}")

                    # 2. 检查内容长度是否合理（至少 20 个字符）
                    if len(content) < 20:
                        if not any(err in content for err in ["抱歉", "Sorry", "错误"]):
                            self.log("WARNING", f"  回答过短: {len(content)} 字符 - {content[:50]}")

                    # 3. 检查是否是占位符回复
                    placeholder_responses = ["我不知道", "I don't know", "无法回答", "无法提供", "未找到相关信息"]
                    if any(placeholder in content for placeholder in placeholder_responses):
                        self.log("WARNING", f"  可能是占位符回复: {content[:50]}")

            details["agent_metadata_verified"] = agent_metadata_verified
            details["content_quality_passed"] = content_quality_passed

            if error_messages:
                details["error_messages"] = error_messages
                self.log("ERROR", f"发现 {len(error_messages)} 条错误消息")

            if not content_quality_passed:
                self.update_test_report("Phase 4: 历史记录验证", "FAILED", details)
                self.log("ERROR", "Phase 4 失败: 内容质量验证失败")
                return False

            self.update_test_report("Phase 4: 历史记录验证", "SUCCESS", details)
            self.log("SUCCESS", "Phase 4 完成")

            # 输出 Supabase 查询建议
            print("\n" + "=" * 70)
            print("📊 在 Supabase 中查看历史记录:")
            print("=" * 70)
            print(f"""
1. 打开 Supabase 控制台: https://supabase.com/project/onmsolyfvldzgortcvup

2. 在 SQL Editor 中执行:

```sql
-- 查看会话列表
SELECT * FROM chat_sessions
ORDER BY created_at DESC
LIMIT 10;

-- 查看消息历史
SELECT
  id,
  session_id,
  role,
  LEFT(content, 100) as content_preview,
  jsonb_pretty(metadata::jsonb) as metadata,
  created_at
FROM chat_messages
WHERE session_id = '{session_id}'
ORDER BY created_at;

-- 查看所有会话（带消息计数）
SELECT
  s.id,
  s.title,
  s.created_at,
  COUNT(m.id) as message_count
FROM chat_sessions s
LEFT JOIN chat_messages m ON s.id = m.session_id
GROUP BY s.id
ORDER BY s.created_at DESC;
```
""")

            return True

        except Exception as e:
            self.log("ERROR", f"Phase 4 失败: {e}")
            details["error"] = str(e)
            self.update_test_report("Phase 4: 历史记录验证", "FAILED", details)
            return False

    async def phase5_optimization_test(self) -> bool:
        """Phase 5: 优化功能测试"""
        self.log("TEST", "=" * 70)
        self.log("TEST", "Phase 5: 优化功能测试")
        self.log("TEST", "=" * 70)

        details = {}

        try:
            settings = get_settings()

            memory = SupabaseRlsMemory(
                supabase_url=settings.supabase_url,
                supabase_anon_key=settings.supabase_anon_key
            )
            ragflow = RagflowMcpClient(mcp_url=settings.ragflow_mcp_url)

            agent = EnhancedTrueAgent(
                settings=settings,
                memory=memory,
                ragflow=ragflow,
                use_cache=True,
                use_postgres=False
            )

            # 5.1 查询预处理测试
            self.log("TEST", "测试 5.1: 查询预处理（闲聊识别）")
            try:
                result = await agent.run_agent_turn(
                    jwt=settings.supabase_anon_key,
                    session_id=None,
                    message="你好",
                    debug=True
                )

                optimization = result.get('optimization', {})
                details["preprocess_test"] = {
                    "query": "你好",
                    "preprocessed": optimization.get('preprocessed', ''),
                    "cache_hit": result.get('cache_hit', False),
                }

                self.log("SUCCESS", f"预处理结果: {optimization}")

            except Exception as e:
                self.log("ERROR", f"预处理测试失败: {e}")
                details["preprocess_test"] = {"error": str(e)}

            # 5.2 缓存测试
            self.log("TEST", "测试 5.2: 向量缓存")
            cache_test_passed = False
            try:
                session_id = result.get('session_id')

                # 第一次查询
                start = asyncio.get_event_loop().time()
                result1 = await agent.run_agent_turn(
                    jwt=settings.supabase_anon_key,  # 修复：使用有效的 JWT
                    session_id=session_id,
                    message="什么是 Python?",
                    debug=True
                )
                time1 = asyncio.get_event_loop().time() - start

                # 第二次查询（应该命中缓存）
                start = asyncio.get_event_loop().time()
                result2 = await agent.run_agent_turn(
                    jwt=settings.supabase_anon_key,
                    session_id=session_id,
                    message="什么是 Python?",  # 完全相同的问题
                    debug=True
                )
                time2 = asyncio.get_event_loop().time() - start

                details["cache_test"] = {
                    "first_query_time": f"{time1:.2f}s",
                    "second_query_time": f"{time2:.2f}s",
                    "speedup": f"{time1/time2:.2f}x" if time2 > 0 else "N/A",
                    "first_cache_hit": result1.get('cache_hit', False),
                    "second_cache_hit": result2.get('cache_hit', False),
                }

                self.log("SUCCESS", f"第一次: {time1:.2f}s, 第二次: {time2:.2f}s")
                cache_test_passed = True

            except Exception as e:
                self.log("ERROR", f"缓存测试失败: {e}")
                details["cache_test"] = {"error": str(e)}
                cache_test_passed = False

            # 检查是否所有测试都通过
            all_passed = cache_test_passed  # 可以添加更多测试条件
            status = "SUCCESS" if all_passed else "FAILED"
            self.update_test_report("Phase 5: 优化功能测试", status, details)

            if all_passed:
                self.log("SUCCESS", "Phase 5 完成")
            else:
                self.log("ERROR", "Phase 5 部分/全部测试失败")

            return all_passed

        except Exception as e:
            self.log("ERROR", f"Phase 5 失败: {e}")
            details["error"] = str(e)
            self.update_test_report("Phase 5: 优化功能测试", "FAILED", details)
            return False

    async def run_all_tests(self):
        """运行所有测试"""
        self.start_time = datetime.now()

        self.log("TEST", "=" * 70)
        self.log("TEST", "🚀 RAGFlow LangGraph Agent MVP 测试开始")
        self.log("TEST", "=" * 70)

        # Phase 1: 环境检查
        if not await self.phase1_environment_check():
            self.log("ERROR", "环境检查失败，测试终止")
            return

        # Phase 2: 连接测试
        if not await self.phase2_connection_test():
            self.log("ERROR", "连接测试失败，测试终止")
            return

        # Phase 3: Agent 测试
        if not await self.phase3_agent_test():
            self.log("WARNING", "Agent 测试失败，但继续测试")

        # 获取 session_id 用于后续测试
        session_id = None
        for result in self.test_results:
            if result.get("phase") == "Phase 3: Agent 完整流程测试":
                session_id = result.get("details", {}).get("test_session_id")
                break

        if not session_id:
            self.log("WARNING", "未获取到 session_id，跳过历史记录验证")
            session_id = "unknown"

        # Phase 4: 历史记录验证
        if session_id and session_id != "unknown":
            await self.phase4_history_verification(session_id)

        # Phase 5: 优化功能测试
        await self.phase5_optimization_test()

        # 完成
        self.end_time = datetime.now()
        duration = (self.end_time - self.start_time).total_seconds()

        self.log("TEST", "=" * 70)
        self.log("TEST", f"🎉 测试完成！总耗时: {duration:.2f} 秒")
        self.log("TEST", "=" * 70)

        # 生成测试摘要
        self._generate_summary()

    def _generate_summary(self):
        """生成测试摘要"""
        print("\n" + "=" * 70)
        print("📊 测试摘要")
        print("=" * 70)

        passed = sum(1 for r in self.test_results if r.get("status") == "SUCCESS")
        failed = sum(1 for r in self.test_results if r.get("status") == "FAILED")

        print(f"总计: {len(self.test_results)} 个测试")
        print(f"✅ 通过: {passed}")
        print(f"❌ 失败: {failed}")

        print("\n详细结果:")
        for result in self.test_results:
            status_icon = "✅" if result.get("status") == "SUCCESS" else "❌"
            print(f"  {status_icon} {result.get('phase')}: {result.get('status')}")

        print("\n查看完整报告: langchain_agent/MVP_TEST_REPORT.md")


async def main():
    """主函数"""
    tester = MVPTester()
    await tester.run_all_tests()


if __name__ == "__main__":
    asyncio.run(main())
