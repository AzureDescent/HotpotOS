#!/usr/bin/env bash
# 禁止 RDK X5 小电脑自动休眠、锁屏、息屏与 WiFi 节能，确保触摸屏全屏展台长期常亮运行。
# 用法：sudo bash tools/disable_sleep.sh [用户名，默认 $SUDO_USER 或 sunrise]
set -euo pipefail

TARGET_USER="${1:-${SUDO_USER:-sunrise}}"
TARGET_UID=$(id -u "$TARGET_USER" 2>/dev/null || echo 1000)

echo "[1/5] 屏蔽 systemd 休眠/挂起 targets..."
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

echo "[2/5] 配置 logind 忽略闲置/合盖/电源睡眠事件..."
mkdir -p /etc/systemd/logind.conf.d
cat >/etc/systemd/logind.conf.d/99-hotpotos-no-sleep.conf <<'EOF'
[Login]
IdleAction=ignore
HandleSuspendKey=ignore
HandleHibernateKey=ignore
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
EOF
systemctl restart systemd-logind 2>/dev/null || true

echo "[3/5] 配置 GNOME 桌面（用户: $TARGET_USER）禁止息屏、锁屏、暗屏与自动挂起..."
DBUS_ADDR="unix:path=/run/user/${TARGET_UID}/bus"
if [ -S "/run/user/${TARGET_UID}/bus" ]; then
    sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings set org.gnome.desktop.session idle-delay 0 || true
    sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings set org.gnome.desktop.screensaver lock-enabled false || true
    sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings set org.gnome.desktop.screensaver idle-activation-enabled false || true
    sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing' || true
    sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-battery-type 'nothing' || true
    sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings set org.gnome.settings-daemon.plugins.power idle-dim false || true
fi

if command -v dconf >/dev/null 2>&1; then
    mkdir -p /etc/dconf/profile /etc/dconf/db/local.d
    if [ ! -f /etc/dconf/profile/user ]; then
        cat >/etc/dconf/profile/user <<'EOF'
user-db:user
system-db:local
EOF
    fi
    cat >/etc/dconf/db/local.d/99-hotpotos-no-sleep <<'EOF'
[org/gnome/desktop/session]
idle-delay=uint32 0

[org/gnome/desktop/screensaver]
lock-enabled=false
idle-activation-enabled=false

[org/gnome/settings-daemon/plugins/power]
sleep-inactive-ac-type='nothing'
sleep-inactive-battery-type='nothing'
idle-dim=false
EOF
    dconf update || true
fi

echo "[4/5] 关闭当前 X11 DPMS 与屏保，并写入开机自启保持常亮..."
if [ -r "/run/user/${TARGET_UID}/gdm/Xauthority" ]; then
    DISPLAY=:0 XAUTHORITY="/run/user/${TARGET_UID}/gdm/Xauthority" xset s off -dpms s noblank 2>/dev/null || true
fi
mkdir -p /etc/xdg/autostart
cat >/etc/xdg/autostart/hotpotos-no-sleep.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=HotpotOS Disable Screen Blank
Comment=Keep touchscreen awake for HotpotOS kiosk
Exec=/bin/sh -c "xset s off -dpms s noblank"
Hidden=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF

echo "[5/5] 关闭 NetworkManager WiFi 节能休眠..."
if [ -d /etc/NetworkManager/conf.d ]; then
    cat >/etc/NetworkManager/conf.d/99-hotpotos-no-wifi-powersave.conf <<'EOF'
[connection]
wifi.powersave = 2
EOF
    systemctl reload NetworkManager 2>/dev/null || true
fi

echo "完成：已永久禁用休眠、锁屏、息屏与 WiFi 节能。"
