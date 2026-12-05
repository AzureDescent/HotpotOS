#!/usr/bin/env python3
"""安全回零：低速 MOVE J 让机械臂回到全零点姿态（会动机械臂！）。

默认 dry-run：只读并打印计划，不发运动指令。
加 --confirm 才真正运动；Ctrl+C 会发送急停(0x150)。

用法（RDK X5 板卡）：
    python3 tools/arm_go_zero.py --can can1                 # 只读预演
    python3 tools/arm_go_zero.py --can can1 --speed 10 --confirm

急停后的恢复：发送 EmergencyStop(0x02) 恢复，再重新使能两次。
"""
from __future__ import annotations

import argparse
import time

from piper_sdk import C_PiperInterface_V2

NAMES = ["J1", "J2", "J3", "J4", "J5", "J6"]


def joints_deg(piper) -> list[float]:
    j = piper.GetArmJointMsgs().joint_state
    return [x / 1000.0 for x in (j.joint_1, j.joint_2, j.joint_3,
                                 j.joint_4, j.joint_5, j.joint_6)]


def motor_limits(piper):
    """固件限位（0.1° 单位）→ [(min_deg, max_deg) x 6]。"""
    try:
        r = piper.GetAllMotorAngleLimitMaxSpd().all_motor_angle_limit_max_spd
        return [(r.motor[i].min_angle_limit / 10.0, r.motor[i].max_angle_limit / 10.0)
                for i in range(1, 7)]
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="PiPER-X safe go-to-zero (MOVE J)")
    ap.add_argument("--can", default="can1")
    ap.add_argument("--speed", type=int, default=10, help="速度百分比 1-100（默认 10）")
    ap.add_argument("--timeout", type=float, default=45.0, help="到达零位超时秒数")
    ap.add_argument("--confirm", action="store_true",
                    help="确认现场安全后才加，真正发送运动指令")
    args = ap.parse_args()
    speed = max(1, min(100, args.speed))

    piper = C_PiperInterface_V2(args.can)
    piper.ConnectPort()
    time.sleep(1.0)

    st = piper.GetArmStatus().arm_status
    cur = joints_deg(piper)
    print("当前关节角:", [round(x, 2) for x in cur])
    print("目标关节角: [0, 0, 0, 0, 0, 0]")
    print("单关节最大位移: %.1f°" % max(abs(x) for x in cur))
    print("状态: arm_status=%s err_code=%s" % (st.arm_status, getattr(st, "err_code", "?")))

    lim = motor_limits(piper)
    if lim:
        print("固件限位:", " ".join(f"{n}[{lo:.0f},{hi:.0f}]" for n, (lo, hi) in zip(NAMES, lim)))
        out = [f"{n} {v:.1f}° 超出 [{lo:.0f},{hi:.0f}]"
               for n, v, (lo, hi) in zip(NAMES, cur, lim) if v < lo - 0.5 or v > hi + 0.5]
        if out:
            print("⚠ 当前有读数超出固件限位:", "; ".join(out))
            print("  说明零点/限位可能不一致，建议先核对再运动。")

    if st.arm_status != 0:
        print("✗ 机械臂状态异常，拒绝运动。")
        return 1
    if not args.confirm:
        print("\ndry-run：未发送任何运动指令。")
        print("确认工作区清空、底座固定、手在电源开关旁后，执行：")
        print(f"  python3 tools/arm_go_zero.py --can {args.can} --speed {speed} --confirm")
        return 0

    print(f"\n开始回零：MOVE J，速度 {speed}% ，Ctrl+C 急停")
    t0 = time.time()
    while not piper.EnablePiper():
        if time.time() - t0 > 5.0:
            print("✗ 使能超时，放弃。")
            return 1
        time.sleep(0.05)
    time.sleep(0.3)
    piper.ModeCtrl(0x01, 0x01, speed, 0x00)   # CAN 指令控制 + MOVE J + 速度
    time.sleep(0.3)

    try:
        piper.JointCtrl(0, 0, 0, 0, 0, 0)      # 单位 0.001°
        deadline = time.time() + args.timeout
        while time.time() < deadline:
            st = piper.GetArmStatus().arm_status
            cur = joints_deg(piper)
            if st.arm_status != 0:
                print("\n✗ 运动中状态异常:", st.arm_status, "→ 急停")
                piper.EmergencyStop(0x01)
                return 1
            if max(abs(x) for x in cur) < 1.0:
                print("✓ 已到达零位:", [round(x, 2) for x in cur])
                return 0
            print("  …", [round(x, 1) for x in cur], end="\r", flush=True)
            time.sleep(0.2)
        print("\n✗ 超时未到零位:", [round(x, 2) for x in cur], "→ 急停")
        piper.EmergencyStop(0x01)
        return 1
    except KeyboardInterrupt:
        print("\n✗ 手动中断 → 急停")
        piper.EmergencyStop(0x01)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
