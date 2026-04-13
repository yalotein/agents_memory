#!/usr/bin/env bash
set -e

# agents_memory 开发环境设置脚本
# 用途：初始化开发环境，安装依赖，配置服务

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}agents_memory 开发环境设置${NC}"
echo -e "${BLUE}=================================${NC}"
echo ""

# 检查前置要求
echo -e "${YELLOW}检查前置要求...${NC}"

# 检查 Docker
if ! command -v docker &> /dev/null; then
    echo -e "${RED}错误：Docker 未安装${NC}"
    echo "请访问 https://docs.docker.com/get-docker/ 安装 Docker"
    exit 1
fi
DOCKER_VERSION=$(docker --version | awk '{print $3}' | sed 's/,//')
echo -e "${GREEN}✅ Docker 已安装: ${DOCKER_VERSION}${NC}"

# 检查 Docker Compose
if ! command -v docker compose &> /dev/null; then
    echo -e "${RED}错误：Docker Compose 未安装${NC}"
    echo "请访问 https://docs.docker.com/compose/install/ 安装 Docker Compose"
    exit 1
fi
COMPOSE_VERSION=$(docker compose version --short)
echo -e "${GREEN}✅ Docker Compose 已安装: ${COMPOSE_VERSION}${NC}"

# 检查 Python
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}错误：Python 3 未安装${NC}"
    echo "请访问 https://www.python.org/downloads/ 安装 Python 3.10+"
    exit 1
fi
PYTHON_VERSION=$(python3 --version | awk '{print $2}')
echo -e "${GREEN}✅ Python 已安装: ${PYTHON_VERSION}${NC}"

# 检查 Node.js
if ! command -v node &> /dev/null; then
    echo -e "${RED}错误：Node.js 未安装${NC}"
    echo "请访问 https://nodejs.org/ 安装 Node.js 18+"
    exit 1
fi
NODE_VERSION=$(node --version)
echo -e "${GREEN}✅ Node.js 已安装: ${NODE_VERSION}${NC}"

echo ""

# 配置 Git Remote
echo -e "${YELLOW}配置 Git Remote...${NC}"
cd "$PROJECT_ROOT/ragflow"

if git remote | grep -q "upstream"; then
    echo -e "${GREEN}✅ upstream remote 已配置${NC}"
else
    echo "添加 upstream remote..."
    git remote add upstream https://github.com/infiniflow/ragflow.git
    echo -e "${GREEN}✅ upstream remote 已添加${NC}"
fi

echo ""
git remote -v
echo ""

# 安装 Python 依赖
echo -e "${YELLOW}安装 Python 依赖...${NC}"
cd "$PROJECT_ROOT/extensions/custom-services/langchain_agent"

if [ -f "requirements.txt" ]; then
    echo "安装 langchain_agent 依赖..."
    pip install -q -r requirements.txt
    echo -e "${GREEN}✅ langchain_agent 依赖已安装${NC}"
fi

# 安装测试依赖
echo ""
echo "安装测试依赖..."
cd "$PROJECT_ROOT"
pip install -q pytest pytest-cov pytest-asyncio playwright
echo -e "${GREEN}✅ 测试依赖已安装${NC}"

# 安装 Playwright 浏览器
echo ""
echo "安装 Playwright 浏览器..."
playwright install chromium
echo -e "${GREEN}✅ Playwright 浏览器已安装${NC}"

# 安装 Node.js 依赖
echo ""
echo -e "${YELLOW}安装 Node.js 依赖...${NC}"
cd "$PROJECT_ROOT/extensions/custom-services/knowledge/frontend-vue"

if [ -f "package.json" ]; then
    echo "安装 knowledge frontend 依赖..."
    if command -v pnpm &> /dev/null; then
        pnpm install --silent
    else
        npm install --silent
    fi
    echo -e "${GREEN}✅ knowledge frontend 依赖已安装${NC}"
fi

echo ""

# 配置环境变量
echo -e "${YELLOW}配置环境变量...${NC}"
cd "$PROJECT_ROOT/ragflow"

if [ ! -f ".env" ]; then
    echo "创建 .env 文件..."
    cat > .env << 'EOF'
# RAGFlow API
RAGFLOW_API_URL=http://localhost:80
RAGFLOW_API_KEY=

# Database
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/ragflow

# Supabase
SUPABASE_URL=
SUPABASE_KEY=

# LangChain Agent
LANGCHAIN_API_KEY=
LANGCHAIN_TRACING_V2=true
EOF
    echo -e "${GREEN}✅ .env 文件已创建${NC}"
else
    echo -e "${GREEN}✅ .env 文件已存在${NC}"
fi

echo ""

# 初始化数据库
echo -e "${YELLOW}初始化数据库...${NC}"
cd "$PROJECT_ROOT/ragflow/docker"

if docker compose ps | grep -q "postgres.*Up"; then
    echo -e "${GREEN}✅ 数据库已运行${NC}"
else
    echo "启动数据库..."
    docker compose up -d postgres
    echo "等待数据库启动..."
    sleep 5
    echo -e "${GREEN}✅ 数据库已启动${NC}"
fi

echo ""

# 运行数据库迁移
echo -e "${YELLOW}运行数据库迁移...${NC}"
cd "$PROJECT_ROOT/ragflow"
if command -v alembic &> /dev/null; then
    alembic upgrade head
    echo -e "${GREEN}✅ 数据库迁移完成${NC}"
else
    echo -e "${YELLOW}⚠️ Alembic 未安装，跳过迁移${NC}"
fi

echo ""

# 创建必要的目录
echo -e "${YELLOW}创建必要的目录...${NC}"
mkdir -p logs
mkdir -p data/uploads
mkdir -p data/cache
echo -e "${GREEN}✅ 目录已创建${NC}"

echo ""

# 设置权限
echo -e "${YELLOW}设置权限...${NC}"
chmod -R 755 logs
chmod -R 755 data
echo -e "${GREEN}✅ 权限已设置${NC}"

echo ""

# 验证安装
echo -e "${YELLOW}验证安装...${NC}"

# 检查 Python 包
echo "检查 Python 包..."
python3 -c "import langchain; print('✅ LangChain 已安装')"
python3 -c "import pytest; print('✅ Pytest 已安装')"

# 检查 Node.js 包
if [ -d "$PROJECT_ROOT/extensions/custom-services/knowledge/frontend-vue/node_modules" ]; then
    echo "✅ Node.js 依赖已安装"
fi

echo ""

# 显示开发命令
echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}开发环境设置完成！${NC}"
echo -e "${BLUE}=================================${NC}"
echo ""

echo -e "${GREEN}下一步操作：${NC}"
echo ""
echo "1. 启动 RAGFlow 服务："
echo "   cd $PROJECT_ROOT/ragflow/docker"
echo "   docker compose up -d"
echo ""
echo "2. 启动自定义扩展："
echo "   cd $PROJECT_ROOT/extensions/custom-services"
echo "   docker compose up -d"
echo ""
echo "3. 运行测试："
echo "   cd $PROJECT_ROOT"
echo "   pytest extensions/testing/ -v"
echo ""
echo "4. 查看文档："
echo "   cat $PROJECT_ROOT/README.md"
echo ""

echo -e "${GREEN}🎉 开发环境已准备就绪！${NC}"
