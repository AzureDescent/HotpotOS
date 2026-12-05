"""Read-only ROS 2 telemetry page for the HotPotter workbench."""

import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re
from threading import Lock, Thread
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


STATUS_NAMES = {
    0: "未知", 1: "已接收", 2: "执行中", 3: "取消中",
    4: "成功", 5: "已取消", 6: "失败",
}
ACTION_NAMES = ("取放途径点", "夹爪", "MoveIt", "机械臂控制器", "夹爪控制器")
ARM_LINKS = tuple(f"link{i}" for i in range(1, 7)) + ("tcp_link",)
VISUAL_LINKS = ("base_link", *ARM_LINKS[:-1], "flange_link", "gripper_base", "gripper_link1", "gripper_link2")
ARM_MODES = {0: "待机", 1: "CAN 控制", 2: "示教", 3: "以太网控制", 4: "无线控制",
             5: "遥控", 6: "联动示教", 7: "离线轨迹"}
ARM_STATUS = {
    0: "正常", 1: "急停", 2: "无运动解", 3: "奇异位形", 4: "目标超限",
    5: "关节通信异常", 6: "关节制动器未打开", 7: "碰撞", 8: "示教超速", 9: "关节状态异常",
    10: "其他故障", 11: "示教录制中", 12: "示教回放中", 13: "示教暂停",
    14: "主控温度超限", 15: "泄放电阻温度超限",
}
LOG_LINE = re.compile(r"^(?:\[[^\]]+-\d+\] )?\[(\w+)\] \[(\d+\.\d+)\] \[([^\]]+)\]: (.+)$")
MOVEIT_CODES = {
    1: "成功", -1: "规划失败", -2: "无效轨迹", -4: "控制失败", -6: "超时",
    -7: "抢占", -10: "起始位姿碰撞", -12: "目标位姿碰撞",
    -21: "坐标变换失败", -23: "机械臂状态过期", -31: "无逆解", 99999: "规划或执行失败",
}


def _stamp(msg):
    return msg.sec + msg.nanosec * 1e-9


def _xyz(msg):
    return [round(1000 * value, 1) for value in (msg.x, msg.y, msg.z)]


def _joint_deg(trajectory, point):
    return {joint: round(math.degrees(value), 2)
            for joint, value in zip(trajectory.joint_names, point.positions)}


class Telemetry:
    def __init__(self, vision_url):
        self.lock = Lock()
        self.samples = {}
        self.tags = {}
        self.actions = {}
        self.events = deque(maxlen=120)
        self.vision_url = vision_url
        self.meshes = []
        self.mesh_files = {}

    def update(self, source, value):
        with self.lock:
            self.samples[source] = time.monotonic(), value

    def detections(self, msg):
        now = time.monotonic()
        with self.lock:
            self.samples["detector"] = now, {"count": len(msg.detections), "stamp": _stamp(msg.header.stamp)}
            for tag in msg.detections:
                self.tags[tag.id] = now, {
                    "id": tag.id, "xyz": _xyz(tag.pose_cam.pose.position),
                    "ambiguous": tag.ambiguous, "margin": round(tag.decision_margin, 1),
                }
            self.tags = {key: value for key, value in self.tags.items() if now - value[0] < 30.0}

    def event(self, source, message, level="INFO", stamp=None):
        with self.lock:
            self.events.append({
                "time": time.time() if stamp is None else stamp,
                "source": source, "message": message[:1000], "level": level,
            })

    def action(self, label, goal, status, stamp):
        with self.lock:
            previous = self.actions.get(label)
            if previous and previous["stamp"] > stamp:
                return False
            if previous and previous["goal"] == goal and previous["code"] == status:
                return False
            self.actions[label] = {
                "goal": goal, "code": status, "status": STATUS_NAMES.get(status, str(status)),
                "stamp": stamp,
            }
            return True

    def result(self, label, goal, info):
        with self.lock:
            current = self.actions.get(label)
            if current and current["goal"] == goal:
                self.actions[label] = {**current, "result": info}

    def snapshot(self):
        now = time.monotonic()
        with self.lock:
            return json.dumps({
                "samples": {key: {**value, "age": round(now - stamp, 2)}
                            for key, (stamp, value) in self.samples.items()},
                "tags": [{**tag, "age": round(now - stamp, 2)}
                         for stamp, tag in self.tags.values() if now - stamp < 30.0],
                "actions": {key: self.actions.get(key) for key in ACTION_NAMES},
                "events": sorted(self.events, key=lambda event: event["time"], reverse=True),
                "vision_url": self.vision_url,
                "meshes": self.meshes,
            }, ensure_ascii=False).encode("utf-8")


