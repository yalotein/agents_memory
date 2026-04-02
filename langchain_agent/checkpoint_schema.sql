-- ============================================================================
-- LangGraph Checkpoint 表结构
-- ============================================================================
-- 这个文件定义了用于存储 LangGraph Agent Checkpoint 的表结构
--
-- 用途:
-- - 存储 Agent 对话状态
-- - 支持断点续传
-- - 支持时间旅行调试
-- - 支持状态恢复
--
-- 执行方法:
-- 1. 在 Supabase SQL Editor 中执行
-- 2. 或使用 psql 命令: psql -f checkpoint_schema.sql
-- ============================================================================

-- 启用 UUID 扩展（如果未启用）
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ============================================================================
-- 主表: agent_checkpoints
-- ============================================================================

CREATE TABLE IF NOT EXISTS agent_checkpoints (
    -- 主键
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),

    -- Checkpoint 标识
    thread_id TEXT NOT NULL,           -- 对话线程 ID
    checkpoint_id TEXT NOT NULL,       -- Checkpoint ID (UUID)

    -- Checkpoint 数据
    checkpoint_data TEXT NOT NULL,     -- 序列化的 Checkpoint 数据 (JSON)

    -- 元数据
    metadata JSONB DEFAULT '{}',       -- Checkpoint 元数据（步数、时间戳等）

    -- 时间戳
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),

    -- 唯一约束
    CONSTRAINT agent_checkpoints_unique UNIQUE (thread_id, checkpoint_id)
);

-- ============================================================================
-- 索引
-- ============================================================================

-- 按线程查询（最常用）
CREATE INDEX IF NOT EXISTS idx_agent_checkpoints_thread
ON agent_checkpoints(thread_id, updated_at DESC);

-- 按更新时间查询
CREATE INDEX IF NOT EXISTS idx_agent_checkpoints_updated
ON agent_checkpoints(updated_at DESC);

-- 元数据查询（可选，用于高级查询）
CREATE INDEX IF NOT EXISTS idx_agent_checkpoints_metadata
ON agent_checkpoints USING GIN(metadata);

-- ============================================================================
-- 触发器: 自动更新 updated_at
-- ============================================================================

CREATE OR REPLACE FUNCTION update_agent_checkpoints_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_agent_checkpoints_updated_at
ON agent_checkpoints;

CREATE TRIGGER trigger_agent_checkpoints_updated_at
    BEFORE UPDATE ON agent_checkpoints
    FOR EACH ROW
    EXECUTE FUNCTION update_agent_checkpoints_updated_at();

-- ============================================================================
-- 示例数据（可选）
-- ============================================================================

-- INSERT INTO agent_checkpoints (thread_id, checkpoint_id, checkpoint_data, metadata)
-- VALUES (
--     'demo-thread-1',
--     'ckpt-001',
--     '{"messages": [{"type": "human", "content": "Hello"}]}',
--     '{"step": 1, "source": "test"}'
-- );

-- ============================================================================
-- 查询示例
-- ============================================================================

-- 1. 获取某个线程的最新 Checkpoint
-- SELECT * FROM agent_checkpoints
-- WHERE thread_id = 'demo-thread-1'
-- ORDER BY updated_at DESC
-- LIMIT 1;

-- 2. 获取某个线程的所有 Checkpoint
-- SELECT * FROM agent_checkpoints
-- WHERE thread_id = 'demo-thread-1'
-- ORDER BY updated_at DESC;

-- 3. 获取最近的 N 个 Checkpoint
-- SELECT * FROM agent_checkpoints
-- ORDER BY updated_at DESC
-- LIMIT 10;

-- 4. 删除某个线程的所有 Checkpoint
-- DELETE FROM agent_checkpoints
-- WHERE thread_id = 'demo-thread-1';

-- ============================================================================
-- 清理和维护
-- ============================================================================

-- 删除超过 30 天的旧 Checkpoint
-- DELETE FROM agent_checkpoints
-- WHERE updated_at < NOW() - INTERVAL '30 days';

-- 查看表大小
-- SELECT pg_size_pretty(pg_total_relation_size('agent_checkpoints'));

-- 查看行数
-- SELECT COUNT(*) FROM agent_checkpoints;
