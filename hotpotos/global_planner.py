"""Run the v0.4 pick-and-place FSM through Detector and Control."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

Vector3 = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]
Joints = tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class Pose:
    position_m: Vector3
    orientation_xyzw: Quaternion

    def __post_init__(self):
        if len(self.position_m) != 3 or not all(map(math.isfinite, self.position_m)):
            raise ValueError("pose requires three finite coordinates in meters")
        if len(self.orientation_xyzw) != 4 or not math.isclose(
            math.hypot(*self.orientation_xyzw), 1.0, abs_tol=1e-6
        ):
            raise ValueError("pose requires a unit quaternion in xyzw order")


@dataclass(frozen=True)
class Detection:
    tag_id: int
    pose_camera: Pose
    stamp_sec: float | None


@dataclass(frozen=True)
class PlannerConfig:
    pot_tag_id: int
    pot_view_joints_rad: Joints
    food_view_joints_rad: Joints
    tag_to_grasp: Pose
    tag_to_release: Pose
    clearance_m: float
    speed_ratio: float = 0.3
    motion_timeout_sec: float = 15.0
    detect_timeout_sec: float = 5.0
    serve_pose_joints_rad: Joints | None = None
    serve_waypoints_joints_rad: tuple[Joints, ...] = ()
    retrieve_lift_m: float = 0.09
    retrieve_view_joints_rad: tuple[Joints, ...] = ()
    drip_pause_sec: float = 0.0
    storage_tag_id: int = 0
    storage_view_joints_rad: Joints | None = None
    storage_tag_to_release: Pose | None = None
    storage_above_z_m: float = 0.09

    def __post_init__(self):
        if type(self.pot_tag_id) is not int or self.pot_tag_id < 0:
            raise ValueError("pot_tag_id must be a nonnegative integer")
        for joints in (
            self.pot_view_joints_rad,
            self.food_view_joints_rad,
            *self.retrieve_view_joints_rad,
            *self.serve_waypoints_joints_rad,
        ):
            if len(joints) != 6 or not all(map(math.isfinite, joints)):
                raise ValueError("each observation pose requires six joint angles in radians")
        if self.serve_pose_joints_rad is not None:
            if len(self.serve_pose_joints_rad) != 6 or not all(map(math.isfinite, self.serve_pose_joints_rad)):
                raise ValueError("serve_pose_joints_rad requires six joint angles in radians")
        if self.storage_view_joints_rad is not None:
            if len(self.storage_view_joints_rad) != 6 or not all(map(math.isfinite, self.storage_view_joints_rad)):
                raise ValueError("storage_view_joints_rad requires six joint angles in radians")
        if type(self.storage_tag_id) is not int or self.storage_tag_id < 0:
            raise ValueError("storage_tag_id must be a nonnegative integer")
        durations_and_clearance = (
            self.motion_timeout_sec, self.detect_timeout_sec, self.clearance_m,
            self.retrieve_lift_m, self.storage_above_z_m,
        )
        if not all(math.isfinite(value) and value > 0 for value in durations_and_clearance):
            raise ValueError("timeouts and clearance must be positive and finite")
        if not 0 < self.speed_ratio <= 0.5:
            raise ValueError("speed_ratio must be in (0, 0.5]")
        if not (math.isfinite(self.drip_pause_sec) and 0.0 <= self.drip_pause_sec <= 30.0):
            raise ValueError("drip_pause_sec must be in [0, 30]")


class Detector(Protocol):
    def detect(
        self, *, min_stamp_sec: float, want_ids: tuple[int, ...], timeout_sec: float
    ) -> Detection | None: ...


class Control(Protocol):
    """Motion calls return on confirmed completion or raise an error."""

    def move_joints(self, joints_rad: Joints, *, speed_ratio: float, timeout_sec: float) -> None: ...

    def go_home(self, *, speed_ratio: float, timeout_sec: float) -> None: ...

    def transform(self, pose_camera: Pose, *, stamp_sec: float, timeout_sec: float) -> Pose: ...

    def execute_waypoints(
        self, poses: tuple[Pose, ...], *, frame: str, speed_ratio: float, timeout_sec: float
    ) -> None: ...

    def gripper(self, *, closed: bool, timeout_sec: float) -> None: ...


class PlannerError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _quaternion_product(a: Quaternion, b: Quaternion) -> Quaternion:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def compose_poses(base_tag: Pose, tag_target: Pose) -> Pose:
    rotation = base_tag.orientation_xyzw
    qx, qy, qz, qw = rotation
    x, y, z = tag_target.position_m
    rotated = _quaternion_product(
        _quaternion_product(rotation, (x, y, z, 0.0)), (-qx, -qy, -qz, qw)
    )
    bx, by, bz = base_tag.position_m
    orientation = _quaternion_product(rotation, tag_target.orientation_xyzw)
    norm = math.hypot(*orientation)
    ox, oy, oz, ow = orientation
    return Pose(
        (bx + rotated[0], by + rotated[1], bz + rotated[2]),
        (ox / norm, oy / norm, oz / norm, ow / norm),
    )


def _at_height(pose: Pose, height_m: float) -> Pose:
    x, y, _ = pose.position_m
    return Pose((x, y, height_m), pose.orientation_xyzw)


class GlobalPlanner:
    def __init__(
        self, config: PlannerConfig, detector: Detector, control: Control, *,
        clock_sec: Callable[[], float],
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.config = config
        self.detector = detector
        self.control = control
        self.clock_sec = clock_sec
        self._sleep = sleep_fn

    def run(
        self,
        food_tag_id: int,
        on_progress: Callable[[dict[str, str]], None],
        *,
        select_release: Callable[[Pose], tuple[str | None, Pose]] | None = None,
        on_placed: Callable[[str | None, int], None] | None = None,
    ) -> dict[str, str]:
        """Execute one admitted task and return its terminal feedback fields."""
        cfg = self.config
        move = {"speed_ratio": cfg.speed_ratio, "timeout_sec": cfg.motion_timeout_sec}
        progress = {"fsm": "global_planner", "stage": "IDLE"}
        chosen_slot: str | None = None

        def enter(stage, sub_stage=None):
            nonlocal progress
            progress = {"fsm": "global_planner", "stage": stage}
            if sub_stage is not None:
                progress["sub_stage"] = sub_stage
            on_progress({"status": "running", **progress})

        try:
            if type(food_tag_id) is not int or food_tag_id < 0 or food_tag_id == cfg.pot_tag_id:
                raise PlannerError("INVALID_TAG", "食材标签无效或与锅标签相同")

            enter("DETECT", "look_at_pot")
            pot = self._observe(cfg.pot_tag_id, cfg.pot_view_joints_rad, "锅", move)
            if select_release is not None:
                chosen_slot, release = select_release(pot)
            else:
                release = compose_poses(pot, cfg.tag_to_release)

            enter("DETECT", "look_at_food")
            food = self._observe(food_tag_id, cfg.food_view_joints_rad, "食材", move)
            enter("DETECT", "return_from_detection")
            self.control.go_home(**move)

            enter("MOVE_TO_FOOD")
            grasp = compose_poses(food, cfg.tag_to_grasp)
            height = max(grasp.position_m[2], release.position_m[2]) + cfg.clearance_m
            above_food = _at_height(grasp, height)
            above_pot = _at_height(release, height)
            self.control.execute_waypoints((above_food, grasp), frame="base", **move)

            enter("GRAB")
            self.control.gripper(closed=True, timeout_sec=cfg.motion_timeout_sec)

            enter("MOVE_TO_POT")
            self.control.execute_waypoints((above_food, above_pot, release), frame="base", **move)

            enter("RELEASE")
            self.control.gripper(closed=False, timeout_sec=cfg.motion_timeout_sec)
            if on_placed is not None:
                on_placed(chosen_slot, food_tag_id)

            enter("RETURN", "retreat")
            self.control.execute_waypoints((above_pot,), frame="base", **move)
            enter("RETURN", "go_home")
            self.control.go_home(**move)
        except PlannerError as error:
            code, message = error.code, str(error)
        except TimeoutError as error:
            code, message = "TIMEOUT", str(error) or "等待 Detector 或 Control 反馈超时"
        except (RuntimeError, ValueError) as error:
            code, message = "OPERATION_FAILED", str(error) or "执行阶段失败"
        else:
            out = {"status": "succeeded", **progress}
            if chosen_slot:
                out["pot_slot_id"] = chosen_slot
            return out
        return {
            "status": "failed", **progress, "fsm_state": "ERROR",
            "error_code": code, "message": message,
        }

    def run_retrieve(
        self,
        food_tag_id: int,
        on_progress: Callable[[dict[str, str]], None],
        *,
        on_retrieved: Callable[[int], None] | None = None,
    ) -> dict[str, str]:
        """取出任务：到固定看锅位识别对应食材 tag -> 开夹爪 -> 移到上方 -> 夹起 -> 抬高 90mm -> 到固定出菜位 -> 松开 -> 回 home。"""
        cfg = self.config
        move = {"speed_ratio": cfg.speed_ratio, "timeout_sec": cfg.motion_timeout_sec}
        progress = {"fsm": "retrieve_planner", "stage": "IDLE"}

        def enter(stage, sub_stage=None):
            nonlocal progress
            progress = {"fsm": "retrieve_planner", "stage": stage}
            if sub_stage is not None:
                progress["sub_stage"] = sub_stage
            on_progress({"status": "running", **progress})

        try:
            if type(food_tag_id) is not int or food_tag_id < 0 or food_tag_id == cfg.pot_tag_id:
                raise PlannerError("INVALID_TAG", "食材标签无效或与锅标签相同")

            views = cfg.retrieve_view_joints_rad if cfg.retrieve_view_joints_rad else (cfg.pot_view_joints_rad,)
            food = None
            last_err: Exception | None = None
            for idx, view_joints in enumerate(views):
                enter("DETECT", f"retrieve_view_{idx + 1}")
                is_last = idx + 1 >= len(views)
                try:
                    # 只要在任意一个观测位识别到目标立即 break，直接去夹取；非最后视角 1.5s 未看到即切下一个视角
                    food = self._observe(
                        food_tag_id,
                        view_joints,
                        f"锅内食材 {food_tag_id} (视角{idx + 1})",
                        move,
                        detect_timeout_sec=cfg.detect_timeout_sec if is_last else min(cfg.detect_timeout_sec, 1.5),
                    )
                    break
                except (PlannerError, TimeoutError) as exc:
                    if isinstance(exc, PlannerError) and exc.code not in {"TAG_NOT_FOUND", "STALE_DETECTION"}:
                        raise
                    last_err = exc
                    if is_last:
                        raise PlannerError(
                            "TAG_NOT_FOUND",
                            f"在全部 {len(views)} 个取出观测位均未检测到食材标签 {food_tag_id}",
                        ) from exc
            if food is None:
                raise PlannerError("TAG_NOT_FOUND", f"未检测到食材标签 {food_tag_id}") from last_err

            # 取出观测位本就在锅上方，识别命中后不再多余回 home，直接张爪并从锅上方 +90mm 下探夹取
            enter("OPEN_GRIPPER")
            self.control.gripper(closed=False, timeout_sec=cfg.motion_timeout_sec)

            enter("MOVE_TO_POT_FOOD")
            grasp = compose_poses(food, cfg.tag_to_grasp)
            lift_h = grasp.position_m[2] + cfg.retrieve_lift_m
            above_food = _at_height(grasp, lift_h)
            self.control.execute_waypoints((above_food, grasp), frame="base", **move)

            enter("GRAB")
            self.control.gripper(closed=True, timeout_sec=cfg.motion_timeout_sec)

            enter("LIFT_FROM_POT")
            self.control.execute_waypoints((above_food,), frame="base", **move)
            if cfg.drip_pause_sec > 0:
                enter("LIFT_FROM_POT", "drip")
                self._sleep(cfg.drip_pause_sec)

            serve_wps = cfg.serve_waypoints_joints_rad or (
                (cfg.serve_pose_joints_rad,) if cfg.serve_pose_joints_rad is not None else ()
            )
            if serve_wps:
                for idx, wp_joints in enumerate(serve_wps):
                    enter("MOVE_TO_SERVE", f"wp_{idx + 1}_of_{len(serve_wps)}" if len(serve_wps) > 1 else None)
                    try:
                        self.control.move_joints(wp_joints, settle_sec=0.0, **move)
                    except TypeError:
                        self.control.move_joints(wp_joints, **move)
            elif cfg.storage_view_joints_rad is None or cfg.storage_tag_to_release is None:
                enter("MOVE_TO_SERVE")
                self.control.go_home(**move)

            above_storage: Pose | None = None
            if cfg.storage_view_joints_rad is not None and cfg.storage_tag_to_release is not None:
                enter("DETECT_STORAGE", "look_at_storage")
                storage_base = self._observe(
                    cfg.storage_tag_id,
                    cfg.storage_view_joints_rad,
                    f"收纳基准 {cfg.storage_tag_id}",
                    move,
                )
                storage_release = compose_poses(storage_base, cfg.storage_tag_to_release)
                above_storage = _at_height(
                    storage_release,
                    storage_release.position_m[2] + cfg.storage_above_z_m,
                )
                enter("MOVE_TO_STORAGE")
                self.control.execute_waypoints(
                    (above_storage, storage_release), frame="base_storage", **move
                )

            enter("RELEASE")
            self.control.gripper(closed=False, timeout_sec=cfg.motion_timeout_sec)
            if on_retrieved is not None:
                on_retrieved(food_tag_id)

            if above_storage is not None:
                enter("RETURN", "retreat")
                self.control.execute_waypoints((above_storage,), frame="base", **move)
            enter("RETURN", "go_home")
            self.control.go_home(**move)
        except PlannerError as error:
            code, message = error.code, str(error)
        except TimeoutError as error:
            code, message = "TIMEOUT", str(error) or "等待 Detector 或 Control 反馈超时"
        except (RuntimeError, ValueError) as error:
            code, message = "OPERATION_FAILED", str(error) or "执行阶段失败"
        else:
            return {"status": "succeeded", **progress}
        return {
            "status": "failed", **progress, "fsm_state": "ERROR",
            "error_code": code, "message": message,
        }

    def _observe(
        self,
        tag_id: int,
        joints_rad: Joints,
        label: str,
        move: dict[str, float],
        *,
        detect_timeout_sec: float | None = None,
    ) -> Pose:
        self.control.move_joints(joints_rad, **move)
        min_stamp_sec = self.clock_sec()
        if not math.isfinite(min_stamp_sec) or min_stamp_sec <= 0:
            raise PlannerError("INVALID_CLOCK", "观测时钟尚不可用")
        timeout = self.config.detect_timeout_sec if detect_timeout_sec is None else detect_timeout_sec
        detection = self.detector.detect(
            min_stamp_sec=min_stamp_sec, want_ids=(tag_id,), timeout_sec=timeout
        )
        if detection is None or detection.tag_id != tag_id:
            raise PlannerError("TAG_NOT_FOUND", f"检测阶段未找到{label}标签")
        stamp_sec = detection.stamp_sec
        if stamp_sec is None or not math.isfinite(stamp_sec) or stamp_sec <= 0:
            raise PlannerError("INVALID_STAMP", f"{label}标签的检测缺少有效时间戳")
        if stamp_sec < min_stamp_sec:
            raise PlannerError("STALE_DETECTION", f"{label}标签的检测帧早于当前观测")
        return self.control.transform(
            detection.pose_camera, stamp_sec=stamp_sec, timeout_sec=self.config.motion_timeout_sec
        )
