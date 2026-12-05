#!/usr/bin/env bash
set -euo pipefail

BOARD_HOST="${BOARD_HOST:-sunrise@10.10.20.11}"
PORT="${CALIB_PORT:-8780}"
REMOTE_DIR="/tmp/hotpotos_calib"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ ! -f "$SCRIPT_DIR/target_spec.json" ]]; then
  python3 "$SCRIPT_DIR/display_target.py" --write-spec-only
fi

echo "Syncing calibration files to $BOARD_HOST:$REMOTE_DIR ..."
ssh "$BOARD_HOST" "mkdir -p '$REMOTE_DIR'"
scp -q \
  "$SCRIPT_DIR/tag_patterns.py" \
  "$SCRIPT_DIR/solver.py" \
  "$SCRIPT_DIR/board_calib.py" \
  "$SCRIPT_DIR/web_ui.html" \
  "$SCRIPT_DIR/target_spec.json" \
  "$BOARD_HOST:$REMOTE_DIR/"

echo "Starting board_calib.py on http://10.10.20.11:$PORT ..."
exec ssh -t "$BOARD_HOST" "bash -c 'source /opt/ros/humble/setup.bash && source ~/Workspace/HotPotter/ros2_ws/install/setup.bash && python3 $REMOTE_DIR/board_calib.py --spec $REMOTE_DIR/target_spec.json --port $PORT'"
