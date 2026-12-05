#!/usr/bin/env python3
"""RDK X5 passive ROS 2 calibration collector & web console for screen AprilTag hand-eye calibration."""

from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Any

import cv2
from cv_bridge import CvBridge
from geometry_msgs.msg import PoseStamped
import numpy as np
import rclpy
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CameraInfo, Image, JointState
from std_msgs.msg import String

try:
    from .solver import (
        BoardDetection,
        BoardDetector,
        compute_motion_diversity,
        format_handeye_yaml,
        make_T,
        mat_to_rpy_deg,
        rot_angle_deg,
        solve_handeye,
    )
    from .tag_patterns import TargetSpec
except ImportError:
    from solver import (  # type: ignore[no-redef]
        BoardDetection,
        BoardDetector,
        compute_motion_diversity,
        format_handeye_yaml,
        make_T,
        mat_to_rpy_deg,
        rot_angle_deg,
        solve_handeye,
    )
    from tag_patterns import TargetSpec  # type: ignore[no-redef]


CTRL_MODE_NAMES = {
    0x00: "STANDBY",
    0x01: "CAN_CTRL",
    0x02: "TEACHING",
    0x03: "ETHERNET",
    0x04: "WIFI",
    0x07: "OFFLINE_TRAJ",
}
ARM_STATUS_NAMES = {
    0x00: "NORMAL",
    0x01: "EMERGENCY_STOP",
    0x02: "NO_SOLUTION",
    0x03: "SINGULARITY",
    0x04: "TARGET_EXCEED_LIMIT",
    0x05: "JOINT_COMM_ERR",
    0x06: "JOINT_BRAKE_NOT_OPEN",
    0x07: "COLLISION",
    0x08: "TEACH_OVERSPEED",
    0x09: "JOINT_STATUS_ABNORMAL",
}


def _stamp_sec(stamp) -> float:
    return float(stamp.sec) + float(stamp.nanosec) * 1e-9


def _draw_overlay(
    bgr: np.ndarray,
    det: BoardDetection | None,
    K: np.ndarray | None,
    D: np.ndarray | None,
    arm_steady: bool,
    min_tags: int,
) -> np.ndarray:
    vis = bgr.copy()
    if det is not None:
        for tid, pts_list in det.corners_by_id.items():
            pts = np.asarray(pts_list, dtype=np.int32).reshape(4, 2)
            cv2.polylines(vis, [pts], True, (0, 220, 90), 2, cv2.LINE_AA)
            cx, cy = int(pts[:, 0].mean()), int(pts[:, 1].mean())
            cv2.putText(
                vis,
                f"#{tid}",
                (cx - 14, cy + 5),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 255, 255),
                2,
                cv2.LINE_AA,
            )
        if K is not None and D is not None:
            rv, _ = cv2.Rodrigues(det.T_cam_board[:3, :3])
            tv = det.T_cam_board[:3, 3].reshape(3, 1)
            cv2.drawFrameAxes(vis, K, D, rv, tv, 0.06, 2)
        z_mm = float(det.T_cam_board[2, 3] * 1000.0)
        color = (0, 220, 90) if len(det.tag_ids) >= min_tags else (0, 180, 255)
        cv2.putText(
            vis,
            f"tags={det.tag_ids} Z={z_mm:.1f}mm rmse={det.reproj_rmse_px:.2f}px",
            (12, 26),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            color,
            2,
            cv2.LINE_AA,
        )
    else:
        cv2.putText(
            vis,
            "No calibration board detected",
            (12, 26),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (80, 80, 240),
            2,
            cv2.LINE_AA,
        )

    steady_txt = "ARM: STEADY" if arm_steady else "ARM: MOVING"
    steady_col = (0, 220, 90) if arm_steady else (0, 165, 255)
    cv2.putText(
        vis,
        steady_txt,
        (12, vis.shape[0] - 14),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        steady_col,
        2,
        cv2.LINE_AA,
    )
    return vis


