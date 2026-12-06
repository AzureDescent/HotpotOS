#!/usr/bin/env bash
# 自动检测并拉起 PiPER 的 USB-CAN 模块（candleLight / gs_usb）。
# 只动 gs_usb 的 USB2CAN 接口，不碰板载 CAN 或非 CAN 设备。
#
# 用法：
#   sudo bash tools/can_up.sh                # 自动检测，1 Mbps
#   sudo bash tools/can_up.sh --allow-absent # 开机/监听模式：未插设备时返回 0
#   sudo BITRATE=500000 bash tools/can_up.sh
#   sudo bash tools/can_up.sh can0           # 指定接口名
set -euo pipefail

BITRATE="${BITRATE:-1000000}"
TXQUEUELEN="${TXQUEUELEN:-1000}"
WAIT_S="${WAIT_S:-8}"
ALLOW_ABSENT=0
TARGET_IFACE=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --allow-absent)
            ALLOW_ABSENT=1
            shift
            ;;
        -*)
            echo "未知参数: $1" >&2
            exit 2
            ;;
        *)
            TARGET_IFACE="$1"
            shift
            ;;
    esac
done

# 防止开机脚本、systemd 监听进程与 udev 规则并发配置同一接口
exec 9>/run/hotpotos-can.lock 2>/dev/null || true
flock 9 2>/dev/null || true

iface_driver() {
    local iface="$1" drv_link=""
    if [ -L "/sys/class/net/${iface}/device/driver" ]; then
        drv_link=$(readlink -f "/sys/class/net/${iface}/device/driver" 2>/dev/null || true)
        if [ -n "$drv_link" ]; then
            basename "$drv_link"
            return 0
        fi
    fi
    ethtool -i "$iface" 2>/dev/null | awk -F': ' '/^driver:/{print $2}'
}

is_usb2can_iface() {
    local iface="$1" drv="" modalias=""
    [ -e "/sys/class/net/${iface}" ] || return 1
    drv=$(iface_driver "$iface")
    if [ "$drv" = "gs_usb" ]; then
        return 0
    fi
    if [ -r "/sys/class/net/${iface}/device/modalias" ]; then
        modalias=$(cat "/sys/class/net/${iface}/device/modalias" 2>/dev/null || true)
        case "$modalias" in
            usb:v1D50p606F*) return 0 ;;
        esac
    fi
    return 1
}

find_usb_can() {
    local n iface
    for n in /sys/class/net/can*; do
        [ -e "$n" ] || continue
        iface=$(basename "$n")
        if is_usb2can_iface "$iface"; then
            echo "$iface"
        fi
    done
}

is_up_at_bitrate() {
    local iface="$1"
    ip -br link show "$iface" 2>/dev/null | grep -q ' UP ' || return 1
    ip -details link show "$iface" 2>/dev/null | grep -q "bitrate ${BITRATE} "
}

configure_iface() {
    local iface="$1"
    if ! is_usb2can_iface "$iface"; then
        echo "跳过非 USB2CAN 接口：$iface (driver=$(iface_driver "$iface"))" >&2
        return 1
    fi
    if is_up_at_bitrate "$iface"; then
        local cur_qlen=""
        cur_qlen=$(cat "/sys/class/net/${iface}/tx_queue_len" 2>/dev/null || true)
        if [ -n "$cur_qlen" ] && [ "$cur_qlen" != "$TXQUEUELEN" ]; then
            ip link set "$iface" txqueuelen "$TXQUEUELEN" 2>/dev/null || true
        fi
        echo "$iface 已就绪：UP ${BITRATE} bps (txqueuelen=${TXQUEUELEN})"
    else
        ip link set "$iface" down 2>/dev/null || true
        ip link set "$iface" type can bitrate "$BITRATE"
        ip link set "$iface" txqueuelen "$TXQUEUELEN" 2>/dev/null || true
        ip link set "$iface" up
        echo "$iface 已配置：UP ${BITRATE} bps (txqueuelen=${TXQUEUELEN})"
    fi
    ip -details link show "$iface" | sed -n '1p;3p'
}

if [ -n "$TARGET_IFACE" ]; then
    configure_iface "$TARGET_IFACE"
    exit 0
fi

# 没找到 USB-CAN 接口时，尝试加载 gs_usb 并短暂等待枚举
if [ -z "$(find_usb_can)" ]; then
    modprobe gs_usb 2>/dev/null || true
    for _ in $(seq 1 "$WAIT_S"); do
        [ -n "$(find_usb_can)" ] && break
        sleep 1
    done
fi

IFACES=$(find_usb_can)
if [ -z "$IFACES" ]; then
    if [ "$ALLOW_ABSENT" -eq 1 ]; then
        echo "未发现 USB-CAN 设备（gs_usb），等待后续热插拔接入。"
        exit 0
    fi
    echo "错误：未发现 USB-CAN 设备（gs_usb）。" >&2
    echo "  检查：lsusb 是否出现 1d50:606f candleLight；USB 是否插紧" >&2
    exit 1
fi

for iface in $IFACES; do
    configure_iface "$iface"
done
