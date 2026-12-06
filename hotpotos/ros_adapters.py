"""ROS 2 adapters bridging HotpotOS GlobalPlanner Protocols to hotpotter_* nodes.

Service calls:
  - /detector/detect   (hotpotter_msgs/srv/Detect)
  - /control/transform (hotpotter_msgs/srv/Transform)
  - /control/gripper   (hotpotter_msgs/srv/GripperCmd)
  - /control/stop      (std_srvs/srv/Trigger)

Action calls (cancelable on timeout / estop):
  - /control/move_joints       (hotpotter_msgs/action/MoveJoints)
  - /control/go_home           (hotpotter_msgs/action/GoHome)
  - /control/execute_waypoints (hotpotter_msgs/action/ExecuteWaypoints)
"""

from __future__ import annotations

import math
import time
from typing import Any

from action_msgs.msg import GoalStatus
from builtin_interfaces.msg import Time as RosTime
from geometry_msgs.msg import PoseStamped
from rclpy.action import ActionClient
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.node import Node
from std_srvs.srv import Trigger

from hotpotos.global_planner import Detection, Joints, Pose
from hotpotter_msgs.action import ExecuteWaypoints, GoHome, Gripper, MoveJoints
from hotpotter_msgs.srv import Detect, GripperCmd, Transform


def _sec_to_ros_time(sec: float) -> RosTime:
    whole = int(math.floor(sec))
    nanosec = int(round((sec - whole) * 1e9))
    if nanosec >= 1_000_000_000:
        whole += 1
        nanosec -= 1_000_000_000
    msg = RosTime()
    msg.sec = max(0, whole)
    msg.nanosec = max(0, nanosec)
    return msg


def _ros_time_to_sec(stamp: RosTime) -> float:
    return float(stamp.sec) + float(stamp.nanosec) * 1e-9


def _pose_to_stamped(pose: Pose, frame_id: str, stamp_sec: float = 0.0) -> PoseStamped:
    msg = PoseStamped()
    msg.header.frame_id = frame_id
    if stamp_sec > 0.0:
        msg.header.stamp = _sec_to_ros_time(stamp_sec)
    msg.pose.position.x, msg.pose.position.y, msg.pose.position.z = pose.position_m
    (
        msg.pose.orientation.x,
        msg.pose.orientation.y,
        msg.pose.orientation.z,
        msg.pose.orientation.w,
    ) = pose.orientation_xyzw
    return msg


def _stamped_to_pose(msg: PoseStamped) -> Pose:
    p = msg.pose.position
    q = msg.pose.orientation
    norm = math.hypot(q.x, q.y, q.z, q.w)
    return Pose(
        (float(p.x), float(p.y), float(p.z)),
        (float(q.x) / norm, float(q.y) / norm, float(q.z) / norm, float(q.w) / norm),
    )


def _wait_future(future: Any, timeout_sec: float, label: str) -> Any:
    deadline = time.monotonic() + timeout_sec
    while not future.done():
        if time.monotonic() > deadline:
            raise TimeoutError(f"{label} 超时（>{timeout_sec:.1f}s）")
        time.sleep(0.01)
    return future.result()


class RosDetectorAdapter:
    """Implements hotpotos.global_planner.Detector over /detector/detect."""

    def __init__(self, node: Node, service_name: str = "/detector/detect") -> None:
        self._node = node
        group = ReentrantCallbackGroup()
        self._client = node.create_client(Detect, service_name, callback_group=group)

    def detect(
        self, *, min_stamp_sec: float, want_ids: tuple[int, ...], timeout_sec: float
    ) -> Detection | None:
        if not self._client.wait_for_service(timeout_sec=min(timeout_sec, 2.0)):
            raise RuntimeError("/detector/detect 服务未就绪")

        req = Detect.Request()
        req.min_stamp_sec = float(min_stamp_sec)
        req.want_ids = [int(i) for i in want_ids]
        req.wait_timeout_s = max(0.3, float(timeout_sec) - 0.15)

        res = _wait_future(self._client.call_async(req), timeout_sec, "/detector/detect")
        if not res.success or not res.detections.detections:
            return None

        det = res.detections.detections[0]
        stamp_sec = _ros_time_to_sec(det.pose_cam.header.stamp)
        if stamp_sec <= 0.0:
            stamp_sec = _ros_time_to_sec(res.detections.header.stamp)
        return Detection(
            tag_id=int(det.id),
            pose_camera=_stamped_to_pose(det.pose_cam),
            stamp_sec=stamp_sec,
        )


