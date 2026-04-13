#!/usr/bin/env bash
set -e

# 生成变更日志脚本
# 用途：比较两个 RAGFlow 版本之间的差异，生成变更日志

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
RAGFLOW_DIR="$PROJECT_ROOT/ragflow"
DOCS_DIR="$PROJECT_ROOT/docs"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 检查参数
if [ $# -ne 2 ]; then
    echo -e "${RED}用法：$0 <old-tag> <new-tag>${NC}"
    echo -e "${YELLOW}示例：$0 v0.14.0 v0.15.0${NC}"
    exit 1
fi

OLD_TAG=$1
NEW_TAG=$2
TIMESTAMP=$(date +%Y%m%d)
CHANGELOG_FILE="$DOCS_DIR/MERGE_LOG_${TIMESTAMP}.md"

echo -e "${BLUE}=================================${NC}"
echo -e "${BLUE}生成 RAGFlow 合并变更日志${NC}"
echo -e "${BLUE}=================================${NC}"
echo ""

echo -e "${YELLOW}从：${NC}$OLD_TAG"
echo -e "${YELLOW}到：${NC}$NEW_TAG"
echo -e "${YELLOW}日期：${NC}$(date '+%Y-%m-%d')"
echo ""

cd "$RAGFLOW_DIR"

# 创建变更日志
cat > "$CHANGELOG_FILE" << EOF
# RAGFlow 升级变更日志

## 基本信息

- **升级版本：** $OLD_TAG → $NEW_TAG
- **升级日期：** $(date '+%Y-%m-%d')
- **合并分支：** merge/upstream-${NEW_TAG}

---

## 变更摘要

### Commit 统计

\`\`\`
EOF

# 获取 commit 统计
git log ${OLD_TAG}..${NEW_TAG} --oneline --no-merges | wc -l | xargs echo "总 Commits：" >> "$CHANGELOG_FILE"

echo "" >> "$CHANGELOG_FILE"
echo "\`\`\`" >> "$CHANGELOG_FILE"
echo "" >> "$CHANGELOG_FILE"

### 变更详情

\`\`\`
EOF

git log ${OLD_TAG}..${NEW_TAG} --oneline --no-merges >> "$CHANGELOG_FILE"

echo "" >> "$CHANGELOG_FILE"
echo "\`\`\`" >> "$CHANGELOG_FILE"
echo "" >> "$CHANGELOG_FILE"

---

## 文件变更统计

\`\`\`
EOF

git diff ${OLD_TAG}..${NEW_TAG} --stat >> "$CHANGELOG_FILE"

echo "" >> "$CHANGELOG_FILE"
echo "\`\`\`" >> "$CHANGELOG_FILE"
echo "" >> "$CHANGELOG_FILE"

---

## 高风险文件检查

EOF

# 检查高风险文件
HIGH_RISK_FILES=(
    "docker/docker-compose.yml"
    "api/db/models.py"
    "rag/app/"
    "agent/component/"
    "conf/"
)

HAS_HIGH_RISK=0
for file in "${HIGH_RISK_FILES[@]}"; do
    if git diff ${OLD_TAG}..${NEW_TAG} --name-only | grep -q "$file"; then
        if [ $HAS_HIGH_RISK -eq 0 ]; then
            echo "以下高风险文件有变更：" >> "$CHANGELOG_FILE"
            HAS_HIGH_RISK=1
        fi
        echo "- 🔴 **$file**" >> "$CHANGELOG_FILE"
    fi
done

if [ $HAS_HIGH_RISK -eq 0 ]; then
    echo "✅ 无高风险文件变更" >> "$CHANGELOG_FILE"
fi

echo "" >> "$CHANGELOG_FILE"
echo "" >> "$CHANGELOG_FILE"

---

## agents_memory 自定义扩展状态

以下扩展需要验证兼容性：

- ✅ **langchain_agent** - LangChain Agent 包装
- ✅ **knowledge** - 知识库 + Vue 前端
- ✅ **supabase** - Supabase 集成

---

## 测试结果

运行测试：\`\`\`bash
bash $SCRIPT_DIR/test-upstream-merge.sh
\`\`\`

**测试状态：** ⏳ 待测试

---

## 部署建议

1. **前置检查**
   - [ ] 备份当前数据库
   - [ ] 备份配置文件
   - [ ] 检查磁盘空间

2. **部署步骤**
   - [ ] 在测试环境验证
   - [ ] 运行完整测试套件
   - [ ] 部署到生产环境
   - [ ] 验证关键功能

3. **回滚准备**
   - [ ] 保留当前版本的 Docker 镜像
   - [ ] 准备回滚脚本
   - [ ] 记录回滚步骤

---

## 回滚策略

如果升级失败，执行以下步骤：

\`\`\`bash
# 方案 1：回滚到升级前
cd ragflow
git reflog
git reset --hard <升级前的commit-hash>

# 方案 2：使用分支隔离
git branch -D merge/upstream-${NEW_TAG}
git checkout main
\`\`\`

---

## 相关文档

- [升级指南](UPGRADE_GUIDE.md)
- [高风险文件列表](UPGRADE_GUIDE.md#高风险文件列表)
- [RAGFlow 官方 Release Notes](https://github.com/infiniflow/ragflow/releases/tag/${NEW_TAG})

---

**生成时间：** $(date '+%Y-%m-%d %H:%M:%S')
**生成人：** Claude Code
EOF

echo -e "${GREEN}✅ 变更日志已生成${NC}"
echo -e "${YELLOW}文件路径：${NC}$CHANGELOG_FILE"
echo ""

# 显示变更日志摘要
echo -e "${BLUE}变更摘要：${NC}"
git log ${OLD_TAG}..${NEW_TAG} --oneline --no-merges | head -10
echo -e "${YELLOW}...${NC}"
COMMIT_COUNT=$(git rev-list --count ${OLD_TAG}..${NEW_TAG})
echo -e "${BLUE}总共有 $COMMIT_COUNT 个 commits${NC}"
echo ""

# 显示文件变更
echo -e "${BLUE}文件变更（前 20 行）：${NC}"
git diff ${OLD_TAG}..${NEW_TAG} --stat | head -20
echo ""

echo -e "${GREEN}✅ 变更日志生成完成！${NC}"
echo -e "${YELLOW}查看完整日志：${NC}cat $CHANGELOG_FILE"
echo ""
