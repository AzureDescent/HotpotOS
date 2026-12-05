#!/usr/bin/env python3
"""PiPER-X 只读关节反馈桥（板卡端）。

只调用 piper_sdk 的读取接口（ConnectPort + Get*），
不发送使能、模式切换或任何运动指令，机械臂保持当前位置不动。

HTTP 端点（默认 0.0.0.0:8766）：
    GET /state  -> 最新状态 JSON（供本地可视化或工具轮询）
    GET /        -> 同上（方便浏览器直接打开）

用法（RDK X5 板卡，USB-CAN 模块接在 can1）：
    python3 tools/arm_bridge.py --can can1 --port 8766
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from piper_sdk import C_PiperInterface_V2
except ImportError as exc:  # pragma: no cover
    raise SystemExit(f"piper_sdk 未安装：{exc}（pip3 install --user piper_sdk python-can）")

CTRL_MODE_NAMES = {
    0x00: "STANDBY",
    0x01: "CAN_CTRL",
    0x02: "TEACHING_MODE",
    0x03: "ETHERNET_CONTROL_MODE",
    0x04: "WIFI_CONTROL_MODE",
    0x05: "REMOTE_CONTROL_MODE",
    0x06: "LINKAGE_TEACHING_INPUT_MODE",
    0x07: "OFFLINE_TRAJECTORY_MODE",
    0xFF: "UNKNOWN",
}

ARM_STATUS_NAMES = {
    0x00: "NORMAL",
    0x01: "EMERGENCY_STOP",
    0x02: "NO_SOLUTION",
    0x03: "SINGULARITY_POINT",
    0x04: "TARGET_POS_EXCEEDS_LIMIT",
    0x05: "JOINT_COMMUNICATION_ERR",
    0x06: "JOINT_BRAKE_NOT_RELEASED",
    0x07: "COLLISION_OCCURRED",
    0x08: "OVERSPEED_DURING_TEACHING_DRAG",
    0x09: "JOINT_STATUS_ERR",
    0x0A: "OTHER_ERR",
    0x0B: "TEACHING_RECORD",
    0x0C: "TEACHING_EXECUTION",
    0x0D: "TEACHING_PAUSE",
    0x0E: "MAIN_CONTROLLER_NTC_OVER_TEMPERATURE",
    0x0F: "RELEASE_RESISTOR_NTC_OVER_TEMPERATURE",
    0xFF: "UNKNOWN",
}


class Store:
    """线程安全的“最新一帧状态”。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data = {"ok": False, "message": "等待机械臂反馈"}

    def set(self, data: dict) -> None:
        with self._lock:
            self._data = data

    def get(self) -> dict:
        with self._lock:
            return dict(self._data)


def read_once(piper, can_name: str) -> dict:
    """只读：读取关节、末端位姿、夹爪与状态。"""
    joints = piper.GetArmJointMsgs().joint_state
    end = piper.GetArmEndPoseMsgs().end_pose
    gripper = piper.GetArmGripperMsgs().gripper_state
    status = piper.GetArmStatus().arm_status
    ctrl_mode = int(getattr(status, "ctrl_mode", 0xFF))
    arm_status = int(getattr(status, "arm_status", 0xFF))
    return {
        "ok": True,
        "ts": time.time(),
        "can": can_name,
        "joints_deg": [
            round(joints.joint_1 / 1000.0, 3),
            round(joints.joint_2 / 1000.0, 3),
            round(joints.joint_3 / 1000.0, 3),
            round(joints.joint_4 / 1000.0, 3),
            round(joints.joint_5 / 1000.0, 3),
            round(joints.joint_6 / 1000.0, 3),
        ],
        "end_pose": {
            "x_mm": round(end.X_axis / 1000.0, 3),
            "y_mm": round(end.Y_axis / 1000.0, 3),
            "z_mm": round(end.Z_axis / 1000.0, 3),
            "rx_deg": round(end.RX_axis / 1000.0, 3),
            "ry_deg": round(end.RY_axis / 1000.0, 3),
            "rz_deg": round(end.RZ_axis / 1000.0, 3),
        },
        "gripper": {
            "angle": int(getattr(gripper, "grippers_angle", 0)),
            "effort": int(getattr(gripper, "grippers_effort", 0)),
        },
        "ctrl_mode": ctrl_mode,
        "ctrl_mode_name": CTRL_MODE_NAMES.get(ctrl_mode, "UNKNOWN"),
        "arm_status": arm_status,
        "arm_status_name": ARM_STATUS_NAMES.get(arm_status, "UNKNOWN"),
        "motion_status": int(getattr(status, "motion_status", 0xFF)),
        "teach_status": int(getattr(status, "teach_status", 0xFF)),
        "err_code": int(getattr(status, "err_code", 0)),
        "enabled": [bool(x) for x in piper.GetArmEnableStatus()],
    }


def reader_loop(piper, store: Store, can_name: str, hz: float) -> None:
    period = 1.0 / max(hz, 1.0)
    while True:
        started = time.time()
        try:
            frame = read_once(piper, can_name)
            frame["hz"] = round(1.0 / max(time.time() - started, 1e-6), 1)
        except Exception as exc:  # 单帧失败不退出，保留最后状态并标记
            frame = {"ok": False, "ts": time.time(), "error": str(exc), "can": can_name}
        store.set(frame)
        remaining = period - (time.time() - started)
        if remaining > 0:
            time.sleep(remaining)


class Handler(BaseHTTPRequestHandler):
    store: Store
    can_name = "can1"

    def _send_json(self, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/state"):
            self._send_json(self.store.get())
        elif path == "/health":
            self._send_json({"ok": True, "service": "arm-bridge", "can": self.can_name})
        else:
            self.send_error(404)

    def log_message(self, fmt: str, *args) -> None:  # 静默访问日志
        return


def main() -> int:
    parser = argparse.ArgumentParser(description="PiPER-X read-only feedback bridge")
    parser.add_argument("--can", default="can1", help="CAN 接口名（默认 can1）")
    parser.add_argument("--port", type=int, default=8766, help="HTTP 端口（默认 8766）")
    parser.add_argument("--hz", type=float, default=50.0, help="读取频率（默认 50 Hz）")
    args = parser.parse_args()

    piper = C_PiperInterface_V2(args.can)
    piper.ConnectPort()  # 仅打开 CAN 并开始接收反馈，不发送控制帧
    time.sleep(0.5)

    store = Store()
    threading.Thread(target=reader_loop, args=(piper, store, args.can, args.hz), daemon=True).start()

    Handler.store = store
    Handler.can_name = args.can
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"arm-bridge 只读服务：http://0.0.0.0:{args.port}/state  (CAN {args.can})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
