#!/bin/bash
# 重启 RAGFlow 以应用新的超时配置

echo "=================================================="
echo "重启 RAGFlow 服务"
echo "=================================================="

# 获取当前 PIDs
TASK_EXECUTOR_PID=$(ps aux | grep "task_executor.py" | grep -v grep | awk '{print $2}' | head -1)
RAGFLOW_SERVER_PID=$(ps aux | grep "ragflow_server.py" | grep -v grep | awk '{print $2}' | head -1)

# 停止服务
if [ -n "$TASK_EXECUTOR_PID" ]; then
    echo "停止 Task Executor (PID: $TASK_EXECUTOR_PID)..."
    kill $TASK_EXECUTOR_PID
    sleep 2
fi

if [ -n "$RAGFLOW_SERVER_PID" ]; then
    echo "停止 RAGFlow Server (PID: $RAGFLOW_SERVER_PID)..."
    kill $RAGFLOW_SERVER_PID
    sleep 2
fi

# 确保完全停止
pkill -f "task_executor.py" 2>/dev/null
pkill -f "ragflow_server.py" 2>/dev/null
sleep 1

echo ""
echo "服务已停止"
echo ""

# 进入项目目录
cd /home/xiaozhou/Projects/ragflow || exit 1

# 激活虚拟环境
if [ -d ".venv" ]; then
    echo "激活虚拟环境..."
    source .venv/bin/activate
fi

# 设置环境变量
export PYTHONPATH=$(pwd)

echo "=================================================="
echo "启动 RAGFlow (新超时配置: 1800秒)"
echo "=================================================="

# 启动 task executor
echo "启动 Task Executor..."
JEMALLOC_PATH=$(pkg-config --variable=libdir jemalloc 2>/dev/null)/libjemalloc.so
if [ -f "$JEMALLOC_PATH" ]; then
    LD_PRELOAD=$JEMALLOC_PATH python rag/svr/task_executor.py 0 &
else
    python rag/svr/task_executor.py 0 &
fi
NEW_TASK_EXECUTOR_PID=$!

# 等待一下
sleep 3

# 启动 ragflow server
echo "启动 RAGFlow Server..."
python api/ragflow_server.py &
NEW_RAGFLOW_SERVER_PID=$!

echo ""
echo "=================================================="
echo "✓ RAGFlow 已重启"
echo "=================================================="
echo "Task Executor PID: $NEW_TASK_EXECUTOR_PID"
echo "RAGFlow Server PID: $NEW_RAGFLOW_SERVER_PID"
echo ""
echo "超时配置: 1800秒 (30分钟)"
echo ""
echo "访问: http://127.0.0.1:9380"
echo ""
echo "查看日志:"
echo "  tail -f logs/ragflow_server.log"
echo ""
echo "停止服务:"
echo "  kill $NEW_TASK_EXECUTOR_PID $NEW_RAGFLOW_SERVER_PID"
echo "=================================================="





