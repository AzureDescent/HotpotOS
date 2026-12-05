#!/usr/bin/env bash
set -euo pipefail

BOARD_HOST="${BOARD_HOST:-sunrise@10.10.20.11}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="$SCRIPT_DIR/output"
mkdir -p "$OUT_DIR"

LATEST_SESSION="$(ssh "$BOARD_HOST" "ls -1dt ~/Workspace/HotPotter/calib/screen_sessions/session_* 2>/dev/null | head -n 1" || true)"
if [[ -z "$LATEST_SESSION" ]]; then
  echo "No calibration session found on $BOARD_HOST" >&2
  exit 1
fi

echo "Pulling latest session: $LATEST_SESSION -> $OUT_DIR"
scp -q "$BOARD_HOST:$LATEST_SESSION/handeye.yaml" "$OUT_DIR/handeye.yaml" || true
scp -q "$BOARD_HOST:$LATEST_SESSION/solve_report.json" "$OUT_DIR/solve_report.json" || true
ls -la "$OUT_DIR"
