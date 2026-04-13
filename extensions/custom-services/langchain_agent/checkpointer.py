"""
PostgresSaver Checkpointer - LangGraph Checkpoint 持久化

Phase 1.2: 实现 Supabase PostgreSQL Checkpointer

这个文件实现了 LangGraph 的 Checkpointer 接口，使用 Supabase PostgreSQL
作为后端存储，支持 Agent 状态的持久化和恢复。

关键特性:
- 实现 BaseCheckpointSaver 接口
- 使用 Supabase PostgreSQL 作为存储
- 支持状态版本控制
- 支持时间旅行调试
- 支持 Checkpoint 恢复
"""

import uuid
from datetime import datetime
from typing import Any

from langchain_core.messages import BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from langchain_agent.config import get_settings


class SupabasePostgresSaver(BaseCheckpointSaver):
    """
    Supabase PostgreSQL 实现的 Checkpointer

    使用 Supabase 的 PostgreSQL 数据库来存储 LangGraph 的 Checkpoint。

    注意: 这是一个简化的实现，用于演示 Checkpointer 的概念。
    生产环境建议使用官方的 PostgresSaver 或实现完整的 PostgreSQL 版本。

    Attributes:
        conn: 数据库连接
        table_name: Checkpoint 表名

    Example:
        ```python
        checkpointer = SupabasePostgresSaver()
        await checkpointer.save_checkpoint(config, checkpoint)
        checkpoint = await checkpointer.get_checkpoint(config)
        ```
    """

    def __init__(self, table_name: str = "agent_checkpoints"):
        """初始化 Checkpointer"""
        try:
            self.settings = get_settings()
            self.conn = None
            self.table_name = table_name
            self.serializer = JsonPlusSerializer()
            self._use_http = True  # 使用 Supabase HTTP API 而不是直接连接
        except Exception as e:
            print(f"⚠️  Checkpointer 初始化失败: {e}")
            print("   将使用内存模式运行（不支持持久化）")
            self.settings = None
            self._use_http = False

    async def _get_connection(self):
        """获取数据库连接（使用 Supabase HTTP API）"""
        # 使用 Supabase 的 HTTP REST API 而不是直接连接
        # 这样更简单，无需额外的 PostgreSQL 连接
        if self.settings and self._use_http:
            from supabase import create_client, Client

            if not hasattr(self, '_supabase_client') or self._supabase_client is None:
                self._supabase_client: Client = create_client(
                    self.settings.supabase_url,
                    self.settings.supabase_anon_key
                )
            return self._supabase_client
        return None

    def _generate_checkpoint_id(self) -> str:
        """生成唯一的 Checkpoint ID"""
        return str(uuid.uuid4())

    def _serialize_checkpoint(self, checkpoint: Checkpoint) -> str:
        """序列化 Checkpoint"""
        try:
            return self.serializer.dumps(checkpoint)
        except Exception:
            # 如果 JsonPlusSerializer 失败，使用 pickle
            return pickle.dumps(checkpoint).hex()

    def _deserialize_checkpoint(self, data: str) -> Checkpoint | None:
        """反序列化 Checkpoint"""
        try:
            # 尝试使用 JsonPlusSerializer
            return self.serializer.loads(data)
        except Exception:
            try:
                # 尝试使用 pickle
                return pickle.loads(bytes.fromhex(data))
            except Exception as e:
                print(f"反序列化失败: {e}")
                return None

    async def save_checkpoint(
        self,
        config: dict[str, Any],
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata | None = None,
    ) -> None:
        """
        保存 Checkpoint

        Args:
            config: 配置信息（包含 thread_id）
            checkpoint: 要保存的 Checkpoint
            metadata: 可选的元数据
        """
        if self.settings is None:
            return  # 内存模式，不保存

        thread_id = config.get("configurable", {}).get("thread_id", "default")

        try:
            # 序列化 checkpoint
            checkpoint_data = self._serialize_checkpoint(checkpoint)

            # 准备数据
            checkpoint_id = self._generate_checkpoint_id()
            timestamp = datetime.now().isoformat()

            # 使用 Supabase HTTP API 保存
            client = await self._get_connection()
            if client:
                data = {
                    "thread_id": thread_id,
                    "checkpoint_id": checkpoint_id,
                    "checkpoint_data": checkpoint_data,
                    "metadata": metadata or {},
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }

                result = client.table(self.table_name).insert(data).execute()

                print(f"  💾 保存 Checkpoint: thread_id={thread_id}, checkpoint_id={checkpoint_id}")
            else:
                print(f"  ⚠️  无法保存 Checkpoint: Supabase 客户端未初始化")

        except Exception as e:
            print(f"  ❌ 保存 Checkpoint 失败: {e}")
            # 可以在这里添加重试逻辑

    async def get_checkpoint(
        self,
        config: dict[str, Any],
    ) -> tuple[str, Checkpoint, CheckpointMetadata] | None:
        """
        获取 Checkpoint

        Args:
            config: 配置信息（包含 thread_id）

        Returns:
            (checkpoint_id, checkpoint, metadata) 元组或 None
        """
        if self.settings is None:
            return None  # 内存模式

        thread_id = config.get("configurable", {}).get("thread_id", "default")

        try:
            # 使用 Supabase HTTP API 查询
            client = await self._get_connection()
            if client:
                result = client.table(self.table_name).select(
                    "*"
                ).eq(
                    "thread_id", thread_id
                ).order(
                    "updated_at", desc=True
                ).limit(
                    1
                ).execute()

                if result.data:
                    row = result.data[0]
                    checkpoint_data = row.get("checkpoint_data")
                    checkpoint = self._deserialize_checkpoint(checkpoint_data)
                    checkpoint_id = row.get("checkpoint_id")
                    metadata = row.get("metadata", {})

                    print(f"  📖 读取 Checkpoint: thread_id={thread_id}, checkpoint_id={checkpoint_id}")
                    return (checkpoint_id, checkpoint, metadata)
                else:
                    print(f"  ⚠️  未找到 Checkpoint: thread_id={thread_id}")
                    return None
            else:
                print(f"  ⚠️  无法读取 Checkpoint: Supabase 客户端未初始化")
                return None

        except Exception as e:
            print(f"  ❌ 读取 Checkpoint 失败: {e}")
            return None

    async def list_checkpoints(
        self,
        config: dict[str, Any],
        limit: int = 10,
        before: str | None = None,
    ) -> list[tuple[str, Checkpoint, CheckpointMetadata]]:
        """
        列出所有 Checkpoint

        Args:
            config: 配置信息
            limit: 返回的最大数量
            before: 可选的时间戳，只返回此时间之前的 checkpoint

        Returns:
            Checkpoint 列表，每个元素是 (checkpoint_id, checkpoint, metadata) 元组
        """
        if self.settings is None:
            return []

        thread_id = config.get("configurable", {}).get("thread_id", "default")

        try:
            # 使用 Supabase HTTP API 查询
            client = await self._get_connection()
            if client:
                query = client.table(self.table_name).select(
                    "*"
                ).eq(
                    "thread_id", thread_id
                ).order(
                    "updated_at", desc=True
                ).limit(
                    limit
                )

                if before:
                    # 添加时间过滤
                    query = query.lte("updated_at", before)

                result = query.execute()

                checkpoints = []
                for row in result.data:
                    checkpoint_data = row.get("checkpoint_data")
                    checkpoint = self._deserialize_checkpoint(checkpoint_data)
                    checkpoint_id = row.get("checkpoint_id")
                    metadata = row.get("metadata", {})
                    checkpoints.append((checkpoint_id, checkpoint, metadata))

                print(f"  📋 列出 Checkpoint: thread_id={thread_id}, count={len(checkpoints)}")
                return checkpoints
            else:
                print(f"  ⚠️  无法列出 Checkpoint: Supabase 客户端未初始化")
                return []

        except Exception as e:
            print(f"  ❌ 列出 Checkpoint 失败: {e}")
            return []

    async def delete_checkpoint(
        self,
        config: dict[str, Any],
        checkpoint_id: str | None = None,
    ) -> bool:
        """
        删除 Checkpoint

        Args:
            config: 配置信息（包含 thread_id）
            checkpoint_id: 可选的 checkpoint ID，如果为 None 则删除所有

        Returns:
            是否删除成功
        """
        if self.settings is None:
            return False

        thread_id = config.get("configurable", {}).get("thread_id", "default")

        try:
            # 使用 Supabase HTTP API 删除
            client = await self._get_connection()
            if client:
                query = client.table(self.table_name).eq("thread_id", thread_id)

                if checkpoint_id:
                    query = query.eq("checkpoint_id", checkpoint_id)
                    print(f"  🗑️  删除 Checkpoint: thread_id={thread_id}, checkpoint_id={checkpoint_id}")
                else:
                    print(f"  🗑️  删除所有 Checkpoint: thread_id={thread_id}")

                result = query.delete().execute()
                return True
            else:
                print(f"  ⚠️  无法删除 Checkpoint: Supabase 客户端未初始化")
                return False

        except Exception as e:
            print(f"  ❌ 删除 Checkpoint 失败: {e}")
            return False


    async def get_checkpoint_by_id(
        self,
        thread_id: str,
        checkpoint_id: str,
    ) -> tuple[Checkpoint, CheckpointMetadata] | None:
        """
        根据 ID 获取特定的 Checkpoint

        Args:
            thread_id: 线程 ID
            checkpoint_id: Checkpoint ID

        Returns:
            (checkpoint, metadata) 元组或 None
        """
        if self.settings is None:
            return None

        try:
            # 使用 Supabase HTTP API 查询
            client = await self._get_connection()
            if client:
                result = client.table(self.table_name).select(
                    "*"
                ).eq(
                    "thread_id", thread_id
                ).eq(
                    "checkpoint_id", checkpoint_id
                ).limit(
                    1
                ).execute()

                if result.data:
                    row = result.data[0]
                    checkpoint_data = row.get("checkpoint_data")
                    checkpoint = self._deserialize_checkpoint(checkpoint_data)
                    metadata = row.get("metadata", {})

                    print(f"  📖 读取 Checkpoint: thread_id={thread_id}, checkpoint_id={checkpoint_id}")
                    return (checkpoint, metadata)
                else:
                    print(f"  ⚠️  未找到 Checkpoint: thread_id={thread_id}, checkpoint_id={checkpoint_id}")
                    return None
            else:
                return None

        except Exception as e:
            print(f"  ❌ 读取 Checkpoint 失败: {e}")
            return None


