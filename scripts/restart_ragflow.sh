#!/bin/bash
# Restart the native RAGFlow API and task executor with the current secrets.
#
# Re-renders ragflow/conf/local.service_conf.yaml (via scripts/secrets.sh),
# stops both processes, starts them again with nohup, then polls
# /v1/system/healthz until it answers 200 (max ~10 min). Prints OK or FAIL.
#
# Run it from a FILE, never as an inline `ssh host pkill -f ...`: the ssh
# remote shell's own command line contains the pattern, so pkill kills it.
# The [x] bracket patterns below cannot match this script or an ssh shell.
#
# Usage:  bash scripts/restart_ragflow.sh        (macOS or Linux)
#   RAGFLOW_PYTHON=/path/to/python   override the interpreter
#   WAIT_SECONDS=600                 health wait limit

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAGFLOW_DIR="$APP_DIR/ragflow"
LOG_DIR="${LOG_DIR:-/tmp}"
WAIT_SECONDS="${WAIT_SECONDS:-600}"
URL="http://127.0.0.1:9380/v1/system/healthz"

# Interpreter: the 'ragflow' conda env (CONDA_PREFIX, macOS root, Linux root).
PY="${RAGFLOW_PYTHON:-}"
if [ -z "$PY" ]; then
    for root in "${CONDA_PREFIX%/envs/*}" /Users/frankji/Softwares/Anaconda/arm64 "$HOME/Softwares/anaconda3"; do
        if [ -x "$root/envs/ragflow/bin/python" ]; then PY="$root/envs/ragflow/bin/python"; break; fi
    done
fi
if [ -z "$PY" ]; then echo "FAIL: no ragflow conda env python found (set RAGFLOW_PYTHON)"; exit 1; fi

cd "$APP_DIR" || exit 1
# shellcheck disable=SC1091
source scripts/secrets.sh

echo "stopping API and executor"
pkill -f "[r]agflow_server\.py"
pkill -f "[t]ask_executor\.py"
for _ in $(seq 1 30); do
    pgrep -f "[r]agflow_server\.py|[t]ask_executor\.py" >/dev/null || break
    sleep 1
done
pkill -9 -f "[r]agflow_server\.py|[t]ask_executor\.py" 2>/dev/null

cd "$RAGFLOW_DIR" || exit 1
export PYTHONPATH="$PWD" DB_TYPE=postgres DOC_ENGINE=elasticsearch STORAGE_IMPL=AWS_S3
export NLTK_DATA="$PWD/nltk_data" DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1

echo "starting with $PY"
nohup "$PY" api/ragflow_server.py >"$LOG_DIR/rf_api.out" 2>&1 </dev/null &
nohup "$PY" rag/svr/task_executor.py -i 0 >"$LOG_DIR/rf_exec.out" 2>&1 </dev/null &

deadline=$((SECONDS + WAIT_SECONDS))
while [ "$SECONDS" -lt "$deadline" ]; do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$URL")"
    if [ "$code" = "200" ] && pgrep -f "[t]ask_executor\.py" >/dev/null; then
        echo "OK healthz 200 ($(curl -s --max-time 5 "$URL"))"
        exit 0
    fi
    sleep 5
done
echo "FAIL: healthz not 200 within ${WAIT_SECONDS}s; see $LOG_DIR/rf_api.out and $LOG_DIR/rf_exec.out"
exit 1