def _result_summary(label, result):
    if label == "MoveIt":
        points = result.planned_trajectory.joint_trajectory.points
        duration = _stamp(points[-1].time_from_start) if points else 0.0
        code = result.error_code.val
        planning = f" · 规划 {result.planning_time:.2f} s" if result.planning_time > 0 else ""
        meaning = MOVEIT_CODES.get(code, "其他规划或执行错误")
        return f"{meaning}（MoveIt {code}）{planning} · {len(points)} 点 · 轨迹 {duration:.2f} s"
    if label.endswith("控制器"):
        names = {0: "成功", -1: "目标无效", -2: "关节列表无效", -3: "时间戳过期",
                 -4: "路径容差异常或执行中断", -5: "终点容差超限"}
        meaning = names.get(result.error_code, "其他控制器错误")
        detail = f" · {result.error_string}" if result.error_string else ""
        return f"{meaning}（控制器 {result.error_code}）{detail}"
    if label == "夹爪":
        width = 1000 * result.actual_width_m
        goal = re.match(r"夹爪 (\d+(?:\.\d+)?)mm: ok$", result.message)
        if goal:
            target = float(goal[1])
            difference = " · 开口小于目标" if target - width > 3.0 else ""
            return f"目标 {target:.1f} mm · 实际 {width:.1f} mm{difference}"
        return f"{result.message} · 实际 {width:.1f} mm"
    waypoint = re.fullmatch(r"wp#(\d+) 失败（code=(-?\d+)）", result.message)
    if waypoint:
        index, code = map(int, waypoint.groups())
        meaning = MOVEIT_CODES.get(code, "其他规划或执行错误")
        return f"第 {index + 1} 个途径点失败 · {meaning}（MoveIt {code}）"
    return result.message


