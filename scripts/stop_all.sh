#!/bin/bash
# 停止 start_all.sh 启动的 Agent。
#
# 默认只停止 start_all.sh 启动的 Agent 进程（pidfile 优先，命令行精确匹配兜底）。
# RAGFlow 后端 / MCP 服务不是本脚本启动的，默认不动；
# 只有显式传入 --with-ragflow 时才连同它们和 ragflow compose 一起停止。
#
# 使用方式:
#   bash scripts/stop_all.sh                 # 只停 Agent
#   bash scripts/stop_all.sh --with-ragflow  # 额外停 RAGFlow 后端 / MCP / compose

# 自动计算 repo 根目录，可用 RAGFLOW_DIR 环境变量覆盖
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAGFLOW_DIR="${RAGFLOW_DIR:-$REPO_ROOT/ragflow}"
AGENT_PID_FILE="${AGENT_PID_FILE:-/tmp/agents_memory_agent.pid}"

WITH_RAGFLOW=0
for arg in "$@"; do
    case "$arg" in
        --with-ragflow) WITH_RAGFLOW=1 ;;
        -h|--help)
            sed -n '2,10p' "$0"
            exit 0
            ;;
        *)
            echo "未知参数: $arg（支持 --with-ragflow / --help）" >&2
            exit 2
            ;;
    esac
done

AGENT_CMDLINE="python -m extensions.custom_services.langchain_agent"

stop_pidfile_agent() {
    [ -f "$AGENT_PID_FILE" ] || return 1
    local pid
    pid="$(cat "$AGENT_PID_FILE" 2>/dev/null)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        # 只杀命令行确实匹配 Agent 模块的进程，避免误伤
        # （大小写不敏感：macOS 上 framework Python 的 argv[0] 显示为 "Python"）
        if ps -p "$pid" -o command= 2>/dev/null | grep -qiF "$AGENT_CMDLINE"; then
            kill "$pid" 2>/dev/null
            echo "已停止 Agent (PID $pid)"
            rm -f "$AGENT_PID_FILE"
            return 0
        fi
    fi
    rm -f "$AGENT_PID_FILE"
    return 1
}

stop_matching_agent() {
    # 精确匹配模块路径（大小写不敏感，理由同上）；本脚本自身命令行不含该路径
    local pids
    pids="$(pgrep -if "$AGENT_CMDLINE" 2>/dev/null || true)"
    if [ -n "$pids" ]; then
        # shellcheck disable=SC2086
        kill $pids 2>/dev/null
        echo "已停止 Agent (PID $pids)"
        rm -f "$AGENT_PID_FILE"
        return 0
    fi
    return 1
}

echo "停止 Agent（start_all.sh 启动的进程）..."

if stop_pidfile_agent; then
    :
elif stop_matching_agent; then
    :
else
    echo "Agent 未运行"
fi

if [ "$WITH_RAGFLOW" -eq 1 ]; then
    echo "停止 RAGFlow 后端 / MCP 服务 / compose（--with-ragflow）..."
    pkill -f "ragflow_server.py" 2>/dev/null && echo "已停止 RAGFlow 后端" || echo "RAGFlow 后端未运行"
    pkill -f "mcp/server/server.py" 2>/dev/null && echo "已停止 MCP 服务" || echo "MCP 服务未运行"
    if [ -f "$RAGFLOW_DIR/docker/docker-compose-base.yml" ]; then
        (cd "$RAGFLOW_DIR" && docker compose -f docker/docker-compose-base.yml down)
    else
        echo "未找到 $RAGFLOW_DIR/docker/docker-compose-base.yml，跳过 compose down"
    fi
else
    echo "RAGFlow 后端 / MCP / compose 未启动于本脚本，保持运行（如需停止: $0 --with-ragflow）"
fi

echo "完成"
