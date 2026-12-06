#!/usr/bin/env bash
# HotpotOS USB2CAN 开机初始化与 USB 热插拔监听进程。
# 1. 启动时执行一次 can_up.sh（开机配置）
# 2. 持续监听 udev USB/net 变化，判断是否为 USB2CAN (gs_usb / 1d50:606f)，确认后再执行 CAN UP。
set -euo pipefail

CAN_UP="${CAN_UP:-/usr/local/bin/can_up.sh}"

log() {
    echo "[hotpotos-can] $*"
}

sys_attr() {
    local dir="$1" attr="$2"
    [ -r "${dir}/${attr}" ] && cat "${dir}/${attr}" 2>/dev/null || true
}

is_usb2can_sysdir() {
    local dir="$1" drv="" vid="" pid=""
    [ -d "$dir" ] || return 1

    if [ -L "${dir}/driver" ]; then
        drv=$(basename "$(readlink -f "${dir}/driver" 2>/dev/null || true)" 2>/dev/null || true)
        [ "$drv" = "gs_usb" ] && return 0
    fi
    if [ -L "${dir}/device/driver" ]; then
        drv=$(basename "$(readlink -f "${dir}/device/driver" 2>/dev/null || true)" 2>/dev/null || true)
        [ "$drv" = "gs_usb" ] && return 0
    fi

    vid=$(sys_attr "$dir" "idVendor")
    pid=$(sys_attr "$dir" "idProduct")
    if [ "$vid" = "1d50" ] && [ "$pid" = "606f" ]; then
        return 0
    fi

    # 检查父级 USB 设备或子接口是否绑定 gs_usb / 1d50:606f
    local parent
    parent=$(dirname "$dir")
    if [ "$(sys_attr "$parent" "idVendor")" = "1d50" ] && [ "$(sys_attr "$parent" "idProduct")" = "606f" ]; then
        return 0
    fi
    local child
    for child in "${dir}"/*; do
        [ -d "$child" ] || continue
        if [ -L "${child}/driver" ]; then
            drv=$(basename "$(readlink -f "${child}/driver" 2>/dev/null || true)" 2>/dev/null || true)
            [ "$drv" = "gs_usb" ] && return 0
        fi
    done
    return 1
}

log "开机自检：扫描并配置已连接的 USB2CAN 设备..."
WAIT_S=8 "$CAN_UP" --allow-absent || true

log "开始监听 USB / CAN 热插拔变化..."
stdbuf -oL udevadm monitor --udev --subsystem-match=usb --subsystem-match=net | \
while read -r origin ts action devpath subsys_paren _rest; do
    [ "$origin" = "UDEV" ] || continue
    case "$action" in
        add|bind|change) ;;
        *) continue ;;
    esac

    sysdir="/sys${devpath}"
    subsys="${subsys_paren#(}"
    subsys="${subsys%)}"

    if [ "$subsys" = "net" ]; then
        iface=$(basename "$devpath")
        case "$iface" in
            can*)
                if is_usb2can_sysdir "$sysdir"; then
                    log "检测到 USB2CAN 网络接口变化 (${action}: ${iface})，确认并配置 CAN UP..."
                    WAIT_S=3 "$CAN_UP" "$iface" || true
                else
                    log "检测到 CAN 接口变化 (${iface})，非 USB2CAN，跳过。"
                fi
                ;;
        esac
        continue
    fi

    if [ "$subsys" = "usb" ]; then
        if is_usb2can_sysdir "$sysdir"; then
            log "检测到 USB2CAN 设备变化 (${action}: ${devpath})，确保驱动并配置 CAN UP..."
            modprobe gs_usb 2>/dev/null || true
            WAIT_S=5 "$CAN_UP" --allow-absent || true
        else
            vid=$(sys_attr "$sysdir" "idVendor")
            pid=$(sys_attr "$sysdir" "idProduct")
            if [ -n "$vid" ] && [ "$action" = "add" ]; then
                prod=$(sys_attr "$sysdir" "product")
                log "检测到 USB 设备插入 (${vid}:${pid} ${prod})，判断非 USB2CAN，忽略。"
            fi
        fi
    fi
done