def _subscribe(node, data):
    from action_msgs.msg import GoalStatus, GoalStatusArray
    from control_msgs.action import FollowJointTrajectory
    from geometry_msgs.msg import PoseStamped
    from hotpotter_msgs.action import ExecuteWaypoints, Gripper
    from hotpotter_msgs.msg import DetectionArray
    from moveit_msgs.action import MoveGroup
    from moveit_msgs.msg import RobotState
    from moveit_msgs.srv import GetPositionFK
    from rcl_interfaces.msg import Log
    from rcl_interfaces.srv import GetParameters
    from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
    from rclpy.time import Time
    from sensor_msgs.msg import CameraInfo, JointState
    from std_msgs.msg import Header, String
    from tf2_ros import Buffer, TransformException, TransformListener
    from visualization_msgs.msg import Marker, MarkerArray

    latched = QoSProfile(depth=100, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    last_arm_state = None

    def arm(msg):
        nonlocal last_arm_state
        try:
            value = json.loads(msg.data)
        except ValueError:
            return
        if not isinstance(value, dict):
            return
        mode, status = value.get("ctrl_mode"), value.get("arm_status")
        value["mode_text"] = ARM_MODES.get(mode, f"未知模式（{mode}）")
        value["status_text"] = ARM_STATUS.get(status, f"未知状态（{status}）")
        data.update("arm", value)
        signature = mode, status, value.get("busy"), value.get("estop")
        if signature != last_arm_state:
            last_arm_state = signature
            activity = "执行中" if value.get("busy") else "空闲"
            emergency = " · 桥接器急停已锁定" if value.get("estop") else ""
            data.event("机械臂反馈", f"{value['mode_text']} · {value['status_text']} · {activity}{emergency}",
                       "ERROR" if value.get("estop") or status not in (0, None) else "INFO")

    def ros_log(msg):
        if not (msg.name.startswith(("moveit", "piper_x_bridge", "control_node", "detector_node")) or msg.name == "ompl"):
            return
        data.event(msg.name, msg.msg, {20: "INFO", 30: "WARN", 40: "ERROR", 50: "FATAL"}.get(msg.level, "DEBUG"),
                   _stamp(msg.stamp))

    node.create_subscription(String, "/arm/status", arm, 10)
    node.create_subscription(
        PoseStamped, "/arm/flange_pose",
        lambda msg: data.update("flange", {"xyz": _xyz(msg.pose.position), "frame": msg.header.frame_id}), 10,
    )
    def camera_info(msg, source):
        data.update(source, {"frame": msg.header.frame_id, "width": msg.width, "height": msg.height})

    node.create_subscription(CameraInfo, "/camera/color/camera_info",
                             lambda msg: camera_info(msg, "camera"), qos_profile_sensor_data)
    node.create_subscription(CameraInfo, "/camera/depth/camera_info",
                             lambda msg: camera_info(msg, "depth"), qos_profile_sensor_data)
    node.create_subscription(DetectionArray, "/detector/result", data.detections, 10)
    node.create_subscription(Log, "/rosout", ros_log, latched)

    tf_buffer = Buffer()
    tf_listener = TransformListener(tf_buffer, node)

    node.create_timer(0.12, lambda: _arm_links(node, data, tf_buffer, Time, TransformException))

    def markers(msg):
        targets = [
            _xyz(marker.pose.position) for marker in msg.markers
            if marker.header.frame_id == "base_link" and marker.ns == "hotpotter_targets"
            and marker.type == Marker.SPHERE and marker.action == Marker.ADD
        ]
        if targets or any(marker.action == Marker.DELETEALL for marker in msg.markers):
            data.update("targets", {"xyz": targets, "stamp": _stamp(msg.markers[0].header.stamp)})

    node.create_subscription(MarkerArray, "/hotpotter/target_markers", markers, latched)
    fk_client = node.create_client(GetPositionFK, "/compute_fk")
    limits_client = node.create_client(GetParameters, "/move_group/get_parameters")

    def fetch_limits():
        if not limits_client.service_is_ready():
            return
        limits_timer.cancel()
        future = limits_client.call_async(GetParameters.Request(names=["robot_description"]))
        future.add_done_callback(lambda done: _update_limits(data, done))

    if "limits" not in data.samples:
        limits_timer = node.create_timer(1.0, fetch_limits)

    def request_fk(goal, names, positions):
        request = GetPositionFK.Request(
            header=Header(frame_id="base_link"), fk_link_names=list(ARM_LINKS),
            robot_state=RobotState(is_diff=True, joint_state=JointState(name=names, position=positions)),
        )
        future = fk_client.call_async(request)
        future.add_done_callback(lambda done: _update_fk(data, goal, done))

    def retained_fk():
        if not fk_client.service_is_ready():
            return
        retained_timer.cancel()
        with data.lock:
            plan = data.samples.get("plan", (None, {}))[1]
        end = plan.get("end", {})
        if end:
            request_fk(plan["goal"], list(end), [math.radians(angle) for angle in end.values()])

    if "plan" in data.samples:
        retained_timer = node.create_timer(0.5, retained_fk)

    def moveit_detail(goal, result):
        planned = result.planned_trajectory.joint_trajectory
        executed = result.executed_trajectory.joint_trajectory
        if not planned.points:
            data.update("plan", {"goal": goal, "points": 0})
            return
        point = planned.points[-1]
        data.update("plan", {
            "goal": goal, "points": len(planned.points), "duration": _stamp(point.time_from_start),
            "start": _joint_deg(planned, planned.points[0]), "end": _joint_deg(planned, point),
            "executed": len(executed.points),
            "actual_end": _joint_deg(executed, executed.points[-1]) if executed.points else {},
        })
        if fk_client.service_is_ready():
            request_fk(goal, list(planned.joint_names), list(point.positions))

    def watch_action(label, path, action_type):
        service = action_type.Impl.GetResultService
        client = node.create_client(service, f"{path}/_action/get_result")
        active_goal = None
        pending = None

        def result_ready(future, goal, historical_stamp):
            try:
                reply = future.result()
                if reply.status == GoalStatus.STATUS_UNKNOWN:
                    return
                summary = _result_summary(label, reply.result)
            except (AttributeError, RuntimeError, ValueError):
                return
            data.result(label, goal, summary)
            if label == "MoveIt":
                moveit_detail(goal, reply.result)
            level = "INFO" if reply.status == GoalStatus.STATUS_SUCCEEDED else "ERROR"
            prefix = "历史目标 · " if historical_stamp is not None else ""
            data.event(label, f"{prefix}{goal} · {summary}", level, historical_stamp)

        def request_result():
            nonlocal pending
            if pending is None or not client.service_is_ready():
                return
            goal, goal_id, historical_stamp = pending
            pending = None
            future = client.call_async(service.Request(goal_id=goal_id))
            future.add_done_callback(lambda done: result_ready(done, goal, historical_stamp))

        def on_status(msg):
            nonlocal active_goal, pending
            if not msg.status_list:
                return
            status = max(msg.status_list, key=lambda entry: _stamp(entry.goal_info.stamp))
            goal_id = status.goal_info.goal_id
            goal = bytes(goal_id.uuid).hex()[:8]
            code = status.status
            goal_stamp = _stamp(status.goal_info.stamp)
            if not data.action(label, goal, code, goal_stamp):
                return
            if code in (1, 2, 3):
                active_goal = goal
            elif code in (4, 5, 6):
                historical_stamp = None if active_goal == goal else goal_stamp
                pending = goal, goal_id, historical_stamp
                request_result()
                if historical_stamp is not None:
                    return
            data.event(label, f"{goal} · {STATUS_NAMES.get(code, code)}", "ERROR" if code == 6 else "INFO")

        node.create_subscription(GoalStatusArray, f"{path}/_action/status", on_status, latched)
        node.create_timer(0.5, request_result)

    for label, path, action_type in (
        ("取放途径点", "/control/execute_waypoints", ExecuteWaypoints),
        ("夹爪", "/control/gripper_action", Gripper),
        ("MoveIt", "/move_action", MoveGroup),
        ("机械臂控制器", "/arm_controller/follow_joint_trajectory", FollowJointTrajectory),
        ("夹爪控制器", "/gripper_controller/follow_joint_trajectory", FollowJointTrajectory),
    ):
        watch_action(label, path, action_type)
    return tf_listener


def _arm_links(node, data, buffer, time_type, transform_error):
    try:
        transforms = [buffer.lookup_transform("base_link", name, time_type()) for name in ARM_LINKS]
    except transform_error:
        return
    stamp = _stamp(transforms[-1].header.stamp)
    if abs(node.get_clock().now().nanoseconds * 1e-9 - stamp) > 1.0:
        return
    def pose(tf):
        t, q = tf.transform.translation, tf.transform.rotation
        return [t.x, t.y, t.z, q.x, q.y, q.z, q.w]

    frames = {"base_link": [0, 0, 0, 0, 0, 0, 1]}
    frames.update({name: pose(tf) for name, tf in zip(ARM_LINKS, transforms)})
    for name in VISUAL_LINKS[-4:]:
        try:
            frames[name] = pose(buffer.lookup_transform("base_link", name, time_type()))
        except transform_error:
            continue
    data.update("model", {
        "points": [[0, 0, 0], *[_xyz(tf.transform.translation) for tf in transforms]],
        "frames": frames,
    })


def _update_fk(data, goal, future):
    response = future.result()
    if response.error_code.val != 1 or len(response.pose_stamped) != len(ARM_LINKS):
        return
    positions = {name: _xyz(pose.pose.position) for name, pose in zip(response.fk_link_names, response.pose_stamped)}
    if all(name in positions for name in ARM_LINKS):
        data.update("planned_model", {"goal": goal, "points": [[0, 0, 0], *[positions[name] for name in ARM_LINKS]]})


def _update_limits(data, future):
    values = future.result().values
    if not values or not values[0].string_value:
        return
    _read_limits(data, values[0].string_value)


def _read_limits(data, urdf):
    try:
        root = ET.fromstring(urdf)
        limits = {}
        for element in root.findall("joint"):
            name = element.get("name")
            limit = element.find("limit")
            if name in {f"joint{i}" for i in range(1, 7)} and limit is not None:
                limits[name] = [round(math.degrees(float(limit.attrib[side])), 2) for side in ("lower", "upper")]
    except (ET.ParseError, KeyError, ValueError):
        return
    data.update("limits", {"by_joint": limits})


def _read_meshes(data, urdf):
    from ament_index_python.packages import get_package_share_directory

    share = Path(get_package_share_directory("agx_arm_description"))
    for link in ET.fromstring(urdf).findall("link"):
        name = link.get("name")
        if name not in VISUAL_LINKS:
            continue
        for visual in link.findall("visual"):
            mesh = visual.find("geometry/mesh")
            if mesh is None:
                continue
            filename = mesh.get("filename", "")
            prefix = "package://agx_arm_description/"
            if not filename.startswith(prefix):
                continue
            relative = Path(filename.removeprefix(prefix))
            if relative.is_absolute() or ".." in relative.parts or relative.suffix.lower() != ".stl":
                continue
            path = share / relative
            if not path.is_file():
                continue
            origin = visual.find("origin")
            url = f"/mesh/{len(data.meshes)}.stl"
            data.mesh_files[url] = path
            data.meshes.append({
                "link": name, "url": url,
                "xyz": [float(v) for v in (origin.get("xyz", "0 0 0") if origin is not None else "0 0 0").split()],
                "rpy": [float(v) for v in (origin.get("rpy", "0 0 0") if origin is not None else "0 0 0").split()],
                "scale": [float(v) for v in mesh.get("scale", "1 1 1").split()],
            })


def _read_moveit_params(data, path):
    import yaml

    with path.open() as source:
        entries = yaml.load(source, Loader=yaml.BaseLoader)
    for entry in entries.values():
        urdf = entry.get("ros__parameters", {}).get("robot_description")
        if urdf:
            _read_limits(data, urdf)
            _read_meshes(data, urdf)
            return


def _load_log(data, path):
    if not path:
        return
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 65536))
        rows = stream.read().decode("utf-8", errors="replace").splitlines()
    tracked = []
    for line in rows:
        match = LOG_LINE.match(line)
        if match:
            level, stamp, source, message = match.groups()
            tracked.append((source, message, level, float(stamp)))
    for entry in tracked[-35:]:
        data.event(*entry)


