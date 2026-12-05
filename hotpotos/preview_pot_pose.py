"""Read a pot AprilTag and optionally request a MoveIt plan for the TCP."""

import argparse
import math

from hotpotos.global_planner import Pose, compose_poses


CAMERA_FRAME = "camera_color_optical_frame"
BASE_FRAME = "base_link"
TCP_LINK = "tcp_link"


def _describe(label, pose):
    xyz = " ".join(f"{value:.5f}" for value in pose.position_m)
    xyzw = " ".join(f"{value:.6f}" for value in pose.orientation_xyzw)
    print(f"{label}  xyz [m] {xyz}  xyzw {xyzw}", flush=True)


def _pose_argument(values):
    norm = math.hypot(*values[3:])
    # tf2_echo rounds quaternion components in its terminal output.
    if not math.isclose(norm, 1.0, abs_tol=0.002):
        raise ValueError("请提供单位四元数 xyzw")
    return Pose(tuple(values[:3]), tuple(value / norm for value in values[3:]))


def _tag_to_reference(base_tag, base_tcp):
    x, y, z, w = base_tag.orientation_xyzw
    inverse_rotation = Pose((0.0, 0.0, 0.0), (-x, -y, -z, w))
    displacement = tuple(tcp - tag for tcp, tag in zip(base_tcp.position_m, base_tag.position_m))
    return compose_poses(inverse_rotation, Pose(displacement, base_tcp.orientation_xyzw))


def _plan_request(target, clearance_m):
    from moveit_msgs.msg import BoundingVolume, Constraints, OrientationConstraint, PositionConstraint, RobotState
    from moveit_msgs.srv import GetMotionPlan
    from shape_msgs.msg import SolidPrimitive

    from hotpotos.ros_adapters import _pose_to_stamped

    x, y, z = target.position_m
    raised = Pose((x, y, z + clearance_m), target.orientation_xyzw)
    _describe(f"规划目标 {BASE_FRAME} → {TCP_LINK}", raised)
    msg = _pose_to_stamped(raised, BASE_FRAME)
    position = PositionConstraint(
        header=msg.header, link_name=TCP_LINK, weight=1.0,
        constraint_region=BoundingVolume(
            primitives=[SolidPrimitive(type=SolidPrimitive.SPHERE, dimensions=[0.01])],
            primitive_poses=[msg.pose],
        ),
    )
    orientation = OrientationConstraint(
        header=msg.header, link_name=TCP_LINK, orientation=msg.pose.orientation,
        absolute_x_axis_tolerance=0.15, absolute_y_axis_tolerance=0.15,
        absolute_z_axis_tolerance=0.15, weight=1.0,
    )
    req = GetMotionPlan.Request()
    plan = req.motion_plan_request
    plan.group_name = "arm"
    plan.start_state = RobotState(is_diff=True)
    plan.num_planning_attempts = 5
    plan.allowed_planning_time = 5.0
    plan.max_velocity_scaling_factor = plan.max_acceleration_scaling_factor = 0.10
    plan.goal_constraints = [Constraints(
        position_constraints=[position], orientation_constraints=[orientation],
    )]
    return req


