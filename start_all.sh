#!/usr/bin/env bash
# HotpotOS 全栈一键启动脚本（前后端合并版，零参数）
# 自动完成：
#   1. 加载 ROS 2 Humble 与 ros2_ws（若尚未编译则自动 colcon build）
#   2. 拉起 USB-CAN (can0/can1, 1 Mbps)
#   3. 启动 Gemini 305 相机（若未运行，默认手动曝光 60 / 增益 24）
#   4. 启动 AprilTag 检测节点（若未运行）
#   5. 优雅清理旧的机械臂控制 / 后端 / Task Manager / 前端进程（不发急停）
#   6. 依次拉起：hotpotOS-backend (:8770) -> real_task_manager -> HotpotOS 前端 (:8000)
set -e

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"

# 自动加载项目根目录 .env（例如 GLM_API_KEY，不提交进 Git）
if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

BACKEND_PORT="${BACKEND_PORT:-8770}"
CONSOLE_PORT="${CONSOLE_PORT:-8000}"
CAMERA_EXPOSURE="${CAMERA_EXPOSURE:-60}"
CAMERA_GAIN="${CAMERA_GAIN:-24}"

# 隔离本机 ROS 2 DDS 通信，防止局域网其他机器节点干扰 /control/* Action
export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}"

# 1. 加载 ROS 2 环境
if [ -f "/opt/ros/humble/setup.bash" ]; then
  # shellcheck disable=SC1091
  source /opt/ros/humble/setup.bash
else
  echo "[错误] 未找到 /opt/ros/humble/setup.bash，请在已安装 ROS 2 Humble 的环境中运行。"
  exit 1
fi

if [ -f "$ROOT/ros2_ws/install/setup.bash" ]; then
  # shellcheck disable=SC1091
  source "$ROOT/ros2_ws/install/setup.bash"
elif [ -f "$HOME/Workspace/HotPotter/ros2_ws/install/setup.bash" ]; then
  echo "[提示] 复用已有 ROS 2 工作区：$HOME/Workspace/HotPotter/ros2_ws/install/setup.bash"
  # shellcheck disable=SC1091
  source "$HOME/Workspace/HotPotter/ros2_ws/install/setup.bash"
else
  echo "[0/6] 首次运行，自动编译 ros2_ws..."
  (cd "$ROOT/ros2_ws" && colcon build --symlink-install)
  # shellcheck disable=SC1091
  source "$ROOT/ros2_ws/install/setup.bash"
fi

# 2. 拉起 USB-CAN
echo "[1/6] 检查并拉起 USB-CAN..."
if [ -x "$ROOT/tools/can_up.sh" ]; then
  sudo -n "$ROOT/tools/can_up.sh" >/dev/null 2>&1 || true
fi
for iface in can0 can1; do
  if [ -d "/sys/class/net/$iface" ]; then
    if ! ip link show "$iface" | grep -q "UP"; then
      sudo -n ip link set "$iface" type can bitrate 1000000 2>/dev/null || true
      sudo -n ip link set "$iface" txqueuelen 1000 2>/dev/null || true
      sudo -n ip link set "$iface" up 2>/dev/null || true
    fi
  fi
done

# 3. 启动相机（若未运行）
if ! pgrep -f "camera_container" >/dev/null 2>&1; then
  echo "[2/6] 启动 Gemini 305 相机（手动曝光=${CAMERA_EXPOSURE} / 增益=${CAMERA_GAIN}）..."
  nohup "$ROOT/scripts/start_camera.sh" "$CAMERA_EXPOSURE" "$CAMERA_GAIN" > "$LOG_DIR/camera.log" 2>&1 < /dev/null &
  sleep 4
else
  echo "[2/6] 相机已在运行，跳过重启。"
fi

# 4. 启动 AprilTag 检测节点（若未运行）
if ! pgrep -f "detector_node" >/dev/null 2>&1; then
  echo "[3/6] 启动 AprilTag 检测节点..."
  nohup ros2 launch hotpotter_detector detector.launch.py mode:=continuous confirm_frames:=1 > "$LOG_DIR/detector.log" 2>&1 < /dev/null &
  sleep 2
