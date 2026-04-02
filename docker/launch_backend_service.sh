#!/bin/bash

echo "=========================================="
echo "[STEP 1] Script started: launch_backend_service.sh"
echo "=========================================="

# Exit immediately if a command exits with a non-zero status
set -e

# Function to load environment variables from .env file
load_env_file() {
    # Get the directory of the current script
    local script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    local env_file="$script_dir/.env"

    # Check if .env file exists
    if [ -f "$env_file" ]; then
        echo "Loading environment variables from: $env_file"
        # Source the .env file
        set -a
        source "$env_file" 
        set +a
    else
        echo "Warning: .env file not found at: $env_file"
    fi
}

# Load environment variables
load_env_file
echo "[STEP 2] Environment variables loaded"

# Unset HTTP proxies that might be set by Docker daemon
echo "[STEP 3] Setting network and proxy configuration..."
export http_proxy=""; export https_proxy=""; export no_proxy=""; export HTTP_PROXY=""; export HTTPS_PROXY=""; export NO_PROXY=""
export PYTHONPATH=$(pwd)
echo "[STEP 4] PYTHONPATH set to: $PYTHONPATH"

# Set service hostnames to localhost for local source code execution (方案A)
echo "[STEP 5] Configuring service hostnames and ports..."
# This avoids the need to modify /etc/hosts
if [[ -z "$MYSQL_HOST" ]]; then
  export MYSQL_HOST="localhost"
fi
if [[ -z "$ES_HOST" ]]; then
  export ES_HOST="localhost"
fi
if [[ -z "$MINIO_HOST" ]]; then
  export MINIO_HOST="localhost"
fi
if [[ -z "$REDIS_HOST" ]]; then
  export REDIS_HOST="localhost"
fi
if [[ -z "$INFINITY_HOST" ]]; then
  export INFINITY_HOST="localhost"
fi
# Also set ports for local execution (matching docker-compose-base.yml port mappings)
if [[ -z "$MYSQL_PORT" ]]; then
  export MYSQL_PORT="5455"  # Default port from docker-compose-base.yml
fi
if [[ -z "$ES_PORT" ]]; then
  export ES_PORT="1200"  # Default port from docker-compose-base.yml
fi
echo "[STEP 6] Service hosts configured: MYSQL=$MYSQL_HOST:$MYSQL_PORT, ES=$ES_HOST:$ES_PORT, REDIS=$REDIS_HOST"

echo "[STEP 7] Setting system library paths..."
# Check if virtual environment exists and has jemalloc
RAGFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_LOCAL_LIB="$RAGFLOW_DIR/.venv/local/lib"
VENV_PKG_CONFIG="$RAGFLOW_DIR/.venv/local/lib/pkgconfig"

