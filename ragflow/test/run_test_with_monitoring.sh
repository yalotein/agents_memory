#!/bin/bash
# Run RAGFlow interface tests with continuous resource monitoring

set -e

# Activate conda environment
source /home/xiaozhou/Softwares/anaconda3/bin/activate ragflow

TEST_DIR="/home/xiaozhou/Projects/ragflow/test"
MONITOR_SCRIPT="$TEST_DIR/monitor_server.py"
METRICS_FILE="$TEST_DIR/server_metrics.jsonl"
MONITOR_PID_FILE="$TEST_DIR/.monitor.pid"

cd /home/xiaozhou/Projects/ragflow

# Clean up old files
echo "🧹 Cleaning up old test files..."
rm -f "$TEST_DIR"/*.log
rm -f "$TEST_DIR/test.md"
rm -f "$METRICS_FILE"
rm -f "$MONITOR_PID_FILE"

# Start monitoring in background
echo "📊 Starting resource monitor..."
python3 "$MONITOR_SCRIPT" --output "$METRICS_FILE" --verbose &
MONITOR_PID=$!
echo $MONITOR_PID > "$MONITOR_PID_FILE"
echo "   Monitor PID: $MONITOR_PID"

# Give monitor time to start
sleep 2

# Run tests
echo "🧪 Running pytest..."
echo "================================================"
python -u -m pytest test/test_interface_endpoints.py::test_interfaces_for_file \
    -v -s --capture=no --tb=short 2>&1 | tee /tmp/pytest_output.log

TEST_EXIT_CODE=$?

# Stop monitoring
echo ""
echo "================================================"
echo "🛑 Stopping resource monitor..."
if [ -f "$MONITOR_PID_FILE" ]; then
    kill $(cat "$MONITOR_PID_FILE") 2>/dev/null || true
    rm -f "$MONITOR_PID_FILE"
fi

# Wait a moment for monitor to flush
sleep 1

# Summary
echo ""
echo "✅ Test complete!"
echo "   Exit code: $TEST_EXIT_CODE"
echo "   Metrics file: $METRICS_FILE"
echo "   Test report: $TEST_DIR/test.md"
echo "   Logs: $TEST_DIR/*.log"

# Count metrics samples
if [ -f "$METRICS_FILE" ]; then
    SAMPLE_COUNT=$(wc -l < "$METRICS_FILE")
    echo "   Metrics samples: $SAMPLE_COUNT"
fi

exit $TEST_EXIT_CODE

