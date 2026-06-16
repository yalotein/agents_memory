-- Supabase 用户 Provisioning 表
-- 用于跟踪哪些 Supabase 用户已在 RAGFlow 中创建了对应用户

-- 创建表
CREATE TABLE IF NOT EXISTS user_provisioning (
    sub TEXT PRIMARY KEY,                    -- Supabase JWT 中的 sub（用户唯一标识）
    ragflow_provisioned BOOLEAN DEFAULT FALSE,  -- 是否已在 RAGFlow 创建用户
    ragflow_user_id TEXT,                    -- RAGFlow 中的 user_id（目前等于 sub）
    email TEXT,                              -- 用户邮箱（从 JWT 解析）
    provisioned_at TIMESTAMPTZ DEFAULT NOW(),  -- Provisioning 时间
    last_seen_at TIMESTAMPTZ DEFAULT NOW()   -- 最后活跃时间
);

-- 启用 RLS
ALTER TABLE user_provisioning ENABLE ROW LEVEL SECURITY;

-- RLS 策略：只允许通过 service_role key 进行读写，普通认证用户只读
CREATE POLICY "Service role can do anything"
    ON user_provisioning
    FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

-- 可选：创建索引加速查询
CREATE INDEX IF NOT EXISTS idx_user_provisioning_email ON user_provisioning(email);
CREATE INDEX IF NOT EXISTS idx_user_provisioning_provisioned ON user_provisioning(ragflow_provisioned);

-- 添加注释
COMMENT ON TABLE user_provisioning IS '跟踪 Supabase 用户在 RAGFlow 中的 provisioning 状态';
COMMENT ON COLUMN user_provisioning.sub IS 'Supabase Auth 用户 ID (JWT sub)';
COMMENT ON COLUMN user_provisioning.ragflow_provisioned IS '是否已在 RAGFlow 创建用户';
COMMENT ON COLUMN user_provisioning.ragflow_user_id IS 'RAGFlow user_id（设计上等于 sub）';