class RosControlAdapter:
    """Implements hotpotos.global_planner.Control over hotpotter_control Services & Actions."""

    def __init__(
        self,
        node: Node,
        *,
        gripper_open_m: float = 0.075,
        gripper_closed_m: float = 0.010,
        gripper_effort: float = 0.6,
        default_settle_sec: float = 0.20,
    ) -> None:
        self._node = node
        self._gripper_open_m = float(gripper_open_m)
        self._gripper_closed_m = float(gripper_closed_m)
        self._gripper_effort = float(gripper_effort)
        self._default_settle_sec = float(default_settle_sec)

        group = ReentrantCallbackGroup()
        self._transform_cli = node.create_client(Transform, "/control/transform", callback_group=group)
        self._gripper_cli = node.create_client(GripperCmd, "/control/gripper", callback_group=group)
        self._stop_cli = node.create_client(Trigger, "/control/stop", callback_group=group)

        self._move_joints_ac = ActionClient(node, MoveJoints, "/control/move_joints", callback_group=group)
        self._go_home_ac = ActionClient(node, GoHome, "/control/go_home", callback_group=group)
        self._waypoints_ac = ActionClient(node, ExecuteWaypoints, "/control/execute_waypoints", callback_group=group)
        self._gripper_ac = ActionClient(node, Gripper, "/control/gripper_action", callback_group=group)

    def _run_action(self, ac: ActionClient, goal: Any, *, timeout_sec: float, label: str) -> Any:
        if not ac.wait_for_server(timeout_sec=min(timeout_sec, 2.0)):
            raise RuntimeError(f"{label} Action 服务未就绪")

        t0 = time.monotonic()
        goal_handle = _wait_future(ac.send_goal_async(goal), min(timeout_sec, 3.0), f"{label} send_goal")
        if not goal_handle.accepted:
            raise RuntimeError(f"{label} 目标被拒绝（机械臂可能忙）")

        remaining = max(0.5, timeout_sec - (time.monotonic() - t0))
        res_future = goal_handle.get_result_async()
        try:
            wrapped = _wait_future(res_future, remaining, label)
        except TimeoutError:
            goal_handle.cancel_goal_async()
            raise

        status = wrapped.status
        result = wrapped.result
        if status == GoalStatus.STATUS_CANCELED:
            raise RuntimeError(f"{label} 已取消：{getattr(result, 'message', '')}")
        if status != GoalStatus.STATUS_SUCCEEDED or not getattr(result, "success", False):
            raise RuntimeError(f"{label} 失败：{getattr(result, 'message', f'status={status}')}")
        return result

    def move_joints(
        self, joints_rad: Joints, *, speed_ratio: float, timeout_sec: float, settle_sec: float | None = None
    ) -> None:
        goal = MoveJoints.Goal()
        goal.joints_rad = [float(v) for v in joints_rad]
        goal.speed_ratio = float(speed_ratio)
        goal.settle_sec = float(self._default_settle_sec if settle_sec is None else settle_sec)
        self._run_action(self._move_joints_ac, goal, timeout_sec=timeout_sec, label="/control/move_joints")

    def go_home(self, *, speed_ratio: float, timeout_sec: float) -> None:
        goal = GoHome.Goal()
        goal.speed_ratio = float(speed_ratio)
        self._run_action(self._go_home_ac, goal, timeout_sec=timeout_sec, label="/control/go_home")

    def transform(self, pose_camera: Pose, *, stamp_sec: float, timeout_sec: float) -> Pose:
        if not self._transform_cli.wait_for_service(timeout_sec=min(timeout_sec, 2.0)):
            raise RuntimeError("/control/transform 服务未就绪")

        req = Transform.Request()
        req.pose_in = _pose_to_stamped(pose_camera, "camera_color_optical_frame", stamp_sec)
        res = _wait_future(self._transform_cli.call_async(req), timeout_sec, "/control/transform")
        if not res.success:
            raise RuntimeError(f"/control/transform 失败：{res.message}")
        return _stamped_to_pose(res.pose_out)

    def execute_waypoints(
        self, poses: tuple[Pose, ...], *, frame: str, speed_ratio: float, timeout_sec: float
    ) -> None:
        goal = ExecuteWaypoints.Goal()
        goal.frame = str(frame)
        goal.waypoints = [_pose_to_stamped(p, frame) for p in poses]
        goal.speed_ratio = float(speed_ratio)
        self._run_action(self._waypoints_ac, goal, timeout_sec=timeout_sec, label="/control/execute_waypoints")

    def gripper(self, *, closed: bool, timeout_sec: float) -> None:
        width_m = self._gripper_closed_m if closed else self._gripper_open_m
        if self._gripper_ac.wait_for_server(timeout_sec=min(timeout_sec, 1.0)):
            goal = Gripper.Goal()
            goal.width_m = width_m
            goal.effort = self._gripper_effort
            self._run_action(self._gripper_ac, goal, timeout_sec=timeout_sec, label="/control/gripper_action")
            return
        if not self._gripper_cli.wait_for_service(timeout_sec=min(timeout_sec, 2.0)):
            raise RuntimeError("/control/gripper_action 与 /control/gripper 均未就绪")

        req = GripperCmd.Request()
        req.width_m = width_m
        req.effort = self._gripper_effort
        res = _wait_future(self._gripper_cli.call_async(req), timeout_sec, "/control/gripper")
        if not res.success:
            raise RuntimeError(f"/control/gripper 失败：{res.message}")

    def stop(self, timeout_sec: float = 2.0) -> tuple[bool, str]:
        if not self._stop_cli.wait_for_service(timeout_sec=min(timeout_sec, 1.0)):
            return False, "/control/stop 服务未就绪"
        res = _wait_future(self._stop_cli.call_async(Trigger.Request()), timeout_sec, "/control/stop")
        return bool(res.success), str(res.message)