# Set LD_LIBRARY_PATH to include virtual environment jemalloc if it exists
if [ -d "$VENV_LOCAL_LIB" ] && [ -f "$VENV_LOCAL_LIB/libjemalloc.so" ]; then
  export LD_LIBRARY_PATH="$VENV_LOCAL_LIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export PKG_CONFIG_PATH="$VENV_PKG_CONFIG${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
  echo "Found jemalloc in virtual environment: $VENV_LOCAL_LIB"
else
  export LD_LIBRARY_PATH=/usr/lib/x86_64-linux-gnu/${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
fi

# Try to find jemalloc using pkg-config
if JEMALLOC_PATH=$(pkg-config --variable=libdir jemalloc 2>/dev/null); then
  JEMALLOC_PATH="$JEMALLOC_PATH/libjemalloc.so"
  if [ -f "$JEMALLOC_PATH" ]; then
    echo "[STEP 8] JEMALLOC_PATH: $JEMALLOC_PATH"
  else
    JEMALLOC_PATH=""
    echo "[STEP 8] Warning: jemalloc library file not found, JEMALLOC_PATH will be empty"
  fi
else
  # Fallback: try to find jemalloc directly
  if [ -f "$VENV_LOCAL_LIB/libjemalloc.so" ]; then
    JEMALLOC_PATH="$VENV_LOCAL_LIB/libjemalloc.so"
    echo "[STEP 8] JEMALLOC_PATH: $JEMALLOC_PATH (found in virtual environment)"
  elif [ -f "/usr/lib/x86_64-linux-gnu/libjemalloc.so.2" ]; then
    JEMALLOC_PATH="/usr/lib/x86_64-linux-gnu/libjemalloc.so.2"
    echo "[STEP 8] JEMALLOC_PATH: $JEMALLOC_PATH (found in system)"
  else
    JEMALLOC_PATH=""
    echo "[STEP 8] Warning: jemalloc not found, JEMALLOC_PATH will be empty"
  fi
fi

PY=python3
echo "[STEP 9] Python interpreter: $PY"

# Set default number of workers if WS is not set or less than 1
echo "[STEP 10] Configuring worker settings..."
if [[ -z "$WS" || $WS -lt 1 ]]; then
  WS=1
fi

# Maximum number of retries for each task executor and server
MAX_RETRIES=5

# Flag to control termination
STOP=false

# Array to keep track of child PIDs
PIDS=()

# Set the path to the NLTK data directory
# Get the project root directory (parent of docker directory)
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export NLTK_DATA="$PROJECT_ROOT/nltk_data"
echo "[STEP 11] NLTK_DATA set to: $NLTK_DATA"

# Function to handle termination signals
echo "[STEP 12] Setting up signal handlers and cleanup functions..."
cleanup() {
  echo "Termination signal received. Shutting down..."
  STOP=true
  # Terminate all child processes
  for pid in "${PIDS[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      echo "Killing process $pid"
      kill "$pid"
    fi
  done
  exit 0
}

# Trap SIGINT and SIGTERM to invoke cleanup
trap cleanup SIGINT SIGTERM

# Function to execute task_executor with retry logic
task_exe(){
    local task_id=$1
    local retry_count=0
    echo "[DEBUG] task_exe() called for task_id=$task_id"
    while ! $STOP && [ $retry_count -lt $MAX_RETRIES ]; do
        echo "Starting task_executor.py for task $task_id (Attempt $((retry_count+1)))"
        echo "[DEBUG] About to execute: LD_PRELOAD=$JEMALLOC_PATH $PY rag/svr/task_executor.py $task_id"
        LD_PRELOAD=$JEMALLOC_PATH $PY rag/svr/task_executor.py "$task_id"
        EXIT_CODE=$?
        if [ $EXIT_CODE -eq 0 ]; then
            echo "task_executor.py for task $task_id exited successfully."
            break
        else
            echo "task_executor.py for task $task_id failed with exit code $EXIT_CODE. Retrying..." >&2
            retry_count=$((retry_count + 1))
            sleep 2
        fi
    done

    if [ $retry_count -ge $MAX_RETRIES ]; then
        echo "task_executor.py for task $task_id failed after $MAX_RETRIES attempts. Exiting..." >&2
        cleanup
    fi
}

# Function to execute ragflow_server with retry logic
run_server(){
    local retry_count=0
    echo "[DEBUG] run_server() called"
    while ! $STOP && [ $retry_count -lt $MAX_RETRIES ]; do
        echo "Starting ragflow_server.py (Attempt $((retry_count+1)))"
        echo "[DEBUG] About to execute: $PY api/ragflow_server.py"
        # Keep auth tokens stable across restarts (avoid "Signature ... does not match").
        # Must be >= 32 chars.
        # SECURITY: Hardcoded default removed. Set RAGFLOW_SECRET_KEY in .env or as environment variable.
        if [[ -z "$RAGFLOW_SECRET_KEY" ]]; then
            echo "Error: RAGFLOW_SECRET_KEY is not set. Please set it in .env or export RAGFLOW_SECRET_KEY." >&2
            echo "Generate a secure key with: openssl rand -hex 32" >&2
            exit 1
        fi
        export RAGFLOW_SECRET_KEY
        # Fix: PPTX parsing uses a .NET component (Aspose.Slides). On some Linux images
        # ICU is not installed, causing a hard abort:
        # "Couldn't find a valid ICU package installed... Set System.Globalization.Invariant to true"
        # Use invariant globalization as a safe fallback to avoid crashing the whole backend process.
        export DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
        $PY api/ragflow_server.py
        EXIT_CODE=$?
        if [ $EXIT_CODE -eq 0 ]; then
            echo "ragflow_server.py exited successfully."
            break
        else
            echo "ragflow_server.py failed with exit code $EXIT_CODE. Retrying..." >&2
            retry_count=$((retry_count + 1))
            sleep 2
        fi
    done

    if [ $retry_count -ge $MAX_RETRIES ]; then
        echo "ragflow_server.py failed after $MAX_RETRIES attempts. Exiting..." >&2
        cleanup
    fi
}

# Start task executors
echo "=========================================="
echo "[STEP 13] Starting task executors (WS=$WS)..."
echo "=========================================="
for ((i=0;i<WS;i++))
do
  echo "[STEP 13.$i] Starting task executor $i in background..."
  task_exe "$i" &
  PIDS+=($!)
  echo "[STEP 13.$i] Task executor $i started with PID: ${PIDS[-1]}"
done

# Start the main server
echo "=========================================="
echo "[STEP 14] Starting main server..."
echo "=========================================="
echo "[STEP 14] Starting ragflow_server in background..."
run_server &
PIDS+=($!)
echo "[STEP 14] Main server started with PID: ${PIDS[-1]}"
echo "[STEP 14] All PIDs: ${PIDS[@]}"

# Wait for all background processes to finish
echo "=========================================="
echo "[STEP 15] All services started. Waiting for processes..."
echo "=========================================="
wait