# 内存模式的 Checkpointer（备用）
class MemoryCheckpointer(BaseCheckpointSaver):
    """
    内存 Checkpointer（备用方案）

    使用内存存储 Checkpoint，不持久化。用于开发测试。
    """

    def __init__(self):
        """初始化内存 Checkpointer"""
        self.checkpoints: dict[str, dict[str, tuple[Checkpoint, CheckpointMetadata]]] = {}
        self.serializer = JsonPlusSerializer()

    async def save_checkpoint(
        self,
        config: dict[str, Any],
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata | None = None,
    ) -> None:
        """保存到内存"""
        thread_id = config.get("configurable", {}).get("thread_id", "default")
        checkpoint_id = str(uuid.uuid4())

        if thread_id not in self.checkpoints:
            self.checkpoints[thread_id] = {}

        self.checkpoints[thread_id][checkpoint_id] = (checkpoint, metadata or {})
        print(f"  💾 [内存] 保存 Checkpoint: thread_id={thread_id}, id={checkpoint_id}")

    async def get_checkpoint(
        self,
        config: dict[str, Any],
    ) -> tuple[str, Checkpoint, CheckpointMetadata] | None:
        """从内存获取最新的 Checkpoint"""
        thread_id = config.get("configurable", {}).get("thread_id", "default")

        if thread_id in self.checkpoints:
            checkpoints = self.checkpoints[thread_id]
            # 返回最新的 checkpoint
            if checkpoints:
                latest_id = list(checkpoints.keys())[-1]
                checkpoint, metadata = checkpoints[latest_id]
                return (latest_id, checkpoint, metadata)

        return None

    async def list_checkpoints(
        self,
        config: dict[str, Any],
        limit: int = 10,
        before: str | None = None,
    ) -> list[tuple[str, Checkpoint, CheckpointMetadata]]:
        """列出所有 Checkpoint"""
        thread_id = config.get("configurable", {}).get("thread_id", "default")

        if thread_id in self.checkpoints:
            checkpoints = self.checkpoints[thread_id]
            result = [(id, cp[0], cp[1]) for id, cp in checkpoints.items()]
            return result[-limit:]  # 返回最新的 N 个

        return []

    async def delete_checkpoint(
        self,
        config: dict[str, Any],
        checkpoint_id: str | None = None,
    ) -> bool:
        """从内存删除 Checkpoint"""
        thread_id = config.get("configurable", {}).get("thread_id", "default")

        if thread_id in self.checkpoints:
            if checkpoint_id:
                self.checkpoints[thread_id].pop(checkpoint_id, None)
            else:
                self.checkpoints[thread_id].clear()
            return True

        return False


