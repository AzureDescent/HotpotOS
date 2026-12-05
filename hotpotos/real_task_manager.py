"""Real ROS 2 Task Manager connecting HotpotOS Web Console to hotpotter_detector & hotpotter_control.

Usage:
    source /opt/ros/humble/setup.bash
    source ~/Workspace/HotPotter/ros2_ws/install/setup.bash
    python3 -m hotpotos.real_task_manager --config config/planner_real.yaml --food-tag-id FOOD_TAG_ID
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import yaml

from hotpotos.global_planner import GlobalPlanner, PlannerConfig, Pose
from hotpotos.task_manager import TaskManager, default_state_db


def _load_config(path: Path) -> tuple[PlannerConfig, dict, list[int]]:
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
    return cfg, adapter_opts, raw.get("food_tag_ids", [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_cfg = Path(__file__).resolve().parent.parent / "config" / "planner_real.yaml"
    parser.add_argument("--config", type=Path, default=default_cfg, help="Planner YAML 配置文件")
    parser.add_argument("--food-tag-id", type=int, action="append", help="可重复传入已确认的食材标签")
    parser.add_argument("--state-db", type=Path, default=default_state_db(), help="SQLite 任务记录")
    parser.add_argument("--ack-recovery", action="store_true", help="现场确认恢复后重新接单")
    args = parser.parse_args()

    try:
        cfg, adapter_opts, configured_tags = _load_config(args.config)
    except (OSError, TypeError, ValueError, KeyError, yaml.YAMLError) as error:
        parser.error(f"无法加载 Planner 配置：{error}")
    tags = args.food_tag_id if args.food_tag_id is not None else configured_tags
    if not isinstance(tags, list) or not tags or any(type(tag) is not int or tag < 0 for tag in tags):
        parser.error("请在 YAML 中设置 food_tag_ids，或用 --food-tag-id 指定实际食材标签")
    if cfg.pot_tag_id in tags:
        parser.error("锅标签不能作为食材标签")

    try:
        from hotpotos.ros_adapters import RosControlAdapter, RosDetectorAdapter
        from hotpotos.ros_tasks import serve_task_manager
    except ImportError as error:
        parser.exit(1, f"请先加载 ROS 2 Humble 和 HotPotter 工作区：{error}\n")

    def create_manager(node, emit):
        detector = RosDetectorAdapter(node)
        control = RosControlAdapter(node, **adapter_opts)
        cli_tags = args.food_tag_id

        def reload_config():
            fresh_cfg, fresh_opts, fresh_tags = _load_config(args.config)
            control._gripper_open_m = fresh_opts["gripper_open_m"]
            control._gripper_closed_m = fresh_opts["gripper_closed_m"]
            control._gripper_effort = fresh_opts["gripper_effort"]
            control._default_settle_sec = fresh_opts["default_settle_sec"]
            eff_tags = cli_tags if cli_tags is not None else fresh_tags
            return fresh_cfg, eff_tags

        def run_hot_reload(food_tag_id, on_progress):
            try:
                fresh_cfg, _ = reload_config()
                node.get_logger().info(
                    f"已热重载配置 {args.config} | pot_tag={fresh_cfg.pot_tag_id} "
                    f"clearance={fresh_cfg.clearance_m}m speed={fresh_cfg.speed_ratio} "
                    f"release={fresh_cfg.tag_to_release.position_m}"
                )
            except Exception as exc:
                node.get_logger().warning(f"热重载配置失败，回退旧配置：{exc}")
                fresh_cfg = cfg
            planner = GlobalPlanner(
                fresh_cfg,
                detector,
                control,
                clock_sec=lambda: node.get_clock().now().nanoseconds * 1e-9,
            )
            return planner.run(food_tag_id, on_progress)

        manager = TaskManager(
            tags, run_hot_reload, emit, state_db=args.state_db, ack_recovery=args.ack_recovery
        )
        orig_submit = manager.submit

        def submit_hot_reload(payload):
            try:
                fresh_cfg, eff_tags = reload_config()
                if eff_tags and all(type(t) is int and t >= 0 and t != fresh_cfg.pot_tag_id for t in eff_tags):
                    with manager._lock:
                        manager._food_tag_ids = frozenset(eff_tags)
            except Exception as exc:
                node.get_logger().warning(f"接单前热重载 food_tag_ids 失败：{exc}")
            return orig_submit(payload)

        manager.submit = submit_hot_reload
        orig_close = manager.close

        def close_with_stop():
            try:
                control.stop(timeout_sec=1.5)
            except Exception:
                pass
            orig_close()

        manager.close = close_with_stop
        return manager

    try:
        serve_task_manager(create_manager, node_name="hotpotos_real_task_manager")
    except (OSError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"实机 Task Manager 启动失败：{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