def _load_incident(data, path):
    if not path:
        return
    incident = json.loads(path.read_text(encoding="utf-8"))
    data.update("plan", {**incident["plan"], "retained": True})
    for label, item in incident["actions"].items():
        data.action(label, item["goal"], item["code"], item["stamp"])
        data.result(label, item["goal"], item["result"])
        data.event(label, "已存历史结果 · " + item["result"],
                   "ERROR" if item["code"] == 6 else "INFO", item["stamp"])


def _handler(data, page, viewer, preview):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                content, content_type = page, "text/html; charset=utf-8"
            elif path == "/api":
                content, content_type = data.snapshot(), "application/json; charset=utf-8"
            elif path == "/urdf.js":
                content, content_type = viewer, "text/javascript; charset=utf-8"
            elif path == "/hover" and preview:
                content, content_type = preview, "application/json; charset=utf-8"
            elif path in data.mesh_files:
                content, content_type = data.mesh_files[path].read_bytes(), "model/stl"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "public, max-age=600" if path in data.mesh_files else "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8772)
    parser.add_argument("--bind", default="127.0.0.1", help="调试页监听地址")
    parser.add_argument("--moveit-log", type=Path, help="载入板端已有的 MoveIt 日志尾部")
    parser.add_argument("--detector-log", type=Path, help="载入板端已有的 Detector 日志尾部")
    parser.add_argument("--moveit-params", type=Path, help="MoveIt 的启动参数文件，读取模型限位")
    parser.add_argument("--incident", type=Path, help="载入已保存的历史 Action 诊断记录")
    parser.add_argument("--preview", type=Path, help="载入已规划的悬停轨迹供网页回放")
    parser.add_argument("--vision-url", default="", help="现有相机页面 URL")
    args = parser.parse_args()

    import rclpy

    web = Path(__file__).with_name("web")
    page = web.joinpath("ros_debug.html").read_bytes()
    viewer = web.joinpath("ros_urdf.js").read_bytes()
    preview = args.preview.read_bytes() if args.preview else None
    data = Telemetry(args.vision_url)
    _load_log(data, args.moveit_log)
    _load_log(data, args.detector_log)
    _load_incident(data, args.incident)
    if args.moveit_params:
        _read_moveit_params(data, args.moveit_params)
    rclpy.init()
    node = rclpy.create_node("hotpotos_ros_debug")
    try:
        tf_listener = _subscribe(node, data)
        with ThreadingHTTPServer((args.bind, args.port), _handler(data, page, viewer, preview)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            print(f"ROS 2 调试页 http://{args.bind}:{args.port}/", flush=True)
            try:
                rclpy.spin(node)
            finally:
                server.shutdown()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
