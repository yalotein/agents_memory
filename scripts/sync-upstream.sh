#!/usr/bin/env bash
set -e

# RAGFlow upstream 同步脚本
# 用途：同步官方 RAGFlow 最新代码到你的 fork

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
RAGFLOW_DIR="$PROJECT_ROOT/ragflow"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}RAGFlow Upstream 同步脚本${NC}"
echo -e "${BLUE}=================================${NC}"
echo ""

# 检查 ragflow 目录
if [ ! -d "$RAGFLOW_DIR" ]; then
    echo -e "${RED}错误：ragflow 目录不存在${NC}"
    exit 1
fi

cd "$RAGFLOW_DIR"

# 检查 remote 配置
echo -e "${YELLOW}检查 remote 配置...${NC}"
if ! git remote | grep -q "upstream"; then
    echo -e "${RED}错误：未配置 upstream remote${NC}"
    echo -e "${YELLOW}请运行：git remote add upstream https://github.com/infiniflow/ragflow.git${NC}"
    exit 1
fi

echo -e "${GREEN}Remote 配置：${NC}"
git remote -v
echo ""

# 获取当前版本
echo -e "${YELLOW}获取当前版本...${NC}"
CURRENT_TAG=$(git describe --tags --abbrev=0 2>/dev/null || echo "无标签")
echo -e "${GREEN}当前版本：${NC}$CURRENT_TAG"
echo ""

# Fetch upstream
echo -e "${YELLOW}Fetching upstream...${NC}"
git fetch upstream --tags
echo -e "${GREEN}✅ Fetch 完成${NC}"
echo ""

# 获取最新版本
echo -e "${YELLOW}检查最新版本...${NC}"
LATEST_TAG=$(git tag -l "v*" | sort -V | tail -1)
if [ -z "$LATEST_TAG" ]; then
    echo -e "${RED}错误：无法获取最新版本${NC}"
    exit 1
fi
echo -e "${GREEN}最新版本：${NC}$LATEST_TAG"
echo ""

# 检查是否需要更新
if [ "$CURRENT_TAG" = "$LATEST_TAG" ]; then
    echo -e "${GREEN}✅ 已经是最新版本${NC}"
    exit 0
fi

# 显示变更统计
echo -e "${YELLOW}变更统计：${NC}"
git log ${CURRENT_TAG}..${LATEST_TAG} --oneline | head -20
echo -e "${YELLOW}...${NC}"
COMMIT_COUNT=$(git rev-list --count ${CURRENT_TAG}..${LATEST_TAG})
echo -e "${BLUE}总共有 $COMMIT_COUNT 个 commits${NC}"
echo ""

# 显示文件变更
echo -e "${YELLOW}文件变更：${NC}"
git diff ${CURRENT_TAG}..${LATEST_TAG} --stat | tail -20
echo ""

# 创建合并分支
BRANCH_NAME="merge/upstream-${LATEST_TAG}"
echo -e "${YELLOW}创建合并分支：$BRANCH_NAME${NC}"
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
    echo -e "${YELLOW}分支已存在，删除旧分支...${NC}"
    git branch -D "$BRANCH_NAME"
fi
git checkout -b "$BRANCH_NAME"
echo -e "${GREEN}✅ 分支创建完成${NC}"
echo ""

# 合并 upstream
echo -e "${YELLOW}合并 upstream/main...${NC}"
if git merge upstream/main -m "Merge upstream/${LATEST_TAG} into ${BRANCH_NAME}"; then
    echo -e "${GREEN}✅ 合并成功，无冲突${NC}"
    CONFLICTS=0
else
    echo -e "${RED}⚠️ 合并产生冲突${NC}"
    CONFLICTS=1
fi

# 检查冲突文件
if [ $CONFLICTS -eq 1 ]; then
    echo ""
    echo -e "${RED}冲突文件：${NC}"
    git diff --name-only --diff-filter=U
    echo ""

    # 高风险文件检查
    echo -e "${YELLOW}高风险文件检查：${NC}"
    HIGH_RISK_FILES=(
        "docker/docker-compose.yml"
        "api/db/models.py"
        "rag/app/"
        "agent/component/"
        "conf/"
    )

    for file in "${HIGH_RISK_FILES[@]}"; do
        if git diff --name-only --diff-filter=U | grep -q "$file"; then
            echo -e "${RED}🔴 高风险冲突：$file${NC}"
        fi
    done
    echo ""

    echo -e "${YELLOW}下一步：${NC}"
    echo "1. 手动解决冲突"
    echo "2. 运行测试：bash $SCRIPT_DIR/test-upstream-merge.sh"
    echo "3. 生成变更日志：bash $SCRIPT_DIR/generate-merge-changelog.sh ${CURRENT_TAG} ${LATEST_TAG}"
    echo "4. 提交合并：git add . && git commit"
    echo "5. 合并到 main：git checkout main && git merge $BRANCH_NAME"
    echo ""
else
    echo ""
    echo -e "${GREEN}✅ 合并完成！${NC}"
    echo -e "${YELLOW}下一步：${NC}"
    echo "1. 运行测试：bash $SCRIPT_DIR/test-upstream-merge.sh"
    echo "2. 生成变更日志：bash $SCRIPT_DIR/generate-merge-changelog.sh ${CURRENT_TAG} ${LATEST_TAG}"
    echo "3. 如果测试通过，合并到 main："
    echo "   git checkout main"
    echo "   git merge $BRANCH_NAME"
    echo "   git push origin main"
    echo ""
fi

echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}同步脚本执行完成${NC}"
echo -e "${BLUE}=================================${NC}"
