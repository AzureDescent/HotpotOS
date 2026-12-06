"""Resolve the devices assigned to this HotPotter workstation."""
import argparse
import json
import os
from pathlib import Path


def device_serial(key):
    override = os.environ.get("HOTPOTTER_DEVICE_CONFIG")
    if override:
        path = Path(override).expanduser()
    else:
        root = next((p.parent for p in Path(__file__).resolve().parents if p.name == "ros2_ws"),
                    Path.home() / "Workspace" / "HotPotter")
        path = root / "config" / "devices.json"
    value = json.loads(path.read_text(encoding="utf-8")).get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path}: configure a serial number for {key}")
    return value.strip()


def can_interface(requested="auto", net_dir=Path("/sys/class/net")):
    serial = device_serial("can_usb_serial")
    matches = []
    for iface in net_dir.iterdir():
        try:
            if (iface / "type").read_text().strip() != "280":  # ARPHRD_CAN
                continue
            device = (iface / "device").resolve(strict=True)
            usb_device = next((p for p in device.parents if (p / "idVendor").is_file()), None)
            if usb_device and (usb_device / "serial").read_text().strip() == serial:
                matches.append(iface.name)
        except FileNotFoundError:  # Non-USB interface or device unplugged during discovery.
            continue
    if len(matches) != 1:
        raise ValueError(f"USB-CAN {serial}: expected one CAN interface, found {matches}")
    if requested not in ("", "auto", matches[0]):
        raise ValueError(f"USB-CAN {serial} is {matches[0]}, requested {requested}")
    return matches[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", choices=("camera-serial", "can-interface"))
    args = parser.parse_args()
    try:
        print(device_serial("camera_serial") if args.device == "camera-serial" else can_interface())
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
