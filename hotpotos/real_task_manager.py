"""Real ROS 2 Task Manager connecting HotpotOS Web Console to hotpotter_detector & hotpotter_control.

Usage:
    source /opt/ros/humble/setup.bash
    source ~/Workspace/HotPotter/ros2_ws/install/setup.bash
    python3 -m hotpotos.real_task_manager --config config/planner_real.yaml
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from threading import Lock, Thread

import rclpy
import yaml
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from std_msgs.msg import String

from hotpotos.global_planner import GlobalPlanner, PlannerConfig, Pose
from hotpotos.ros_adapters import RosControlAdapter, RosDetectorAdapter
from hotpotos.ros_tasks import QOS
from hotpotos.task_protocol import FEEDBACK_TOPIC, SUBMIT_TOPIC, parse_request


def _load_config(path: Path) -> tuple[PlannerConfig, dict]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg = PlannerConfig(
        pot_tag_id=int(raw["pot_tag_id"]),
        pot_view_joints_rad=tuple(float(v) for v in raw["pot_view_joints_rad"]),
        food_view_joints_rad=tuple(float(v) for v in raw["food_view_joints_rad"]),
        tag_to_grasp=Pose(
            tuple(float(v) for v in raw["tag_to_grasp"]["position_m"]),
            tuple(float(v) for v in raw["tag_to_grasp"]["orientation_xyzw"]),
        ),
        tag_to_release=Pose(
            tuple(float(v) for v in raw["tag_to_release"]["position_m"]),
            tuple(float(v) for v in raw["tag_to_release"]["orientation_xyzw"]),
        ),
        clearance_m=float(raw["clearance_m"]),
        speed_ratio=float(raw.get("speed_ratio", 0.3)),
        motion_timeout_sec=float(raw.get("motion_timeout_sec", 20.0)),
        detect_timeout_sec=float(raw.get("detect_timeout_sec", 5.0)),
    )
    adapter_opts = {
        "gripper_open_m": float(raw.get("gripper_open_m", 0.075)),
        "gripper_closed_m": float(raw.get("gripper_closed_m", 0.010)),
        "gripper_effort": float(raw.get("gripper_effort", 0.6)),
        "default_settle_sec": float(raw.get("default_settle_sec", 0.8)),
    }
    return cfg, adapter_opts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_cfg = Path(__file__).resolve().parent.parent / "config" / "planner_real.yaml"
    parser.add_argument("--config", type=Path, default=default_cfg, help="Planner YAML 配置文件")
    args = parser.parse_args()

    cfg, adapter_opts = _load_config(args.config)

    rclpy.init()
    node = rclpy.create_node("hotpotos_real_task_manager")
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)

    detector = RosDetectorAdapter(node)
    control = RosControlAdapter(node, **adapter_opts)
    planner = GlobalPlanner(
        cfg,
        detector,
        control,
        clock_sec=lambda: node.get_clock().now().nanoseconds * 1e-9,
    )

    pub = node.create_publisher(String, FEEDBACK_TOPIC, QOS)
    busy_lock = Lock()
    active_task = {"id": None}

    def emit(payload: dict) -> None:
        if rclpy.ok():
            pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))

    def run_task(task_id: str, food_tag_id: int) -> None:
        try:
            emit({"task_id": task_id, "food_tag_id": food_tag_id, "status": "accepted"})
            terminal = planner.run(
                food_tag_id,
                lambda p: emit({"task_id": task_id, "food_tag_id": food_tag_id, **p}),
            )
            emit({"task_id": task_id, "food_tag_id": food_tag_id, **terminal})
        finally:
            with busy_lock:
                active_task["id"] = None

    def on_submit(msg: String) -> None:
        try:
            req = parse_request(json.loads(msg.data))
        except (ValueError, RecursionError) as exc:
            node.get_logger().warning(f"忽略非法任务请求：{exc}")
            return
        task_id = req["task_id"]
        food_tag_id = req["food_tag_id"]
        with busy_lock:
            if active_task["id"] is not None:
                emit({
                    "task_id": task_id,
                    "food_tag_id": food_tag_id,
                    "status": "rejected",
                    "error_code": "BUSY",
                    "message": f"当前正执行任务 {active_task['id']}",
                })
                return
            active_task["id"] = task_id
        Thread(target=run_task, args=(task_id, food_tag_id), daemon=True).start()

    node.create_subscription(String, SUBMIT_TOPIC, on_submit, QOS)
    node.get_logger().info(f"HotpotOS 实机 Task Manager 就绪（config={args.config}）")

    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