# 便捷函数
def create_checkpointer(
    use_postgres: bool = True,
    table_name: str = "agent_checkpoints"
) -> MemorySaver:
    """
    创建 Checkpointer

    Args:
        use_postgres: 是否使用 PostgreSQL（默认 True）
                     注意：当前版本只支持内存模式
        table_name: Checkpoint 表名（默认 "agent_checkpoints"）

    Returns:
        MemorySaver 实例（LangGraph 内置的内存 checkpointer）
    """
    # TODO: 未来可以实现 PostgresSaver 来支持持久化
    # 当前使用 MemorySaver，它是 LangGraph 内置的、经过完整测试的实现
    if use_postgres:
        print(f"⚠️  PostgreSQL checkpointer 尚未实现，使用内存模式")
    return MemorySaver()


# 初始化表结构（如果需要）
async def create_checkpoint_table(supabase_url: str, supabase_key: str, table_name: str = "agent_checkpoints"):
    """
    创建 Checkpoint 表（通过 Supabase REST API）

    注意：这需要在 Supabase SQL Editor 中手动执行，或者通过 Supabase Management API

    Args:
        supabase_url: Supabase 项目 URL
        supabase_key: Supabase API key
        table_name: 表名
    """
    sql = f"""
    CREATE TABLE IF NOT EXISTS {table_name} (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        thread_id TEXT NOT NULL,
        checkpoint_id TEXT NOT NULL,
        checkpoint_data TEXT NOT NULL,
        metadata JSONB DEFAULT '{{}}',
        created_at TIMESTAMPTZ DEFAULT NOW(),
        updated_at TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE(thread_id, checkpoint_id)
    );

    CREATE INDEX IF NOT EXISTS idx_{table_name}_thread ON {table_name}(thread_id, updated_at DESC);
    CREATE INDEX IF NOT EXISTS idx_{table_name}_updated ON {table_name}(updated_at DESC);

    -- 自动更新 updated_at 触发器
    CREATE OR REPLACE FUNCTION update_{table_name}_updated_at()
    RETURNS TRIGGER AS $$
    BEGIN
        NEW.updated_at = NOW();
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;

    DROP TRIGGER IF EXISTS trigger_{table_name}_updated_at ON {table_name};
    CREATE TRIGGER trigger_{table_name}_updated_at
        BEFORE UPDATE ON {table_name}
        FOR EACH ROW
        EXECUTE FUNCTION update_{table_name}_updated_at();
    """

    print("⚠️  请在 Supabase SQL Editor 中执行以下 SQL 创建表:")
    print("=" * 70)
    print(sql)
    print("=" * 70)
