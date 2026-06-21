#!/bin/bash
# 设置 RAGFlow 的超时时间

# 本地修改: 去硬编码。RAGFLOW_DIR 可用环境变量覆盖，默认指向 repo 内的 ragflow 目录。
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAGFLOW_DIR="${RAGFLOW_DIR:-$REPO_ROOT/ragflow}"

echo "=================================================="
echo "修改 RAGFlow LLM 超时配置"
echo "=================================================="
echo ""

# 方法1: 设置环境变量（推荐）
echo "方法1: 设置环境变量"
echo "--------------------------------------------------"
echo "将以下内容添加到你的 shell 配置文件 (~/.bashrc 或 ~/.zshrc):"
echo ""
echo "export LM_TIMEOUT_SECONDS=1800  # 从600秒增加到1800秒(30分钟)"
echo "export LLM_MAX_RETRIES=10        # 从5次增加到10次重试"
echo ""
echo "然后执行: source ~/.bashrc"
echo ""

# 方法2: 创建启动脚本
echo "方法2: 创建带环境变量的启动脚本"
echo "--------------------------------------------------"

cat > "$RAGFLOW_DIR/start_ragflow_extended_timeout.sh" << 'EOF'
#!/bin/bash

# 设置扩展的超时时间
export LM_TIMEOUT_SECONDS=1800  # 30分钟
export LLM_MAX_RETRIES=10       # 10次重试
export LLM_BASE_DELAY=5.0       # 重试延迟5秒

echo "=================================================="
echo "启动 RAGFlow (扩展超时配置)"
echo "=================================================="
echo "LM_TIMEOUT_SECONDS: $LM_TIMEOUT_SECONDS"
echo "LLM_MAX_RETRIES: $LLM_MAX_RETRIES"
echo "LLM_BASE_DELAY: $LLM_BASE_DELAY"
echo "=================================================="
echo ""

# 激活虚拟环境（如果有）
if [ -d ".venv" ]; then
    echo "激活 Python 虚拟环境..."
    source .venv/bin/activate
fi

# 设置 PYTHONPATH
export PYTHONPATH=$(pwd)

# 启动 task executor
echo "启动 Task Executor..."
JEMALLOC_PATH=$(pkg-config --variable=libdir jemalloc 2>/dev/null)/libjemalloc.so
if [ -f "$JEMALLOC_PATH" ]; then
    LD_PRELOAD=$JEMALLOC_PATH python rag/svr/task_executor.py 1 &
else
    python rag/svr/task_executor.py 1 &
fi
TASK_EXECUTOR_PID=$!

# 等待一下让 task executor 启动
sleep 3

# 启动 ragflow server
echo "启动 RAGFlow Server..."
python api/ragflow_server.py &
RAGFLOW_SERVER_PID=$!

echo ""
echo "=================================================="
echo "RAGFlow 已启动"
echo "Task Executor PID: $TASK_EXECUTOR_PID"
echo "RAGFlow Server PID: $RAGFLOW_SERVER_PID"
echo "=================================================="
echo ""
echo "访问: http://127.0.0.1:9380"
echo ""
echo "停止服务:"
echo "  kill $TASK_EXECUTOR_PID $RAGFLOW_SERVER_PID"
echo ""

# 等待进程
wait
EOF

chmod +x "$RAGFLOW_DIR/start_ragflow_extended_timeout.sh"

echo "✓ 已创建启动脚本: start_ragflow_extended_timeout.sh"
echo ""

# 方法3: 修改代码默认值
echo "方法3: 修改代码默认值（不推荐）"
echo "--------------------------------------------------"
echo "文件: rag/llm/chat_model.py"
echo "第74行: timeout = int(os.environ.get(\"LM_TIMEOUT_SECONDS\", 600))"
echo "修改为: timeout = int(os.environ.get(\"LM_TIMEOUT_SECONDS\", 1800))"
echo ""

# 提供快速命令
echo "=================================================="
echo "快速使用方法"
echo "=================================================="
echo ""
echo "选项1 - 临时设置（当前会话）:"
echo "  export LM_TIMEOUT_SECONDS=1800"
echo "  # 然后正常启动 RAGFlow"
echo ""
echo "选项2 - 使用新的启动脚本:"
echo "  cd \"\$RAGFLOW_DIR\"  # 默认: $RAGFLOW_DIR"
echo "  ./start_ragflow_extended_timeout.sh"
echo ""
echo "选项3 - 永久设置:"
echo "  echo 'export LM_TIMEOUT_SECONDS=1800' >> ~/.bashrc"
echo "  source ~/.bashrc"
echo "  # 然后正常启动 RAGFlow"
echo ""
echo "=================================================="