class ScreenCalibNode(Node):
    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__("hotpotos_screen_calib")

        self.spec = TargetSpec.load(args.spec)
        self.min_tags = args.min_tags if args.min_tags > 0 else (1 if self.spec.layout == "1x1" else 2)
        self.detector = BoardDetector(self.spec, max_reproj_px=args.max_reproj_px)
        self.session_dir = Path(args.data_dir) / f"session_{datetime.now():%Y%m%d_%H%M%S}"
        self.deploy_path = Path(args.deploy_yaml)
        self.preview_period = 1.0 / max(args.preview_hz, 0.5)
        self.bridge = CvBridge()

        self._lock = threading.Lock()
        self._capture_lock = threading.Lock()
        self._K: np.ndarray | None = None
        self._D: np.ndarray | None = None
        self._latest_img: tuple[float, Any] | None = None
        self._flange_hist: deque[tuple[float, np.ndarray, list[float]]] = deque(maxlen=3000)
        self._joints: list[float] = []
        self._latest_flange: dict[str, Any] | None = None
        self._arm_status: dict[str, Any] | None = None

        self._stream_clients = 0
        self._last_preview_t = 0.0
        self._preview_jpeg: bytes | None = None
        self._last_det: dict[str, Any] | None = None

        self.samples: list[dict[str, Any]] = []
        self.calibration: dict[str, Any] | None = None
        self._next_idx = 0

        group = ReentrantCallbackGroup()
        img_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.BEST_EFFORT,
        )
        self.create_subscription(
            CameraInfo, "/camera/color/camera_info", self._on_info, 10, callback_group=group
        )
        self.create_subscription(
            Image, "/camera/color/image_raw", self._on_image, img_qos, callback_group=group
        )
        self.create_subscription(
            PoseStamped, "/arm/flange_pose", self._on_flange, 20, callback_group=group
        )
        self.create_subscription(
            JointState, "/arm/joint_states", self._on_joints, 20, callback_group=group
        )
        self.create_subscription(
            String, "/arm/status", self._on_status, 10, callback_group=group
        )
        self.create_timer(self.preview_period, self._preview_tick, callback_group=group)

        self.get_logger().info(
            f"ScreenCalib ready: {self.spec.family} {self.spec.layout} "
            f"tag={self.spec.tag_width_m*1000:.2f}mm min_tags={self.min_tags} "
            f"session={self.session_dir}"
        )

    # ------------------------------ ROS callbacks ------------------------------
    def _on_info(self, msg: CameraInfo) -> None:
        K = np.array(msg.k, dtype=np.float64).reshape(3, 3)
        D = np.array(msg.d, dtype=np.float64)
        with self._lock:
            self._K = K
            self._D = D

    def _on_image(self, msg: Image) -> None:
        stamp = _stamp_sec(msg.header.stamp)
        with self._lock:
            self._latest_img = (stamp, msg)

    def _on_joints(self, msg: JointState) -> None:
        if len(msg.position) >= 6:
            with self._lock:
                self._joints = [float(v) for v in msg.position[:6]]

    def _on_status(self, msg: String) -> None:
        try:
            raw = json.loads(msg.data)
        except Exception:
            return
        cm = int(raw.get("ctrl_mode", 0xFF))
        ast = int(raw.get("arm_status", 0xFF))
        parsed = {
            "ctrl_mode": cm,
            "ctrl_mode_name": CTRL_MODE_NAMES.get(cm, f"0x{cm:02x}"),
            "arm_status": ast,
            "arm_status_name": ARM_STATUS_NAMES.get(ast, f"0x{ast:02x}"),
            "execute_real": bool(raw.get("execute_real", False)),
            "busy": bool(raw.get("busy", False)),
            "estop": bool(raw.get("estop", False)),
        }
        with self._lock:
            self._arm_status = parsed

    def _on_flange(self, msg: PoseStamped) -> None:
        p, q = msg.pose.position, msg.pose.orientation
        T = make_T([p.x, p.y, p.z], [q.x, q.y, q.z, q.w])
        stamp = _stamp_sec(msg.header.stamp)
        with self._lock:
            self._latest_flange = {
                "xyz_mm": [round(float(v) * 1000.0, 2) for v in (p.x, p.y, p.z)],
                "rpy_deg": [round(v, 2) for v in mat_to_rpy_deg(T[:3, :3])],
                "T": T.tolist(),
                "stamp": stamp,
            }
            self._flange_hist.append((stamp, T, list(self._joints)))

    # ------------------------------ Helpers ------------------------------
    def _is_arm_steady(self, window_s: float = 0.35) -> tuple[bool, float, float]:
        with self._lock:
            hist = list(self._flange_hist)
        if len(hist) < 2:
            return False, 999.0, 999.0
        latest_t, latest_T, _ = hist[-1]
        if time.time() - latest_t > 1.0 and abs(latest_t - hist[-2][0]) > 0.5:
            # Handle ROS clock vs wall clock cleanly by comparing within ROS stamps only
            pass
        recent = [item for item in hist if (latest_t - item[0]) <= window_s]
        if len(recent) < 2:
            recent = hist[-2:]
        max_pos = max(float(np.linalg.norm(item[1][:3, 3] - latest_T[:3, 3]) * 1000.0) for item in recent)
        max_rot = max(rot_angle_deg(latest_T[:3, :3].T @ item[1][:3, :3]) for item in recent)
        return (max_pos <= 1.5 and max_rot <= 0.8), max_pos, max_rot

    def _preview_tick(self) -> None:
        with self._lock:
            has_clients = self._stream_clients > 0
            img_item = self._latest_img
            K, D = self._K, self._D
        if img_item is None or K is None or D is None:
            return
        if not has_clients and (time.monotonic() - self._last_preview_t) < 1.0:
            return
        self._last_preview_t = time.monotonic()
        stamp, msg = img_item
        try:
            bgr = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        except Exception:
            return
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        det = self.detector.detect(gray, K, D, min_tags=1)
        steady, _, _ = self._is_arm_steady()
        with self._lock:
            self._last_det = (
                {
                    "ok": True,
                    "stamp": stamp,
                    "tag_ids": det.tag_ids,
                    "z_mm": round(float(det.T_cam_board[2, 3] * 1000.0), 1),
                    "reproj_rmse_px": round(det.reproj_rmse_px, 2),
                }
                if det is not None
                else {"ok": False, "stamp": stamp}
            )
        if has_clients:
            vis = _draw_overlay(bgr, det, K, D, steady, self.min_tags)
            ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
            if ok:
                with self._lock:
                    self._preview_jpeg = buf.tobytes()

    # ------------------------------ API actions ------------------------------
    def capture(self, force: bool = False) -> tuple[bool, str]:
        with self._capture_lock:
            with self._lock:
                K, D = self._K, self._D
                prev_stamp = self._latest_img[0] if self._latest_img else 0.0
            if K is None or D is None:
                return False, "尚未收到相机内参 /camera/color/camera_info"

            # Wait briefly for a fresh frame so motion blur from just-stopped arm is flushed
            deadline = time.monotonic() + 0.8
            img_item = None
            while time.monotonic() < deadline:
                with self._lock:
                    cand = self._latest_img
                if cand is not None and cand[0] > prev_stamp:
                    img_item = cand
                    break
                time.sleep(0.02)
            if img_item is None:
                with self._lock:
                    img_item = self._latest_img
            if img_item is None:
                return False, "未收到图像帧 /camera/color/image_raw"

            img_stamp, msg = img_item
            bgr = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            det = self.detector.detect(gray, K, D, min_tags=self.min_tags)
            if det is None:
                det_any = self.detector.detect(gray, K, D, min_tags=1)
                if det_any is not None:
                    return (
                        False,
                        f"仅检测到 {len(det_any.tag_ids)} 个 Tag {det_any.tag_ids}（需要 >= {self.min_tags} 个），请调整距离或视角",
                    )
                return False, "当前帧未检测到有效的标定板 Tag（或重投影误差超限）"
            if det.ambiguous:
                return False, "单 Tag 存在平面翻转歧义，请倾斜镜头或使用多 Tag 视图"

            steady, max_pos, max_rot = self._is_arm_steady()
            if not force and not steady:
                return (
                    False,
                    f"机械臂尚未停稳（抖动 {max_pos:.2f} mm / {max_rot:.2f}°），请松手停稳半秒再采",
                )

            with self._lock:
                hist = list(self._flange_hist)
            if not hist:
                return False, "未收到 /arm/flange_pose"
            nearest = min(hist, key=lambda it: abs(it[0] - img_stamp))
            dt_ms = abs(nearest[0] - img_stamp) * 1000.0
            if dt_ms > 150.0:
                return False, f"图像与机械臂法兰时间戳差过大（{dt_ms:.0f} ms > 150 ms）"

            idx = self._next_idx
            self._next_idx += 1
            self.session_dir.mkdir(parents=True, exist_ok=True)
            img_name = f"frame_{idx:03d}.png"
            ov_name = f"overlay_{idx:03d}.jpg"
            cv2.imwrite(str(self.session_dir / img_name), bgr)
            vis = _draw_overlay(bgr, det, K, D, steady, self.min_tags)
            cv2.imwrite(str(self.session_dir / ov_name), vis)

            flange_T = nearest[1]
            sample = {
                "index": idx,
                "enabled": True,
                "time": datetime.now().isoformat(timespec="seconds"),
                "img_stamp": img_stamp,
                "flange_stamp": nearest[0],
                "sync_dt_ms": round(dt_ms, 2),
                "joints_rad": list(nearest[2]),
                "flange": {
                    "xyz_mm": [round(float(v) * 1000.0, 2) for v in flange_T[:3, 3]],
                    "rpy_deg": [round(v, 2) for v in mat_to_rpy_deg(flange_T[:3, :3])],
                    "T": flange_T.tolist(),
                },
                "target": {
                    "T": det.T_cam_board.tolist(),
                    "z_mm": round(float(det.T_cam_board[2, 3] * 1000.0), 2),
                    "tag_ids": det.tag_ids,
                    "reproj_rmse_px": round(det.reproj_rmse_px, 3),
                    "reproj_max_px": round(det.reproj_max_px, 3),
                },
                "corners_by_id": {str(k): v for k, v in det.corners_by_id.items()},
                "image": img_name,
            }
            (self.session_dir / f"sample_{idx:03d}.json").write_text(
                json.dumps(sample, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self.samples.append(sample)
            self.calibration = None
            return (
                True,
                f"已采集 #{idx}（共 {len(self.samples)} 组）：tags={det.tag_ids} Z={sample['target']['z_mm']:.1f}mm rmse={det.reproj_rmse_px:.2f}px dt={dt_ms:.1f}ms",
            )

    def solve(self, method: str = "Auto", auto_reject: bool = True) -> tuple[bool, str]:
        with self._lock:
            K, D = self._K, self._D
            samples = list(self.samples)
        try:
            res = solve_handeye(
                samples,
                method=method,
                auto_reject_outliers=auto_reject,
                use_bundle_adjustment=True,
                K=K,
                D=D,
                spec=self.spec,
            )
        except Exception as exc:
            return False, f"解算失败：{exc}"

        yaml_text = format_handeye_yaml(res, spec=self.spec, session_name=self.session_dir.name)
        res["yaml_text"] = yaml_text
        self.calibration = res
        return True, (
            f"解算完成 ({res['method']})：保留 {res['samples_kept']}/{res['samples_enabled']}，"
            f"均值离散 {res['target_spread_mean_mm']} mm / {res['target_spread_mean_deg']}°，"
            f"LOOCV={res['loocv_pos_mm']} mm / {res['loocv_rot_deg']}°，"
            f"BA RMSE={res['reproj_rmse_px']} px"
        )

    def save(self, deploy: bool = False) -> tuple[bool, str]:
        if not self.calibration:
            return False, "请先执行解算"
        self.session_dir.mkdir(parents=True, exist_ok=True)
        yaml_text = self.calibration["yaml_text"]
        out_local = self.session_dir / "handeye.yaml"
        out_local.write_text(yaml_text, encoding="utf-8")
        (self.session_dir / "solve_report.json").write_text(
            json.dumps(self.calibration, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        msg = f"已保存至 {out_local}"
        if deploy:
            self.deploy_path.parent.mkdir(parents=True, exist_ok=True)
            if self.deploy_path.is_file():
                bak = self.deploy_path.with_name(
                    f"{self.deploy_path.name}.bak.{datetime.now():%Y%m%d_%H%M%S}"
                )
                shutil.copy2(self.deploy_path, bak)
                msg += f"；已备份旧配置到 {bak.name}"
            self.deploy_path.write_text(yaml_text, encoding="utf-8")
            msg += f" 并部署到 {self.deploy_path}"
        return True, msg

    def toggle_sample(self, index: int, enabled: bool) -> tuple[bool, str]:
        for s in self.samples:
            if s["index"] == index:
                s["enabled"] = bool(enabled)
                self.calibration = None
                return True, f"样本 #{index} 已{'启用' if enabled else '禁用'}"
        return False, f"未找到样本 #{index}"

    def delete_sample(self, index: int) -> tuple[bool, str]:
        before = len(self.samples)
        self.samples = [s for s in self.samples if s["index"] != index]
        if len(self.samples) == before:
            return False, f"未找到样本 #{index}"
        self.calibration = None
        return True, f"已删除样本 #{index}"

    def reset_session(self) -> tuple[bool, str]:
        self.samples.clear()
        self.calibration = None
        self._next_idx = 0
        self.session_dir = self.session_dir.parent / f"session_{datetime.now():%Y%m%d_%H%M%S}"
        return True, "已清空样本并开启新会话"

    def state(self) -> dict[str, Any]:
        steady, _, _ = self._is_arm_steady()
        with self._lock:
            flange = dict(self._latest_flange) if self._latest_flange else None
            arm_status = dict(self._arm_status) if self._arm_status else None
            last_det = dict(self._last_det) if self._last_det else None
            K_ok = self._K is not None
        enabled_T = [
            np.asarray(s["flange"]["T"], dtype=np.float64)
            for s in self.samples
            if s.get("enabled", True)
        ]
        diversity = compute_motion_diversity(enabled_T) if len(enabled_T) >= 2 else None
        return {
            "ok": True,
            "camera_info_ok": K_ok,
            "min_tags": self.min_tags,
            "spec": self.spec.to_dict(),
            "session_dir": str(self.session_dir),
            "arm_status": arm_status,
            "arm_steady": steady,
            "flange": (
                {"xyz_mm": flange["xyz_mm"], "rpy_deg": flange["rpy_deg"]}
                if flange
                else None
            ),
            "last_det": last_det,
            "diversity": diversity,
            "samples": [
                {
                    "index": s["index"],
                    "enabled": s.get("enabled", True),
                    "tag_ids": s["target"]["tag_ids"],
                    "z_mm": s["target"]["z_mm"],
                    "reproj_rmse_px": s["target"]["reproj_rmse_px"],
                }
                for s in self.samples
            ],
            "calibration": self.calibration,
        }


# ----------------------------------------------------------------------
# HTTP Server
# ----------------------------------------------------------------------
def make_handler(node: ScreenCalibNode, ui_html: bytes):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt, *_args) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or "0")
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def do_GET(self) -> None:
            if self.path == "/" or self.path.startswith("/?"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(ui_html)))
                self.end_headers()
                self.wfile.write(ui_html)
                return
            if self.path == "/api/state":
                self._send_json(200, node.state())
                return
            if self.path == "/stream.mjpg":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                with node._lock:
                    node._stream_clients += 1
                try:
                    while rclpy.ok():
                        with node._lock:
                            jpg = node._preview_jpeg
                        if jpg:
                            self.wfile.write(
                                b"--frame\r\nContent-Type: image/jpeg\r\n"
                                + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                                + jpg
                                + b"\r\n"
                            )
                        time.sleep(node.preview_period)
                except Exception:
                    pass
                finally:
                    with node._lock:
                        node._stream_clients = max(0, node._stream_clients - 1)
                return
            self._send_json(404, {"ok": False, "message": "not found"})

        def do_POST(self) -> None:
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"ok": False, "message": f"bad json: {exc}"})
                return
            if self.path == "/api/capture":
                ok, msg = node.capture(force=bool(body.get("force", False)))
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/api/solve":
                ok, msg = node.solve(
                    method=str(body.get("method", "Auto")),
                    auto_reject=bool(body.get("auto_reject", True)),
                )
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/api/save":
                ok, msg = node.save(deploy=bool(body.get("deploy", False)))
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/api/toggle":
                ok, msg = node.toggle_sample(int(body["index"]), bool(body["enabled"]))
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/api/delete":
                ok, msg = node.delete_sample(int(body["index"]))
                self._send_json(200, {"ok": ok, "message": msg})
            elif self.path == "/api/reset":
                ok, msg = node.reset_session()
                self._send_json(200, {"ok": ok, "message": msg})
            else:
                self._send_json(404, {"ok": False, "message": "not found"})

    return Handler


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description="Screen-AprilTag Hand-Eye calibration collector.")
    p.add_argument("--spec", type=Path, default=here / "target_spec.json")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8780)
    p.add_argument("--preview-hz", type=float, default=4.0)
    p.add_argument("--min-tags", type=int, default=0, help="0 = auto (2 for multi-tag, 1 for 1x1)")
    p.add_argument("--max-reproj-px", type=float, default=2.0)
    p.add_argument(
        "--data-dir",
        type=Path,
        default=Path.home() / "Workspace" / "HotPotter" / "calib" / "screen_sessions",
    )
    p.add_argument(
        "--deploy-yaml",
        type=Path,
        default=Path.home() / "Workspace" / "HotPotter" / "calib" / "config" / "handeye.yaml",
    )
    p.add_argument("--oneshot-check", action="store_true", help="Wait for live camera+arm and print status")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ui_path = Path(__file__).resolve().parent / "web_ui.html"
    ui_html = ui_path.read_bytes() if ui_path.is_file() else b"<h1>Missing web_ui.html</h1>"

    rclpy.init(args=None)
    node = ScreenCalibNode(args)
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)

    if args.oneshot_check:
        spin_t = threading.Thread(target=executor.spin, daemon=True)
        spin_t.start()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            st = node.state()
            if st["camera_info_ok"] and st["flange"] is not None and st["last_det"] is not None:
                break
            time.sleep(0.1)
        print(json.dumps(node.state(), indent=2, ensure_ascii=False))
        executor.shutdown()
        spin_t.join(timeout=1.0)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        return 0

    server = ThreadingHTTPServer((args.host, args.port), make_handler(node, ui_html))
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    node.get_logger().info(f"Web UI listening on http://{args.host}:{args.port}")

    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        server.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