def _preview(ros, node, tag_id, offset, reference_tcp, clearance_m):
    from hotpotter_msgs.srv import Detect, Transform
    from moveit_msgs.msg import MoveItErrorCodes
    from moveit_msgs.srv import GetMotionPlan

    from hotpotos.ros_adapters import _ros_time_to_sec, _stamped_to_pose

    def call(srv_type, name, request, timeout_sec):
        client = node.create_client(srv_type, name)
        if not client.wait_for_service(timeout_sec=3.0):
            raise RuntimeError(f"{name} 未就绪")
        future = client.call_async(request)
        ros.spin_until_future_complete(node, future, timeout_sec=timeout_sec)
        if not future.done():
            raise TimeoutError(f"{name} 超时")
        return future.result()

    now = node.get_clock().now().nanoseconds * 1e-9
    if now <= 0.0:
        raise RuntimeError("ROS 时钟未就绪")
    result = call(Detect, "/detector/detect", Detect.Request(
        min_stamp_sec=now, want_ids=[tag_id], wait_timeout_s=4.0,
    ), timeout_sec=5.0)
    detection = next((d for d in result.detections.detections if d.id == tag_id), None)
    if not result.success or detection is None:
        raise RuntimeError(f"未检测到锅 Tag {tag_id}（{result.message}）")

    camera = detection.pose_cam
    if camera.header.frame_id != CAMERA_FRAME:
        raise RuntimeError(f"Tag 位姿来自 {camera.header.frame_id!r}，预期 {CAMERA_FRAME}")
    if _ros_time_to_sec(camera.header.stamp) < now or camera.pose.position.z <= 0.0:
        raise RuntimeError("Tag 位姿时间戳过期或光学系 Z 无效")
    _describe(f"{CAMERA_FRAME} → tag_{tag_id}", _stamped_to_pose(camera))

    result = call(Transform, "/control/transform", Transform.Request(pose_in=camera), timeout_sec=4.0)
    if not result.success:
        raise RuntimeError(f"手眼变换失败（{result.message}）")
    if result.pose_out.header.frame_id != BASE_FRAME or result.pose_out.header.stamp != camera.header.stamp:
        raise RuntimeError("手眼变换返回了非预期的基座系或时间戳")
    base_tag = _stamped_to_pose(result.pose_out)
    _describe(f"{BASE_FRAME} → tag_{tag_id}", base_tag)
    if detection.ambiguous:
        print("检测报告平面位姿歧义，请改变观察角度后重新采样。", flush=True)
        if offset is not None or reference_tcp is not None:
            return 1
    if reference_tcp is not None:
        _describe(f"示教偏移 tag_{tag_id} → {TCP_LINK}", _tag_to_reference(base_tag, reference_tcp))
        return 0
    if offset is None:
        return 0

    target = compose_poses(base_tag, offset)
    _describe(f"偏移计算 {BASE_FRAME} → {TCP_LINK}", target)
    plan = call(
        GetMotionPlan, "/plan_kinematic_path", _plan_request(target, clearance_m), timeout_sec=10.0,
    ).motion_plan_response
    count = len(plan.trajectory.joint_trajectory.points)
    if plan.error_code.val != MoveItErrorCodes.SUCCESS or count == 0:
        raise RuntimeError(f"MoveIt 规划失败（code={plan.error_code.val}，轨迹点={count}）")
    print(f"MoveIt 规划成功（轨迹点={count}，用时 {plan.planning_time:.2f} s）")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", type=int, required=True, help="现场锅标签 ID")
    pose_mode = parser.add_mutually_exclusive_group()
    pose_mode.add_argument(
        "--offset", type=float, nargs=7, metavar=("X", "Y", "Z", "QX", "QY", "QZ", "QW"),
        help="实测 tag → 释放 TCP（米、单位四元数）。提供该偏移后请求 MoveIt 规划。",
    )
    pose_mode.add_argument(
        "--reference-tcp", type=float, nargs=7, metavar=("X", "Y", "Z", "QX", "QY", "QZ", "QW"),
        help="示教记录的 base_link → TCP（米、单位四元数）。计算并打印 tag → TCP 偏移。",
    )
    parser.add_argument("--clearance-m", type=float, default=0.0, help="沿基座 +Z 抬高规划目标的距离（米）")
    args = parser.parse_args()
    if args.tag < 0 or not math.isfinite(args.clearance_m) or args.clearance_m < 0:
        parser.error("Tag ID 和抬高距离须为非负值，抬高距离须有限")
    if args.offset is None and args.clearance_m != 0:
        parser.error("--clearance-m 需配合 --offset")
    try:
        offset = None if args.offset is None else _pose_argument(args.offset)
        reference_tcp = None if args.reference_tcp is None else _pose_argument(args.reference_tcp)
    except ValueError as error:
        parser.error(str(error))

    try:
        import rclpy
    except ImportError:
        parser.exit(1, "请先加载 ROS 2 Humble 和 HotPotter 工作区。\n")

    rclpy.init()
    node = rclpy.create_node("hotpotos_preview_pot_pose")
    try:
        return _preview(rclpy, node, args.tag, offset, reference_tcp, args.clearance_m)
    except (ImportError, RuntimeError, TimeoutError, ValueError, ZeroDivisionError) as error:
        print(f"预览失败：{error}", flush=True)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
