#!/usr/bin/env bash
# 自动检测并拉起 PiPER 的 USB-CAN 模块（candleLight / gs_usb）。
# 只动 gs_usb 的接口，不碰板载 can0（m_can）。
#
# 用法：
#   sudo bash tools/can_up.sh            # 自动检测，1 Mbps
#   sudo BITRATE=500000 bash tools/can_up.sh
#   sudo bash tools/can_up.sh can1       # 指定接口名
#
# 建议所有 piper_sdk 程序运行前先执行本脚本（幂等，可重复运行）。
set -euo pipefail

BITRATE="${BITRATE:-1000000}"
WAIT_S="${WAIT_S:-10}"

find_usb_can() {
    local n iface drv
    for n in /sys/class/net/can*; do
        [ -e "$n" ] || continue
        iface=$(basename "$n")
        drv=$(ethtool -i "$iface" 2>/dev/null | awk -F': ' '/^driver:/{print $2}')
        if [ "$drv" = "gs_usb" ]; then
            echo "$iface"
        fi
    done
}

is_up_at_bitrate() {
    local iface="$1"
    ip -br link show "$iface" 2>/dev/null | grep -q ' UP ' || return 1
    ip -details link show "$iface" 2>/dev/null | grep -q "bitrate ${BITRATE} "
}

# 1) 没找到 USB-CAN 接口时，尝试加载 gs_usb 并等待枚举
if [ -z "$(find_usb_can)" ]; then
    modprobe gs_usb 2>/dev/null || true
    for _ in $(seq 1 "$WAIT_S"); do
        [ -n "$(find_usb_can)" ] && break
        sleep 1
    done
fi

# 2) 选择接口：命令行参数优先，否则取第一个 gs_usb 接口
IFACE="${1:-}"
if [ -z "$IFACE" ]; then
    IFACE=$(find_usb_can | head -n1)
fi
if [ -z "$IFACE" ]; then
    echo "错误：未发现 USB-CAN 设备（gs_usb）。" >&2
    echo "  检查：lsusb 是否出现 1d50:606f candleLight；USB 是否插紧" >&2
    exit 1
fi

# 3) 幂等配置
if is_up_at_bitrate "$IFACE"; then
    echo "$IFACE 已就绪：UP ${BITRATE} bps（无需改动）"
else
    ip link set "$IFACE" down 2>/dev/null || true
    ip link set "$IFACE" type can bitrate "$BITRATE"
    ip link set "$IFACE" up
    echo "$IFACE 已配置：UP ${BITRATE} bps"
fi

ip -details link show "$IFACE" | sed -n '1p;3p'
