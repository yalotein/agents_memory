-- agents_memory Database Initialization Script
--
-- This script sets up the database schema for the Multi-Agent system.
-- It includes:
-- 1. Agent request tracking table
-- 2. Session history table
-- 3. Agent metrics table
-- 4. Required indexes
--
-- Usage: This is a REFERENCE schema. It is NOT auto-mounted by any Docker Compose
--   service today (docker-compose.test.yml's postgres mounts
--   extensions/testing/demo_agent/sql into /docker-entrypoint-initdb.d instead).
--   To have Postgres run this on first startup, mount it into the init dir, e.g.
--   under the postgres service `volumes:` add:
--     - ./scripts/init-db.sql:/docker-entrypoint-initdb.d/00-init-db.sql:ro
--   or apply it manually:
--     psql "$DATABASE_URL" -f scripts/init-db.sql

-- ============================================================================
-- Enable required extensions
-- ============================================================================
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";

-- ============================================================================
-- Agent Requests Table
-- ============================================================================
CREATE TABLE IF NOT EXISTS agent_requests (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_id TEXT UNIQUE NOT NULL,
    source TEXT NOT NULL,
    task_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'processing',
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    callback_url TEXT,
    session_id TEXT,
    parent_request_id TEXT,
    metadata JSONB DEFAULT '{}',
    result JSONB,
    error TEXT,
    agent_type TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for agent_requests
CREATE INDEX IF NOT EXISTS idx_agent_requests_request_id ON agent_requests(request_id);
CREATE INDEX IF NOT EXISTS idx_agent_requests_status ON agent_requests(status);
CREATE INDEX IF NOT EXISTS idx_agent_requests_source ON agent_requests(source);
CREATE INDEX IF NOT EXISTS idx_agent_requests_session_id ON agent_requests(session_id);
CREATE INDEX IF NOT EXISTS idx_agent_requests_started_at ON agent_requests(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_requests_parent_request_id ON agent_requests(parent_request_id);
CREATE INDEX IF NOT EXISTS idx_agent_requests_agent_type ON agent_requests(agent_type);

-- GIN index for JSONB metadata
CREATE INDEX IF NOT EXISTS idx_agent_requests_metadata ON agent_requests USING gin(metadata);

-- ============================================================================
-- Session History Table
-- ============================================================================
CREATE TABLE IF NOT EXISTS session_history (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id TEXT NOT NULL,
    request_id TEXT NOT NULL REFERENCES agent_requests(request_id) ON DELETE CASCADE,
    role TEXT NOT NULL,  -- 'user' or 'assistant'
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata JSONB DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_session_history_session_id ON session_history(session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_session_history_request_id ON session_history(request_id);

-- ============================================================================
-- Agent Metrics Table
-- ============================================================================
CREATE TABLE IF NOT EXISTS agent_metrics (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_type TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    metric_value FLOAT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata JSONB DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_agent_metrics_agent_type ON agent_metrics(agent_type, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_metrics_metric_name ON agent_metrics(metric_name);

-- ============================================================================
-- Agent Heartbeats Table
-- ============================================================================
CREATE TABLE IF NOT EXISTS agent_heartbeats (
    agent_id TEXT PRIMARY KEY,
    agent_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'idle',
    active_requests INTEGER DEFAULT 0,
    last_heartbeat TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata JSONB DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_agent_heartbeats_agent_type ON agent_heartbeats(agent_type);
CREATE INDEX IF NOT EXISTS idx_agent_heartbeats_last_heartbeat ON agent_heartbeats(last_heartbeat);

-- ============================================================================
-- Vector Storage (for RAG)
-- ============================================================================
CREATE TABLE IF NOT EXISTS document_vectors (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding vector(1536),  -- OpenAI embedding dimension
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_document_vectors_document_id ON document_vectors(document_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_document_vectors_embedding ON document_vectors USING ivfflat(embedding vector_cosine_ops) WITH (lists = 100);

-- ============================================================================
-- Function to update updated_at timestamp
-- ============================================================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Trigger for agent_requests
DROP TRIGGER IF EXISTS update_agent_requests_updated_at ON agent_requests;
CREATE TRIGGER update_agent_requests_updated_at
    BEFORE UPDATE ON agent_requests
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- View for request statistics
-- ============================================================================
CREATE OR REPLACE VIEW request_stats AS
SELECT
    DATE(started_at) as date,
    source,
    agent_type,
    COUNT(*) as total_requests,
    COUNT(*) FILTER (WHERE status = 'success') as successful,
    COUNT(*) FILTER (WHERE status = 'failed') as failed,
    AVG(EXTRACT(EPOCH FROM (completed_at - started_at))) as avg_duration_seconds
FROM agent_requests
WHERE started_at >= NOW() - INTERVAL '30 days'
GROUP BY DATE(started_at), source, agent_type
ORDER BY date DESC, source, agent_type;

-- ============================================================================
-- Sample data (optional - remove for production)
-- ============================================================================
-- Insert a sample agent heartbeat
INSERT INTO agent_heartbeats (agent_id, agent_type, status, active_requests)
VALUES ('rag-agent-1', 'rag_agent', 'idle', 0)
ON CONFLICT (agent_id) DO NOTHING;

-- ============================================================================
-- Grant permissions (if using a non-superuser)
-- ============================================================================
-- GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO agent;
-- GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO agent;
-- GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO agent;

-- ============================================================================
-- Verification query
-- ============================================================================
-- After running this script, verify with:
-- \dt
-- SELECT * FROM request_stats LIMIT 10;
