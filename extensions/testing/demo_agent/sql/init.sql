-- Demo Agent 测试数据库初始化脚本

-- 创建 Agent 消息存储表
CREATE TABLE IF NOT EXISTS agent_messages (
    id SERIAL PRIMARY KEY,
    agent_id VARCHAR(100) NOT NULL,
    session_id VARCHAR(100) NOT NULL,
    role VARCHAR(50) NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_agent_session (agent_id, session_id),
    INDEX idx_created_at (created_at)
);

-- 创建 A2A 调用日志表
CREATE TABLE IF NOT EXISTS a2a_call_log (
    id SERIAL PRIMARY KEY,
    request_id VARCHAR(100) NOT NULL,
    trace_id VARCHAR(100),
    caller_agent VARCHAR(100) NOT NULL,
    callee_agent VARCHAR(100) NOT NULL,
    action VARCHAR(100) NOT NULL,
    status VARCHAR(50) NOT NULL,
    request_data JSONB,
    response_data JSONB,
    error_message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    duration_ms INTEGER,
    INDEX idx_trace_id (trace_id),
    INDEX idx_caller (caller_agent),
    INDEX idx_callee (callee_agent)
);

-- 创建 Agent 状态表（用于分布式锁和状态同步）
CREATE TABLE IF NOT EXISTS agent_state (
    agent_id VARCHAR(100) PRIMARY KEY,
    status VARCHAR(50) DEFAULT 'active',
    last_heartbeat TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    capabilities JSONB,
    metadata JSONB
);

-- 插入测试数据
INSERT INTO agent_state (agent_id, status, capabilities) VALUES
    ('agent_alpha', 'active', '["chat", "technical_discussion", "ask_opinion"]'::jsonb),
    ('agent_beta', 'active', '["chat", "code_review", "ask_opinion"]'::jsonb),
    ('agent_gamma', 'active', '["chat", "architecture_design", "ask_opinion"]'::jsonb)
ON CONFLICT (agent_id) DO NOTHING;
