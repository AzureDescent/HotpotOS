#!/usr/bin/env python3
"""PiPER-X 零点标定分步工具（会发控制指令，非只读）。

按官方流程逐电机执行：失能 -> 手动摆到零点位置 -> 设当前位置为 0 -> 恢复使能。
本工具不发送任何运动(JointCtrl/MotionCtrl 位移)指令。

子命令（RDK X5 板卡，USB-CAN 在 can1）：
    python3 tools/arm_zero_step.py --can can1 status             # 只读打印关节/状态
    python3 tools/arm_zero_step.py --can can1 mode-can           # 切 CAN 指令控制模式（standby -> CAN，不动）
    python3 tools/arm_zero_step.py --can can1 disable 2          # 失能 2 号电机
    python3 tools/arm_zero_step.py --can can1 set-zero 2         # 当前位置设为 2 号电机零点（0x475, 0xAE）
    python3 tools/arm_zero_step.py --can can1 enable 2           # 使能 2 号电机
    python3 tools/arm_zero_step.py --can can1 set-all-zero       # 全部电机当前位置设零（谨慎）
"""
from __future__ import annotations

import argparse
import json
import time

from piper_sdk import C_PiperInterface_V2

CTRL = {0x00: "STANDBY", 0x01: "CAN_CTRL", 0x02: "TEACHING_MODE", 0x03: "ETHERNET",
        0x04: "WIFI", 0x05: "REMOTE", 0x06: "LINKAGE_TEACHING", 0x07: "OFFLINE_TRAJECTORY"}


def snapshot(piper) -> dict:
    j = piper.GetArmJointMsgs().joint_state
    s = piper.GetArmStatus().arm_status
    return {
        "joints_deg": [round(x / 1000.0, 3) for x in
                       (j.joint_1, j.joint_2, j.joint_3, j.joint_4, j.joint_5, j.joint_6)],
        "enabled": [bool(x) for x in piper.GetArmEnableStatus()],
        "ctrl_mode": CTRL.get(int(getattr(s, "ctrl_mode", 0xFF)), "?"),
        "arm_status": int(getattr(s, "arm_status", 0xFF)),
        "motion_status": int(getattr(s, "motion_status", 0xFF)),
        "err_code": int(getattr(s, "err_code", 0)),
    }


def main() -> int:
    p = argparse.ArgumentParser(description="PiPER-X zero calibration step tool")
    p.add_argument("--can", default="can1")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "mode-can"):
        sub.add_parser(name)
    for name in ("disable", "set-zero", "enable"):
        s = sub.add_parser(name)
        s.add_argument("n", type=int, choices=range(1, 8), help="电机序号 1-6，7=全部")
    sub.add_parser("set-all-zero")
    args = p.parse_args()

    piper = C_PiperInterface_V2(args.can)
    piper.ConnectPort()
    time.sleep(0.8)

    before = snapshot(piper)
    print("before:", json.dumps(before, ensure_ascii=False))

    if args.cmd == "status":
        return 0
    if args.cmd == "mode-can":
        piper.ModeCtrl(0x00, 0x01, 30, 0x00)   # 待机
        time.sleep(0.3)
        piper.ModeCtrl(0x01, 0x01, 30, 0x00)   # CAN 指令控制
        time.sleep(0.6)
    elif args.cmd == "disable":
        piper.DisableArm(args.n)
        time.sleep(0.6)
    elif args.cmd == "set-zero":
        piper.JointConfig(args.n, 0xAE)        # 0x475：当前位置设为 0
        time.sleep(0.6)
    elif args.cmd == "enable":
        piper.EnableArm(args.n)
        time.sleep(0.6)
    elif args.cmd == "set-all-zero":
        piper.JointConfig(7, 0xAE)
        time.sleep(0.6)

    after = snapshot(piper)
    print("after: ", json.dumps(after, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
