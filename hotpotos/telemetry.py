"""Live URDF mesh discovery and PiPER-X / AprilTag telemetry bridge for HotpotOS."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from threading import Lock
from urllib.error import URLError
from urllib.request import urlopen

DEFAULT_BACKEND_URL = "http://127.0.0.1:8770"

_VISUAL_MESHS = (
    ("base_link", "agx_arm_urdf/piper_x/meshes/base_link.stl"),
    ("link1", "agx_arm_urdf/piper_x/meshes/link1.stl"),
    ("link2", "agx_arm_urdf/piper_x/meshes/link2.stl"),
    ("link3", "agx_arm_urdf/piper_x/meshes/link3.stl"),
    ("link4", "agx_arm_urdf/piper_x/meshes/link4.stl"),
    ("link5", "agx_arm_urdf/piper_x/meshes/link5.stl"),
    ("link6", "agx_arm_urdf/piper_x/meshes/link6.stl"),
    ("flange_link", "agx_arm_urdf/piper_x/meshes/flange.stl"),
    ("gripper_base", "agx_arm_urdf/agx_gripper/meshes/gripper_base.stl"),
    ("gripper_link1", "agx_arm_urdf/agx_gripper/meshes/gripper_link1.stl"),
    ("gripper_link2", "agx_arm_urdf/agx_gripper/meshes/gripper_link2.stl"),
)

_FALLBACK_SHARE_DIRS = (
    Path("/home/sunrise/Workspace/HotPotter/ros2_ws/install/agx_arm_description/share/agx_arm_description"),
    Path("/home/sunrise/Workspace/HotPotter/ros2_ws/src/agx_arm_description"),
)

_SIM_POSES = {
    "home": [-49.8, 5.4, -30.5, 65.2, 6.2, -30.0],
    "look_at_pot": [-64.1, 17.2, -23.1, 47.5, 16.5, 8.7],
    "look_at_food": [-49.8, 12.0, -26.0, 58.0, 12.0, -28.0],
    "retrieve_view_1": [-50.4, 16.6, -26.6, 56.2, 27.1, -35.1],
    "retrieve_view_2": [-149.3, 57.4, -47.8, 79.5, -41.8, -85.7],
    "food_pick": [12.0, 48.0, -34.0, 62.0, 18.0, -15.0],
    "pot_place": [-72.0, 54.0, -40.0, 68.0, 14.0, 10.0],
    "serve": [-13.2, 64.5, -41.1, 72.3, -4.8, -33.1],
}


def discover_urdf_meshes():
    """Return (mesh_specs, route_to_path) for available PiPER-X STL meshes."""
    candidates = []
    try:
        from ament_index_python.packages import get_package_share_directory

        candidates.append(Path(get_package_share_directory("agx_arm_description")))
    except Exception:
        pass
    candidates.extend(_FALLBACK_SHARE_DIRS)

    share_dir = next((path for path in candidates if path.is_dir()), None)
    if share_dir is None:
        return [], {}

    specs = []
    files = {}
    for link_name, rel_path in _VISUAL_MESHS:
        file_path = share_dir / rel_path
        if not file_path.is_file():
            continue
        url = f"/mesh/{link_name}.stl"
        files[url] = file_path
        specs.append({
            "link": link_name,
            "url": url,
            "xyz": [0.0, 0.0, 0.0],
            "rpy": [0.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0],
        })
    return specs, files


def _dish_role(tag_id, menu, pot_tag_id):
    if pot_tag_id is not None and tag_id == pot_tag_id:
        return "pot", "火锅主标"
    item = menu.get(tag_id)
    if item:
        return "food", item["name"]
    return "tag", f"Tag {tag_id}"


def _simulate_payload(dashboard, menu, pot_tag_id, meshes):
    """Synthesize smooth realistic telemetry when running in mock or offline mode."""
    now = time.monotonic()
    stage = dashboard.get("stage")
    sub_stage = dashboard.get("sub_stage")
    fsm = dashboard.get("fsm")
    status = dashboard.get("status")

    target_pose = list(_SIM_POSES["home"])
    gripper_mm = 74.0
    if status in {"submitted", "unconfirmed", "accepted", "running"}:
        if sub_stage in _SIM_POSES:
            target_pose = list(_SIM_POSES[sub_stage])
        elif stage in {"MOVE_TO_FOOD", "GRAB"} and fsm != "retrieve_planner":
            target_pose = list(_SIM_POSES["food_pick"])
            if stage == "GRAB":
                gripper_mm = 12.0
        elif stage in {"MOVE_TO_POT", "RELEASE"}:
            target_pose = list(_SIM_POSES["pot_place"])
            gripper_mm = 12.0 if stage == "MOVE_TO_POT" else 75.0
        elif stage in {"MOVE_TO_POT_FOOD", "GRAB", "LIFT_FROM_POT"} and fsm == "retrieve_planner":
            target_pose = list(_SIM_POSES["pot_place"])
            if stage == "MOVE_TO_POT_FOOD":
                gripper_mm = 75.0
            else:
                gripper_mm = 12.0
        elif stage in {"MOVE_TO_SERVE", "RELEASE"} and fsm == "retrieve_planner":
            target_pose = list(_SIM_POSES["serve"])
            gripper_mm = 12.0 if stage == "MOVE_TO_SERVE" else 75.0

    # Gentle micro-idle breathing so static simulation visibly feels alive.
    joints_deg = [
        round(target_pose[i] + 0.45 * math.sin(now * 1.4 + i * 0.9), 2)
        for i in range(6)
    ]

    effective_pot_id = 2 if pot_tag_id is None else pot_tag_id
    detections = [
        {
            "id": effective_pot_id,
            "role": "pot",
            "name": "火锅主标",
            "cam_mm": [33.0, 110.0, 298.0],
            "base_mm": [140.0, -273.0, 89.0],
        },
    ]
    sample_offsets = (
        [241.0, -87.0, 102.0],
        [285.0, 42.0, 100.0],
        [195.0, 88.0, 101.0],
        [310.0, -28.0, 102.0],
    )
    for idx, (tag_id, item) in enumerate(list(menu.items())[:4]):
        base_mm = sample_offsets[idx % len(sample_offsets)]
        detections.append({
            "id": tag_id,
            "role": "food",
            "name": item["name"],
            "cam_mm": [-156.0 + idx * 45.0, 106.0, 205.0],
            "base_mm": base_mm,
        })

    return {
        "source": "simulated",
        "timestamp_ms": int(time.time() * 1000),
        "arm": {
            "connected": True,
            "can": "sim",
            "ctrl_mode_name": "模拟推演",
            "arm_status": 0,
            "arm_status_name": "正常 (SIM)",
            "speed_pct": 25,
            "enabled_count": 6,
            "motors_enabled": [True] * 6,
            "joints_deg": joints_deg,
            "flange_xyz_mm": None,
            "flange_rpy_deg": None,
            "gripper_mm": gripper_mm,
        },
        "detections": detections,
        "pot_tag_id": effective_pot_id,
        "pot_targets": [
            {"id": "right", "pot_tag_id": effective_pot_id, "position_mm": [-88.0, 16.0, 67.0]},
            {"id": "left", "pot_tag_id": effective_pot_id, "position_mm": [103.0, -6.0, 38.0]},
        ],
        "pot_slots_occupied": {},
        "camera": {
            "image_ok": True,
            "detect_ready": True,
            "handeye_loaded": True,
        },
        "hotpotos_config": {
            "pot_view_joints_deg": _SIM_POSES["look_at_pot"],
            "food_view_joints_deg": _SIM_POSES["look_at_food"],
            "serve_pose_joints_deg": _SIM_POSES["serve"],
            "retrieve_view_1_joints_deg": _SIM_POSES["retrieve_view_1"],
            "retrieve_view_2_joints_deg": _SIM_POSES["retrieve_view_2"],
        },
        "meshes": meshes,
    }


class TelemetryBridge:
    """Short-TTL non-blocking telemetry cache bridging hotpotos_backend or mock simulation."""

    def __init__(self, backend_url="", *, cache_ttl=0.12, timeout=0.25):
        self.backend_url = (backend_url or "").rstrip("/")
        self.cache_ttl = cache_ttl
        self.timeout = timeout
        self.meshes, self.mesh_files = discover_urdf_meshes()
        self._lock = Lock()
        self._cached_raw = None
        self._cached_at = 0.0

    def _fetch_backend(self):
        if not self.backend_url:
            return None
        now = time.monotonic()
        with self._lock:
            if self._cached_raw is not None and (now - self._cached_at) < self.cache_ttl:
                return self._cached_raw
        try:
            with urlopen(f"{self.backend_url}/api/state", timeout=self.timeout) as resp:
                if resp.status != 200:
                    return None
                raw = json.loads(resp.read().decode("utf-8"))
        except (URLError, TimeoutError, ValueError, OSError):
            with self._lock:
                # Reuse recent sample briefly on transient micro-glitch (<1.5s) before degrading.
                if self._cached_raw is not None and (now - self._cached_at) < 1.5:
                    return self._cached_raw
            return None
        with self._lock:
            self._cached_raw = raw
            self._cached_at = now
        return raw

    def snapshot(self, dashboard, menu, pot_tag_id=None, *, mode="mock"):
        """Return JSON-serializable telemetry dict for GET /api/telemetry."""
        raw = self._fetch_backend()
        if raw is None:
            if mode in {"mock", "ros-mock"}:
                return _simulate_payload(dashboard, menu, pot_tag_id, self.meshes)
            return {
                "source": "offline",
                "timestamp_ms": int(time.time() * 1000),
                "arm": None,
                "detections": [],
                "pot_tag_id": pot_tag_id,
                "pot_targets": [],
                "pot_slots_occupied": {},
                "camera": {"image_ok": False, "detect_ready": False, "handeye_loaded": False},
                "hotpotos_config": {},
                "meshes": self.meshes,
            }

        cfg_pot_id = pot_tag_id
        hotpotos_cfg = raw.get("hotpotos", {}).get("config", {})
        if cfg_pot_id is None:
            cfg_pot_id = hotpotos_cfg.get("pot_tag_id", raw.get("config", {}).get("pot_tag_id"))

        detections = []
        for det in raw.get("detections", []):
            tag_id = det.get("id")
            if tag_id is None:
                continue
            role, name = _dish_role(tag_id, menu, cfg_pot_id)
            detections.append({
                "id": tag_id,
                "role": role,
                "name": name,
                "cam_mm": det.get("cam_mm"),
                "base_mm": det.get("base_mm"),
            })

        return {
            "source": "live",
            "timestamp_ms": int(time.time() * 1000),
            "arm": raw.get("arm"),
            "detections": detections,
            "pot_tag_id": cfg_pot_id,
            "pot_targets": raw.get("pot_targets", []),
            "pot_slots_occupied": raw.get("pot_slots_occupied", {}),
            "camera": {
                "image_ok": bool(raw.get("image_ok")),
                "detect_ready": bool(raw.get("detect_ready")),
                "handeye_loaded": bool(raw.get("handeye_loaded")),
            },
            "hotpotos_config": {
                k: hotpotos_cfg.get(k)
                for k in (
                    "pot_view_joints_deg",
                    "food_view_joints_deg",
                    "serve_pose_joints_deg",
                    "retrieve_view_1_joints_deg",
                    "retrieve_view_2_joints_deg",
                    "active_pot_target_id",
                    "tag_to_release_mm",
                )
                if k in hotpotos_cfg
            },
            "meshes": self.meshes,
        }