else
  echo "[3/6] 检测节点已在运行，跳过重启。"
fi

# 5. 优雅停止冲突的旧控制 / 后端 / 任务管理器 / 前端进程（不发急停，避免机械臂进 ERROR）
PIDS=$(ps -eo pid,args \
  | grep -E "piper_x_bridge|arm_node|calib_web|hotpotos_backend/server\.py|closed_loop\.launch\.py|move_group|control_node|hotpotos\.real_task_manager|hotpotos\.console" \
  | grep -v grep | grep -v "ps -eo" | grep -v "start_all" | grep -v "start_backend" \
  | awk -v self=$$ -v parent=$PPID '$1!=self && $1!=parent {print $1}' | tr '\n' ' ')
if [ -n "${PIDS// }" ]; then
  echo "[4/6] 优雅停止旧进程: $PIDS"
  kill -TERM $PIDS 2>/dev/null || true
  sleep 1.5
  REM=$(ps -eo pid,args \
    | grep -E "piper_x_bridge|arm_node|calib_web|hotpotos_backend/server\.py|closed_loop\.launch\.py|move_group|control_node|hotpotos\.real_task_manager|hotpotos\.console" \
    | grep -v grep | grep -v "ps -eo" | grep -v "start_all" | grep -v "start_backend" \
    | awk -v self=$$ -v parent=$PPID '$1!=self && $1!=parent {print $1}' | tr '\n' ' ')
  if [ -n "${REM// }" ]; then
    kill -9 $REM 2>/dev/null || true
  fi
fi

# 6. 启动 hotpotOS-backend (:8770)
echo "[5/6] 启动 hotpotOS-backend (:$BACKEND_PORT)..."
nohup python3 "$ROOT/hotpotos_backend/server.py" \
  --port "$BACKEND_PORT" \
  --handeye "$ROOT/calib/config/handeye.yaml" \
  --poses "$ROOT/config/saved_poses.json" \
  --hotpotos-yaml "$ROOT/config/planner_real.yaml" \
  > "$LOG_DIR/backend.log" 2>&1 < /dev/null &
sleep 2.5

# 7. 启动 HotpotOS real_task_manager 与前端 Console (:8000)
echo "[6/6] 启动 HotpotOS Task Manager 与点菜前端 (:$CONSOLE_PORT)..."
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
nohup python3 -m hotpotos.real_task_manager \
  --config "$ROOT/config/planner_real.yaml" \
  --pot-targets "$ROOT/config/pot_targets.json" \
  --ack-recovery \
  > "$LOG_DIR/task_manager.log" 2>&1 < /dev/null &
sleep 1.5

CONSOLE_ARGS=(--host 0.0.0.0 --port "$CONSOLE_PORT" --mode ros)
if [ -f "$ROOT/config/menu_real.json" ]; then
  CONSOLE_ARGS+=(--menu "$ROOT/config/menu_real.json")
else
  CONSOLE_ARGS+=(--food-tag-id 3 --food-name 肥牛卷 --cook-seconds 20)
fi
nohup python3 -m hotpotos.console "${CONSOLE_ARGS[@]}" \
  > "$LOG_DIR/console.log" 2>&1 < /dev/null &
sleep 1.5

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
IP="${IP:-127.0.0.1}"

echo "============================================================"
echo " HotpotOS 全栈启动完成！"
echo "  • 点菜前端 (Console)   : http://${IP}:${CONSOLE_PORT}"
echo "  • 机械臂调试后端 (Web) : http://${IP}:${BACKEND_PORT}"
echo "  • 日志目录             : ${LOG_DIR}/"
echo "    - backend.log / task_manager.log / console.log / camera.log / detector.log"
echo "  • 一键安全停止         : ./stop_all.sh  (全部含相机/检测: ./stop_all.sh --all)"
echo "============================================================"
