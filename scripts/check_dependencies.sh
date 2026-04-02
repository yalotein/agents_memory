#!/bin/bash
# 依赖检查脚本 - 使用 grep 而不是 import-linter
# 因为项目不是单一 Python 包，import-linter 难以配置

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="$PROJECT_ROOT"

echo "=== RAGFlow Agent Dependency Boundary Check ==="
echo ""

# 检查反向依赖：下层模块不应该导入上层模块
echo "1. Checking deepdoc/ → api/ (should be 0):"
rg "^from api\.|^import api" deepdoc/ --type py -c 2>/dev/null || echo "0"

echo ""
echo "2. Checking rag/ → api/ (should be 0):"
rg "^from api\.|^import api" rag/ --type py -c 2>/dev/null || echo "0"

echo ""
echo "3. Checking agent/ → api/ (should be 0):"
rg "^from api\.|^import api" agent/ --type py -c 2>/dev/null || echo "0"

echo ""
echo "4. Checking deepdoc/ → rag/ (allowed - lower can import higher):"
rg "^from rag\.|^import rag" deepdoc/ --type py -c 2>/dev/null || echo "0"

echo ""
echo "=== Full detailed violations ==="
echo ""
echo "deepdoc/ importing api/:"
rg "^from api\." deepdoc/ --type py 2>/dev/null | head -5 || echo "(none)"
