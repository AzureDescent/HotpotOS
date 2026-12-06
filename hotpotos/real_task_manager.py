"""Real ROS 2 Task Manager connecting HotpotOS Web Console to hotpotter_detector & hotpotter_control.

Usage:
    source /opt/ros/humble/setup.bash
    source ~/Workspace/HotPotter/ros2_ws/install/setup.bash
    python3 -m hotpotos.real_task_manager --config config/planner_real.yaml --food-tag-id FOOD_TAG_ID
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
from pathlib import Path

import yaml

from hotpotos.global_planner import GlobalPlanner, PlannerConfig, PlannerError, Pose, compose_poses
from hotpotos.task_manager import TaskManager, default_state_db


class PotSlotScheduler:
    """维护多个测绘锅位的占用状态与优先级表：下锅按优先级表顺序选第一个空闲锅位，取出后自动释放。"""

    def __init__(self, targets_path: Path, state_path: Path) -> None:
        self.targets_path = targets_path
        self.state_path = state_path

    def _load_targets(self) -> dict[str, dict]:
        if not self.targets_path.is_file():
            return {}
        try:
            raw = json.loads(self.targets_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _load_state(self) -> dict:
        if not self.state_path.is_file():
            return {"occupied": {}, "priority": [], "forced_slot_id": ""}
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return {"occupied": {}, "priority": [], "forced_slot_id": ""}
            occ = raw.get("occupied", {})
            prio = raw.get("priority", [])
            return {
                "occupied": {str(k): int(v) for k, v in occ.items()} if isinstance(occ, dict) else {},
                "priority": [str(x) for x in prio] if isinstance(prio, list) else [],
                "forced_slot_id": str(raw.get("forced_slot_id", "") or "").strip(),
            }
        except Exception:
            return {"occupied": {}, "priority": [], "forced_slot_id": ""}

    def _save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def _ordered_slots(self, targets: dict[str, dict], priority: list[str]) -> list[str]:
        ordered = [s for s in priority if s in targets]
        for s in targets.keys():
            if s not in ordered:
                ordered.append(s)
        return ordered

    def _build_release_pose(self, pot_pose_base: Pose, item: dict) -> Pose:
        pos = [float(v) for v in item["position_m"][:3]]
        rel = Pose(
            (pos[0], pos[1], pos[2]),
            tuple(float(v) for v in item["orientation_xyzw"]),
        )
        tag_off = item.get("tag_offset_m") or [0.0, 0.0, 0.0]
        if isinstance(tag_off, list) and len(tag_off) == 3 and any(abs(float(v)) > 1e-6 for v in tag_off):
            # 在放置目标 AprilTag 自身坐标系下右乘偏置（平放滤网 tag 的 +Z 竖直朝上，XY 为水平方向）
            rel = compose_poses(rel, Pose((float(tag_off[0]), float(tag_off[1]), float(tag_off[2])), (0.0, 0.0, 0.0, 1.0)))
        z_off = float(item.get("z_offset_m", 0.0))
        release = compose_poses(pot_pose_base, rel)
        if abs(z_off) > 1e-6:
            # z_offset_m 沿世界竖直 +Z 叠加，避免被锅 tag 倾角带偏
            x, y, z = release.position_m
            release = Pose((x, y, z + z_off), release.orientation_xyzw)
        return release

    def select_next_free(self, pot_pose_base: Pose, pot_tag_id: int, fallback_rel: Pose) -> tuple[str | None, Pose]:
        targets = self._load_targets()
        if not targets:
            return None, compose_poses(pot_pose_base, fallback_rel)
        state = self._load_state()
        occupied = {k: v for k, v in state["occupied"].items() if k in targets}
        forced = state.get("forced_slot_id", "")
        if forced and forced in targets:
            # 消费一次手动指定的锅位，确保导航与占用严格对应同一 ID
            state["forced_slot_id"] = ""
            state["occupied"] = occupied
            self._save_state(state)
            return forced, self._build_release_pose(pot_pose_base, targets[forced])

        ordered = self._ordered_slots(targets, state["priority"])
        for slot_id in ordered:
            if slot_id in occupied:
                continue
            item = targets[slot_id]
            if int(item.get("pot_tag_id", pot_tag_id)) != int(pot_tag_id):
                continue
            return slot_id, self._build_release_pose(pot_pose_base, item)
        raise PlannerError("NO_FREE_POT_SLOT", "优先级表中所有测绘锅位均已被占用，请先取出菜品或清空占用")

    def mark_occupied(self, slot_id: str | None, food_tag_id: int) -> None:
        if not slot_id:
            return
        state = self._load_state()
        state["occupied"][str(slot_id)] = int(food_tag_id)
        self._save_state(state)

    def mark_free_by_food(self, food_tag_id: int) -> list[str]:
        state = self._load_state()
        occ = state["occupied"]
        freed = [k for k, v in occ.items() if int(v) == int(food_tag_id)]
        if freed:
            for k in freed:
                del occ[k]
            self._save_state(state)
        return freed


def _load_config(path: Path) -> tuple[PlannerConfig, dict, list[int]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    serve_raw = raw.get("serve_pose_joints_rad")
    serve_joints = tuple(float(v) for v in serve_raw) if isinstance(serve_raw, list) and len(serve_raw) == 6 else None
    serve_wps_raw = raw.get("serve_waypoints_joints_rad")
    serve_wps: list[tuple[float, float, float, float, float, float]] = []
    if isinstance(serve_wps_raw, list):
        for wp in serve_wps_raw:
            if isinstance(wp, list) and len(wp) == 6:
                serve_wps.append(tuple(float(v) for v in wp))
    ret_views: list[tuple[float, float, float, float, float, float]] = []
    for key in ("retrieve_view_1_joints_rad", "retrieve_view_2_joints_rad"):
        vr = raw.get(key)
        if isinstance(vr, list) and len(vr) == 6:
            ret_views.append(tuple(float(v) for v in vr))
    stor_view_raw = raw.get("storage_view_joints_rad")
    stor_view = tuple(float(v) for v in stor_view_raw) if isinstance(stor_view_raw, list) and len(stor_view_raw) == 6 else None
    stor_rel_raw = raw.get("storage_tag_to_release")
    stor_rel = (
        Pose(
            tuple(float(v) for v in stor_rel_raw["position_m"]),
            tuple(float(v) for v in stor_rel_raw["orientation_xyzw"]),
        )
        if isinstance(stor_rel_raw, dict)
        and isinstance(stor_rel_raw.get("position_m"), list)
        and len(stor_rel_raw["position_m"]) == 3
        and isinstance(stor_rel_raw.get("orientation_xyzw"), list)
        and len(stor_rel_raw["orientation_xyzw"]) == 4
        else None
    )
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
        serve_pose_joints_rad=serve_joints,
        serve_waypoints_joints_rad=tuple(serve_wps),
        retrieve_lift_m=float(raw.get("retrieve_lift_m", 0.09)),
        retrieve_view_joints_rad=tuple(ret_views),
        drip_pause_sec=float(raw.get("drip_pause_sec", 0.0)),
        storage_tag_id=int(raw.get("storage_tag_id", 0)),
        storage_view_joints_rad=stor_view,
        storage_tag_to_release=stor_rel,
        storage_above_z_m=float(raw.get("storage_above_z_m", 0.09)),
    )
    adapter_opts = {
        "gripper_open_m": float(raw.get("gripper_open_m", 0.075)),
        "gripper_closed_m": float(raw.get("gripper_closed_m", 0.010)),
        "gripper_effort": float(raw.get("gripper_effort", 0.6)),
        "default_settle_sec": float(raw.get("default_settle_sec", 0.20)),
    }
    return cfg, adapter_opts, raw.get("food_tag_ids", [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_cfg = Path(__file__).resolve().parent.parent / "config" / "planner_real.yaml"
    parser.add_argument("--config", type=Path, default=default_cfg, help="Planner YAML 配置文件")
    parser.add_argument("--food-tag-id", type=int, action="append", help="可重复传入已确认的食材标签")
    parser.add_argument("--state-db", type=Path, default=default_state_db(), help="SQLite 任务记录")
    parser.add_argument("--ack-recovery", action="store_true", help="现场确认恢复后重新接单")
    default_pot_targets = Path(__file__).resolve().parent.parent / "config" / "pot_targets.json"
    if not default_pot_targets.is_file():
        legacy = Path.home() / "Workspace" / "HotPotter" / "config" / "pot_targets.json"
        if legacy.is_file():
            default_pot_targets = legacy
    parser.add_argument(
        "--pot-targets",
        type=Path,
        default=default_pot_targets,
        help="测绘锅位 JSON 文件（多锅位调度）",
    )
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
        slot_scheduler = PotSlotScheduler(args.pot_targets, args.pot_targets.parent / "pot_slots_state.json")

        def reload_config():
            fresh_cfg, fresh_opts, fresh_tags = _load_config(args.config)
            control._gripper_open_m = fresh_opts["gripper_open_m"]
            control._gripper_closed_m = fresh_opts["gripper_closed_m"]
            control._gripper_effort = fresh_opts["gripper_effort"]
            control._default_settle_sec = fresh_opts["default_settle_sec"]
            eff_tags = cli_tags if cli_tags is not None else fresh_tags
            return fresh_cfg, eff_tags

        def run_hot_reload(food_tag_id, on_progress, action="place"):
            try:
                fresh_cfg, _ = reload_config()
                node.get_logger().info(
                    f"已热重载配置 {args.config} | action={action} pot_tag={fresh_cfg.pot_tag_id} "
                    f"clearance={fresh_cfg.clearance_m}m speed={fresh_cfg.speed_ratio}"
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
            if action == "retrieve":
                def _on_retrieved(tag_id: int) -> None:
                    freed = slot_scheduler.mark_free_by_food(tag_id)
                    if freed:
                        node.get_logger().info(f"取出 tag {tag_id} 完成，已释放锅位：{freed}")
                return planner.run_retrieve(food_tag_id, on_progress, on_retrieved=_on_retrieved)

            def _select_release(pot_pose: Pose) -> tuple[str | None, Pose]:
                slot_id, rel_pose = slot_scheduler.select_next_free(
                    pot_pose, fresh_cfg.pot_tag_id, fresh_cfg.tag_to_release
                )
                if slot_id:
                    node.get_logger().info(f"锅位优先级调度选中空闲锅位「{slot_id}」")
                return slot_id, rel_pose

            def _on_placed(slot_id: str | None, tag_id: int) -> None:
                if slot_id:
                    slot_scheduler.mark_occupied(slot_id, tag_id)
                    node.get_logger().info(f"锅位「{slot_id}」已标记被 tag {tag_id} 占用")

            return planner.run(
                food_tag_id,
                on_progress,
                select_release=_select_release,
                on_placed=_on_placed,
            )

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
