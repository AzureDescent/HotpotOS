import json
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.request import urlopen

from hotpotos.console import ConsoleHandler, ConsoleTasks
from hotpotos.menu import DEMO_MENU, parse_menu
from hotpotos.mock_task_manager import MockTaskManager
from hotpotos.telemetry import TelemetryBridge


class TelemetryTests(unittest.TestCase):
    def test_simulated_telemetry_includes_arm_and_menu_tags(self):
        menu = parse_menu(DEMO_MENU)
        bridge = TelemetryBridge(backend_url="")
        snap = bridge.snapshot(
            {"status": "running", "fsm": "global_planner", "stage": "GRAB", "sub_stage": None},
            menu,
            pot_tag_id=2,
            mode="mock",
        )
        self.assertEqual(snap["source"], "simulated")
        self.assertEqual(len(snap["arm"]["joints_deg"]), 6)
        self.assertEqual(snap["arm"]["gripper_mm"], 12.0)
        ids = {det["id"]: det for det in snap["detections"]}
        self.assertEqual(ids[2]["role"], "pot")
        first_food = next(iter(menu.values()))
        self.assertEqual(ids[first_food["food_tag_id"]]["name"], first_food["name"])

    def test_live_backend_telemetry_enriches_detections_and_serves_console_routes(self):
        sample_state = {
            "image_ok": True,
            "detect_ready": True,
            "handeye_loaded": True,
            "arm": {
                "connected": True,
                "ctrl_mode_name": "CAN 控制 (CAN_CTRL)",
                "arm_status": 0,
                "arm_status_name": "正常",
                "speed_pct": 22,
                "enabled_count": 6,
                "joints_deg": [-49.8, 5.4, -30.5, 65.2, 6.2, -30.0],
                "gripper_mm": 74.4,
            },
            "detections": [
                {"id": 3, "cam_mm": [-156.6, 106.1, 205.0], "base_mm": [240.9, -87.1, 102.3]},
                {"id": 2, "cam_mm": [33.4, 110.0, 298.6], "base_mm": [140.3, -273.1, 89.0]},
            ],
            "pot_targets": [{"id": "left", "position_mm": [103.2, -6.1, 38.0]}],
            "pot_slots_occupied": {"left": 3},
            "hotpotos": {"config": {"pot_tag_id": 2, "serve_pose_joints_deg": [-13.2, 64.5, -41.1, 72.3, -4.8, -33.1]}},
        }

        class FakeBackend(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(sample_state).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        menu = parse_menu([{"food_tag_id": 3, "name": "ikun", "cook_seconds": 20}])
        with ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend) as backend:
            bt = Thread(target=backend.serve_forever, daemon=True)
            bt.start()
            tasks = ConsoleTasks()
            client = MockTaskManager(menu, tasks.receive_feedback)
            with ThreadingHTTPServer(("127.0.0.1", 0), ConsoleHandler) as server:
                server.tasks = tasks
                server.task_client = client
                server.mode = "ros"
                server.menu = menu
                server.telemetry = TelemetryBridge(f"http://127.0.0.1:{backend.server_port}")
                st = Thread(target=server.serve_forever, daemon=True)
                st.start()
                base = f"http://127.0.0.1:{server.server_port}"
                try:
                    with urlopen(f"{base}/api/telemetry", timeout=2) as resp:
                        self.assertEqual(resp.status, 200)
                        data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(data["source"], "live")
                    self.assertEqual(data["arm"]["joints_deg"], sample_state["arm"]["joints_deg"])
                    dets = {d["id"]: d for d in data["detections"]}
                    self.assertEqual(dets[3]["name"], "ikun")
                    self.assertEqual(dets[3]["role"], "food")
                    self.assertEqual(dets[2]["role"], "pot")
                    with urlopen(f"{base}/arm_twin.js", timeout=2) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn("createArmDigitalTwin", resp.read().decode("utf-8"))
                finally:
                    server.shutdown()
                    client.close()
                    st.join(timeout=2)
            backend.shutdown()
            bt.join(timeout=2)

    def test_unreachable_backend_in_ros_mode_returns_offline_gracefully(self):
        menu = parse_menu(DEMO_MENU)
        bridge = TelemetryBridge("http://127.0.0.1:9", timeout=0.05)
        snap = bridge.snapshot({"status": "idle"}, menu, pot_tag_id=2, mode="ros")
        self.assertEqual(snap["source"], "offline")
        self.assertIsNone(snap["arm"])
        self.assertEqual(snap["detections"], [])


if __name__ == "__main__":
    unittest.main()
