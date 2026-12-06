import json
import tempfile
import threading
import unittest
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from hotpotos.chat import ChatAssistant
from hotpotos.console import ConsoleHandler, ConsoleTasks
from hotpotos.menu import parse_menu, parse_plan


def _uid():
    return str(uuid4())


class FakeTaskClient:
    def __init__(self):
        self.sent = []

    def ready(self):
        return True

    def submit(self, request):
        self.sent.append(request)


class PotQueuePreserveTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.tasks = ConsoleTasks(clock=lambda: self.now)
        self.client = FakeTaskClient()
        self.menu = parse_menu([
            {"food_tag_id": 3, "name": "ikun", "cook_seconds": 20},
            {"food_tag_id": 1, "name": "菜品 4", "cook_seconds": 20},
        ])

    def test_second_plan_preserves_unretrieved_items_and_blocks_duplicate_in_pot(self):
        t1 = _uid()
        p1 = {"plan_id": _uid(), "items": [{"task_id": t1, "food_tag_id": 3, "cook_seconds": 20}]}
        self.assertEqual(self.tasks.create_plan(parse_plan(p1, self.menu), self.client)[0], HTTPStatus.ACCEPTED)
        self.tasks.advance_plan(self.client)
        self.tasks.receive_feedback({"task_id": t1, "food_tag_id": 3, "status": "succeeded"})
        self.now += 5  # ikun is timing (remaining=15)

        # Cannot re-add tag 3 while still in pot
        p_dup = {"plan_id": _uid(), "items": [{"task_id": _uid(), "food_tag_id": 3, "cook_seconds": 20}]}
        self.assertEqual(self.tasks.create_plan(parse_plan(p_dup, self.menu), self.client)[0], HTTPStatus.CONFLICT)

        # Can add tag 1 while tag 3 is timing, and both stay visible!
        t2 = _uid()
        p2 = {"plan_id": _uid(), "items": [{"task_id": t2, "food_tag_id": 1, "cook_seconds": 20}]}
        status, snap = self.tasks.create_plan(parse_plan(p2, self.menu), self.client)
        self.assertEqual(status, HTTPStatus.ACCEPTED)
        self.assertEqual([r["food_tag_id"] for r in snap["items"]], [3, 1])
        self.assertEqual(snap["items"][0]["status"], "timing")
        self.assertEqual(snap["items"][0]["remaining_seconds"], 15)
        self.assertEqual(snap["items"][1]["status"], "queued")

        # Retrieve tag 3 while tag 1 is also timing -> marks tag 3 retrieved
        self.tasks.advance_plan(self.client)
        self.tasks.receive_feedback({"task_id": t2, "food_tag_id": 1, "status": "succeeded"})
        r_id = _uid()
        st, _ = self.tasks.start({"task_id": r_id, "food_tag_id": 3, "action": "retrieve"}, self.client)
        self.assertEqual(st, HTTPStatus.ACCEPTED)
        self.tasks.receive_feedback({"task_id": r_id, "food_tag_id": 3, "status": "succeeded"})
        rows = self.tasks.dashboard()["plan"]["items"]
        self.assertEqual([r["status"] for r in rows], ["retrieved", "timing"])

    def test_force_delete_item_frees_pot_slot_and_unblocks_stuck_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            slots_path = Path(tmp) / "pot_slots_state.json"
            slots_path.write_text(
                json.dumps({"occupied": {"right": 3, "left": 1}, "priority": ["right", "left"]}),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(("127.0.0.1", 0), ConsoleHandler)
            server.tasks = self.tasks
            server.task_client = self.client
            server.mode = "ros"
            server.menu = self.menu
            server.pot_slots_path = slots_path
            server.chat = ChatAssistant()
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                t1 = _uid()
                p1 = {"plan_id": _uid(), "items": [{"task_id": t1, "food_tag_id": 3, "cook_seconds": 20}]}
                self.tasks.create_plan(parse_plan(p1, self.menu), self.client)
                self.tasks.advance_plan(self.client)
                # t1 is currently submitted/unconfirmed (stuck); non-force delete returns 409
                req_no_force = Request(
                    f"{base}/api/plan/item/delete",
                    data=json.dumps({"task_id": t1, "force": False}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req_no_force)
                self.assertEqual(ctx.exception.code, HTTPStatus.CONFLICT)

                # Force delete removes item, frees tag 3 in pot_slots_state.json, and unblocks queue
                req_force = Request(
                    f"{base}/api/plan/item/delete",
                    data=json.dumps({"task_id": t1, "force": True}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_force) as resp:
                    self.assertEqual(resp.status, HTTPStatus.OK)
                    self.assertIsNone(json.loads(resp.read().decode("utf-8")))

                slots = json.loads(slots_path.read_text(encoding="utf-8"))
                self.assertEqual(slots["occupied"], {"left": 1})
                self.assertFalse(self.tasks._busy())

                # Verify clear_finished removes retrieved/failed/skipped while keeping timing
                t2, t3 = _uid(), _uid()
                p2 = {
                    "plan_id": _uid(),
                    "items": [
                        {"task_id": t2, "food_tag_id": 3, "cook_seconds": 20},
                        {"task_id": t3, "food_tag_id": 1, "cook_seconds": 20},
                    ],
                }
                self.tasks.create_plan(parse_plan(p2, self.menu), self.client)
                self.tasks.advance_plan(self.client)
                self.tasks.receive_feedback({"task_id": t2, "food_tag_id": 3, "status": "succeeded"})
                self.tasks.advance_plan(self.client)
                self.tasks.receive_feedback({"task_id": t3, "food_tag_id": 1, "status": "failed"})
                req_clr = Request(
                    f"{base}/api/plan/clear_finished",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_clr) as resp:
                    cleared = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual([r["task_id"] for r in cleared["items"]], [t2])
                with urlopen(f"{base}/?_refresh=123", timeout=2) as resp:
                    self.assertEqual(resp.status, 200)
                    html = resp.read().decode("utf-8")
                    self.assertIn("force-refresh", html)
                    self.assertIn("reset-plan", html)
                    self.assertIn("default-menu-config", html)

                # Verify /api/menu/config exposes the 2-dish default menu
                with urlopen(f"{base}/api/menu/config", timeout=2) as resp:
                    menu_cfg = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(menu_cfg["default_items"]), 2)

                # Verify POST /api/plan/reset clears remaining queue and pot_slots_state.json
                slots_path.write_text(json.dumps({"occupied": {"left": 3, "right": 1}}), encoding="utf-8")
                req_rst = Request(
                    f"{base}/api/plan/reset",
                    data=b'{"force": true}',
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_rst) as resp:
                    self.assertEqual(resp.status, HTTPStatus.OK)
                    self.assertIsNone(json.loads(resp.read().decode("utf-8")))
                self.assertEqual(json.loads(slots_path.read_text(encoding="utf-8"))["occupied"], {})
            finally:
                server.shutdown()
                server.server_close()
                t.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
