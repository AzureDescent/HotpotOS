import json
import tempfile
import threading
import unittest
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import yaml

from hotpotos.chat import ChatAssistant
from hotpotos.console import ConsoleHandler, ConsoleTasks
from hotpotos.menu import DEMO_MENU, parse_menu
from hotpotos.mock_task_manager import MockTaskManager


class MenuConfigTest(unittest.TestCase):
    def test_parse_menu_enforces_unique_names_and_tags(self):
        with self.assertRaises(ValueError):
            parse_menu([
                {"food_tag_id": 3, "name": "肥牛卷", "cook_seconds": 20},
                {"food_tag_id": 4, "name": " 肥牛卷 ", "cook_seconds": 30},
            ])
        with self.assertRaises(ValueError):
            parse_menu([
                {"food_tag_id": 3, "name": "肥牛卷", "cook_seconds": 20},
                {"food_tag_id": 3, "name": "鱼丸", "cook_seconds": 30},
            ])

    def test_http_menu_config_persists_and_syncs_planner_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            menu_path = tmp_dir / "menu_real.json"
            planner_path = tmp_dir / "planner_real.yaml"
            planner_path.write_text(
                yaml.safe_dump(
                    {
                        "pot_tag_id": 2,
                        "food_tag_ids": [3],
                        "pot_view_joints_rad": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
                        "clearance_m": 0.01,
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )

            tasks = ConsoleTasks()
            client = MockTaskManager((3,), tasks.receive_feedback)
            server = ThreadingHTTPServer(("127.0.0.1", 0), ConsoleHandler)
            server.tasks = tasks
            server.task_client = client
            server.mode = "ros"
            server.menu = parse_menu([{"food_tag_id": 3, "name": "肥牛卷", "cook_seconds": 20}])
            server.menu_path = menu_path
            server.planner_config_path = planner_path
            server.chat = ChatAssistant()
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(f"{base}/") as resp:
                    html = resp.read().decode("utf-8")
                    self.assertIn("menu-config-panel", html)
                    self.assertIn("toggle-menu-config", html)

                with urlopen(f"{base}/api/menu/config") as resp:
                    cfg = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(cfg["pot_tag_id"], 2)
                    self.assertEqual(len(cfg["items"]), 1)

                # Reject conflict with pot_tag_id=2
                bad_req = Request(
                    f"{base}/api/ingredients",
                    data=json.dumps({
                        "items": [
                            {"food_tag_id": 2, "name": "锅冲突", "cook_seconds": 20},
                        ]
                    }).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(bad_req)
                self.assertEqual(ctx.exception.code, HTTPStatus.BAD_REQUEST)

                # Save multi-dish 1-to-1 menu
                new_items = [
                    {"food_tag_id": 3, "name": "肥牛卷", "cook_seconds": 20},
                    {"food_tag_id": 4, "name": "鱼丸", "cook_seconds": 180},
                    {"food_tag_id": 5, "name": "土豆块", "cook_seconds": 240},
                ]
                ok_req = Request(
                    f"{base}/api/ingredients",
                    data=json.dumps({"items": new_items}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(ok_req) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(resp.status, HTTPStatus.OK)
                    self.assertTrue(res["planner_synced"])
                    self.assertEqual(len(res["items"]), 3)

                saved_menu = json.loads(menu_path.read_text(encoding="utf-8"))
                self.assertEqual([x["food_tag_id"] for x in saved_menu], [3, 4, 5])

                synced_yaml = yaml.safe_load(planner_path.read_text(encoding="utf-8"))
                self.assertEqual(synced_yaml["food_tag_ids"], [3, 4, 5])
                self.assertEqual(synced_yaml["pot_tag_id"], 2)
                self.assertEqual(synced_yaml["clearance_m"], 0.01)
                self.assertEqual(client._food_tag_ids, frozenset({3, 4, 5}))
            finally:
                client.close()
                server.shutdown()
                server.server_close()
                t.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
