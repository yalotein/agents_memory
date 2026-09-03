#!/usr/bin/env bash
# One-take UI demo recording: ffmpeg captures the dedicated Xvfb display :77
# continuously while scripts/record_hybrid.py drives a headed Chrome on it.
set -euo pipefail

REPO=/home/xiaozhou/Projects/agents_memory
OUT=$REPO/docs/assets/demo-video
WORK=/tmp/onedemo
DISP=:77
SCREEN=1600x900

rm -rf "$WORK"; mkdir -p "$WORK" "$OUT"

cleanup() {
  [ -n "${PY_PID:-}" ] && kill "$PY_PID" 2>/dev/null || true
  [ -n "${FFMPEG_PID:-}" ] && kill "$FFMPEG_PID" 2>/dev/null || true
}
trap cleanup EXIT

export DISPLAY=$DISP

# capture first so the whole take is continuous
ffmpeg -y -loglevel error -f x11grab -framerate 30 -video_size $SCREEN -i $DISP \
  -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p "$WORK/raw.mp4" &
FFMPEG_PID=$!
sleep 1

python3 "$REPO/scripts/record_hybrid.py" &
PY_PID=$!
wait $PY_PID || true

sleep 1
kill -INT $FFMPEG_PID 2>/dev/null || true
sleep 2
echo "raw recording: $WORK/raw.mp4"
