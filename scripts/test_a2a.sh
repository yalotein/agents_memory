#!/bin/bash
# A2A 部署验证测试脚本
# 用于验证 RAGFlow Agent 的 A2A 通信功能

set -e

# 配置
AGENT_URL="${AGENT_URL:-http://localhost:8008}"
A2A_URL="${AGENT_URL}/a2a"

# 颜色输出
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo "=================================="
echo "A2A 部署验证测试"
echo "=================================="
echo "Agent URL: $AGENT_URL"
echo ""

# 测试 1: 健康检查
echo -e "${YELLOW}[测试 1] 健康检查 /health${NC}"
HEALTH_RESPONSE=$(curl -s "$AGENT_URL/health")
if echo "$HEALTH_RESPONSE" | grep -q "ok"; then
    echo -e "${GREEN}✓ 健康检查通过${NC}"
    echo "  响应: $HEALTH_RESPONSE"
else
    echo -e "${RED}✗ 健康检查失败${NC}"
    echo "  响应: $HEALTH_RESPONSE"
    exit 1
fi
echo ""

# 测试 2: A2A 健康检查
echo -e "${YELLOW}[测试 2] A2A 健康检查 /a2a/health${NC}"
A2A_HEALTH_RESPONSE=$(curl -s "$A2A_URL/health")
if echo "$A2A_HEALTH_RESPONSE" | grep -q "healthy"; then
    echo -e "${GREEN}✓ A2A 健康检查通过${NC}"
    echo "  响应: $A2A_HEALTH_RESPONSE"
else
    echo -e "${RED}✗ A2A 健康检查失败${NC}"
    echo "  响应: $A2A_HEALTH_RESPONSE"
    exit 1
fi
echo ""

# 测试 3: 列出可用的 A2A Actions
echo -e "${YELLOW}[测试 3] 列出可用的 A2A Actions /a2a/actions${NC}"
ACTIONS_RESPONSE=$(curl -s "$A2A_URL/actions")
echo "  响应: $ACTIONS_RESPONSE"
if echo "$ACTIONS_RESPONSE" | grep -q "query_knowledge"; then
    echo -e "${GREEN}✓ A2A Actions 列出成功${NC}"
else
    echo -e "${RED}✗ A2A Actions 列出失败${NC}"
fi
echo ""

# 测试 4: A2A 调用测试 (health_check action)
echo -e "${YELLOW}[测试 4] A2A 调用测试 - health_check action${NC}"
A2A_CALL_RESPONSE=$(curl -s -X POST "$A2A_URL/call" \
    -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
    -H "X-Request-ID: test-$(date +%s)" \
    -H "X-Caller-Agent: agent_b" \
    -H "Content-Type: application/json" \
    -d '{
        "agent_type": "ragflow_agent",
        "action": "health_check",
        "params": {}
    }')
echo "  响应: $A2A_CALL_RESPONSE"
if echo "$A2A_CALL_RESPONSE" | grep -q '"status":"success"'; then
    echo -e "${GREEN}✓ A2A 调用成功${NC}"
else
    echo -e "${RED}✗ A2A 调用失败${NC}"
    echo "  可能原因: API Key 不匹配或 ACL 配置问题"
fi
echo ""

# 测试 5: 测试无效的 API Key
echo -e "${YELLOW}[测试 5] 测试无效的 API Key (应返回 401)${NC}"
INVALID_KEY_RESPONSE=$(curl -s -w "\n%{http_code}" -X POST "$A2A_URL/call" \
    -H "X-Agent-API-Key: invalid_key" \
    -H "X-Request-ID: test-invalid-$(date +%s)" \
    -H "X-Caller-Agent: agent_b" \
    -H "Content-Type: application/json" \
    -d '{
        "agent_type": "ragflow_agent",
        "action": "health_check",
        "params": {}
    }')
HTTP_CODE=$(echo "$INVALID_KEY_RESPONSE" | tail -n1)
if [ "$HTTP_CODE" = "401" ]; then
    echo -e "${GREEN}✓ 无效 API Key 被正确拒绝${NC}"
else
    echo -e "${RED}✗ 无效 API Key 应该返回 401，实际返回: $HTTP_CODE${NC}"
fi
echo ""

# 测试 6: 测试 ACL 拒绝
echo -e "${YELLOW}[测试 6] 测试 ACL 拒绝 (使用未授权的 agent)${NC}"
ACL_RESPONSE=$(curl -s -X POST "$A2A_URL/call" \
    -H "X-Agent-API-Key: sk_a2a_agent_b_dev" \
    -H "X-Request-ID: test-acl-$(date +%s)" \
    -H "X-Caller-Agent: unauthorized_agent" \
    -H "Content-Type: application/json" \
    -d '{
        "agent_type": "ragflow_agent",
        "action": "health_check",
        "params": {}
    }')
if echo "$ACL_RESPONSE" | grep -q "403\|Not allowed"; then
    echo -e "${GREEN}✓ ACL 正确拒绝了未授权的调用${NC}"
else
    echo -e "${YELLOW}⚠ ACL 响应: $ACL_RESPONSE${NC}"
fi
echo ""

# 测试总结
echo "=================================="
echo "测试完成"
echo "=================================="
echo ""
echo "注意事项:"
echo "1. 确保 config/agents.yaml 中的 API Key 配置正确"
echo "2. 确保 ACL 配置允许 agent_b 调用 ragflow_agent"
echo "3. 如需测试其他 action，请确保 RAGFlow 服务正常运行"
echo ""
echo "可用的 A2A Actions:"
echo "  - query_knowledge: 知识库查询"
echo "  - rag_chat: RAG 对话"
echo "  - semantic_search: 语义搜索"
echo "  - get_session_history: 获取会话历史"
echo "  - health_check: 健康检查"
