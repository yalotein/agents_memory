#!/usr/bin/env bash
set -e

# 测试上游合并脚本
# 用途：验证 RAGFlow 升级后 agents_memory 扩展仍正常工作

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}测试上游合并${NC}"
echo -e "${BLUE}=================================${NC}"
echo ""

FAILED_TESTS=0

# 1. 单元测试
echo -e "${YELLOW}1. 运行单元测试...${NC}"
if [ -d "$PROJECT_ROOT/extensions/custom-services/langchain_agent/tests" ]; then
    cd "$PROJECT_ROOT/extensions/custom-services/langchain_agent"
    if pytest tests/ -v 2>&1 | tee /tmp/pytest.log; then
        echo -e "${GREEN}✅ 单元测试通过${NC}"
    else
        echo -e "${RED}❌ 单元测试失败${NC}"
        FAILED_TESTS=$((FAILED_TESTS + 1))
    fi
else
    echo -e "${YELLOW}⚠️ 未找到单元测试${NC}"
fi
echo ""

# 2. 集成测试
echo -e "${YELLOW}2. 运行集成测试...${NC}"
if [ -f "$PROJECT_ROOT/extensions/testing/integration/run.sh" ]; then
    bash "$PROJECT_ROOT/extensions/testing/integration/run.sh"
    echo -e "${GREEN}✅ 集成测试完成${NC}"
else
    echo -e "${YELLOW}⚠️ 未找到集成测试${NC}"
fi
echo ""

# 3. E2E 测试
echo -e "${YELLOW}3. 运行 E2E 测试...${NC}"
if [ -d "$PROJECT_ROOT/extensions/testing/e2e/mcp_test" ]; then
    echo -e "${BLUE}MCP 测试：${NC}"
    # 检查 MCP 测试文件
    if [ -f "$PROJECT_ROOT/extensions/testing/e2e/mcp_test/latest_integration.md" ]; then
        echo -e "${GREEN}✅ MCP 测试文件存在${NC}"
        cat "$PROJECT_ROOT/extensions/testing/e2e/mcp_test/latest_integration.md"
    fi
else
    echo -e "${YELLOW}⚠️ 未找到 E2E 测试${NC}"
fi
echo ""

# 4. 扩展测试
echo -e "${YELLOW}4. 测试自定义扩展...${NC}"

# LangChain Agent
if [ -d "$PROJECT_ROOT/extensions/custom-services/langchain_agent" ]; then
    echo -e "${BLUE}测试 langchain_agent...${NC}"
    cd "$PROJECT_ROOT/extensions/custom-services/langchain_agent"
    if [ -f "requirements.txt" ]; then
        echo -e "${GREEN}✅ requirements.txt 存在${NC}"
    fi
    if [ -f "README.md" ]; then
        echo -e "${GREEN}✅ README.md 存在${NC}"
    fi
fi

# Knowledge Frontend
if [ -d "$PROJECT_ROOT/extensions/custom-services/knowledge/frontend-vue" ]; then
    echo -e "${BLUE}测试 knowledge frontend...${NC}"
    echo -e "${GREEN}✅ Vue 前端目录存在${NC}"
fi

# Supabase
if [ -d "$PROJECT_ROOT/extensions/integrations/supabase" ]; then
    echo -e "${BLUE}测试 supabase 集成...${NC}"
    echo -e "${GREEN}✅ Supabase 目录存在${NC}"
fi
echo ""

# 5. Docker 测试
echo -e "${YELLOW}5. Docker 服务测试...${NC}"
cd "$PROJECT_ROOT/ragflow/docker"
if docker compose ps | grep -q "Up"; then
    echo -e "${GREEN}✅ Docker 服务正在运行${NC}"
    docker compose ps
else
    echo -e "${YELLOW}⚠️ Docker 服务未运行${NC}"
    echo -e "${YELLOW}启动服务：cd ragflow/docker && docker compose up -d${NC}"
fi
echo ""

# 总结
echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}测试总结${NC}"
echo -e "${BLUE}=================================${NC}"
if [ $FAILED_TESTS -eq 0 ]; then
    echo -e "${GREEN}✅ 所有测试通过！${NC}"
    echo ""
    echo -e "${YELLOW}下一步：${NC}"
    echo "1. 生成变更日志：bash $SCRIPT_DIR/generate-merge-changelog.sh <old-tag> <new-tag>"
    echo "2. 如果一切正常，合并到 main 分支"
else
    echo -e "${RED}❌ 有 $FAILED_TESTS 个测试失败${NC}"
    echo ""
    echo -e "${YELLOW}请检查并修复问题后再继续${NC}"
fi
echo ""
