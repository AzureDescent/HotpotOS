#!/usr/bin/env bash
# HotpotOS 全栈安全停止脚本（不发急停，不让机械臂进 ERROR）
# 默认停止：前端 Console、Task Manager、hotpotOS-backend（保留相机和检测节点以便快速重启）
# 加 --all 参数可连同检测节点和相机一起停止
set -e

PATTERN="hotpotos\.console|hotpotos\.real_task_manager|hotpotos_backend/server\.py|piper_x_bridge|control_node|move_group|closed_loop\.launch\.py"
if [ "${1:-}" = "--all" ]; then
  PATTERN="${PATTERN}|detector_node|detector\.launch\.py|camera_container|gemini_301_series"
fi

PIDS=$(ps -eo pid,args \
  | grep -E "$PATTERN" \
  | grep -v grep | grep -v "ps -eo" | grep -v "stop_all" \
  | awk -v self=$$ -v parent=$PPID '$1!=self && $1!=parent {print $1}' | tr '\n' ' ')

if [ -z "${PIDS// }" ]; then
  echo "没有需要停止的 HotpotOS 进程。"
  exit 0
fi

echo "正在优雅停止进程 (SIGTERM，不发急停): $PIDS"
kill -TERM $PIDS 2>/dev/null || true
sleep 1.5

REM=$(ps -eo pid,args \
  | grep -E "$PATTERN" \
  | grep -v grep | grep -v "ps -eo" | grep -v "stop_all" \
  | awk -v self=$$ -v parent=$PPID '$1!=self && $1!=parent {print $1}' | tr '\n' ' ')
if [ -n "${REM// }" ]; then
  echo "强制清理残留进程: $REM"
  kill -9 $REM 2>/dev/null || true
fi
echo "已安全停止。"
