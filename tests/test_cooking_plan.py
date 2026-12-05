import unittest
from http import HTTPStatus
from uuid import uuid4

from hotpotos.console import ConsoleTasks
from hotpotos.menu import DEMO_MENU, parse_menu, parse_plan


def identifier():
    return str(uuid4())


class TaskClient:
    def __init__(self):
        self.sent = []

    def ready(self):
        return True

    def submit(self, request):
        self.sent.append(request)


class CookingPlanTest(unittest.TestCase):
    def setUp(self):
        self.now = 30
        self.tasks = ConsoleTasks(clock=lambda: self.now)
        self.client = TaskClient()
        self.menu = parse_menu(DEMO_MENU)
        self.plan = {
            "plan_id": identifier(),
            "items": [
                {"task_id": identifier(), "food_tag_id": 7, "cook_seconds": 20},
                {"task_id": identifier(), "food_tag_id": 8, "cook_seconds": 10},
                {"task_id": identifier(), "food_tag_id": 9, "cook_seconds": 15},
            ],
        }

    def schedule(self):
        self.assertEqual(
            self.tasks.create_plan(parse_plan(self.plan, self.menu), self.client)[0],
            HTTPStatus.ACCEPTED,
        )
        self.tasks.advance_plan(self.client)

    def rows(self):
        return self.tasks.dashboard()["plan"]["items"]

    def feedback(self, index, status):
        item = self.plan["items"][index]
        self.tasks.receive_feedback({
            "task_id": item["task_id"], "food_tag_id": item["food_tag_id"], "status": status,
        })

    def test_dispatch_is_serial_and_countdowns_overlap_after_confirmation(self):
        self.schedule()
        self.tasks.advance_plan(self.client)
        self.assertEqual([record["food_tag_id"] for record in self.client.sent], [7])
        self.feedback(0, "running")
        self.assertNotIn("remaining_seconds", self.rows()[0])

        self.now += 5
        self.feedback(0, "succeeded")
        self.tasks.advance_plan(self.client)
        self.assertEqual([record["food_tag_id"] for record in self.client.sent], [7, 8])
        self.assertEqual(self.rows()[0]["remaining_seconds"], 20)

        self.now += 4
        self.feedback(0, "succeeded")
        self.feedback(1, "succeeded")
        self.tasks.advance_plan(self.client)
        self.assertEqual([record["food_tag_id"] for record in self.client.sent], [7, 8, 9])
        self.assertEqual([row.get("remaining_seconds") for row in self.rows()], [16, 10, None])
        self.now += 11
        self.assertEqual([row["status"] for row in self.rows()], ["timing", "ready", "unconfirmed"])
        self.assertTrue(all(set(record) == {"task_id", "food_tag_id"} for record in self.client.sent))

    def test_failure_pauses_queue_and_cancel_only_skips_pending_items(self):
        self.schedule()
        self.feedback(0, "succeeded")
        self.tasks.advance_plan(self.client)
        self.feedback(1, "failed")
        self.tasks.advance_plan(self.client)
        self.assertEqual(len(self.client.sent), 2)
        self.assertTrue(self.tasks.dashboard()["plan"]["paused"])
        self.assertEqual(self.tasks.cancel_pending(self.plan["plan_id"])[0], HTTPStatus.OK)
        self.assertEqual([row["status"] for row in self.rows()], ["timing", "failed", "skipped"])
        self.now += 20
        self.assertFalse(self.tasks.dashboard()["plan"]["active"])

    def test_idempotent_plan_retry_and_reserved_tasks(self):
        self.schedule()
        self.assertEqual(self.tasks.create_plan(self.plan, self.client)[0], HTTPStatus.OK)
        queued = self.plan["items"][1]
        request = {"task_id": queued["task_id"], "food_tag_id": queued["food_tag_id"]}
        self.assertEqual(self.tasks.start(request, self.client)[0], HTTPStatus.CONFLICT)
        self.now += 4
        self.assertEqual(self.rows()[0]["status"], "unconfirmed")
        running = self.plan["items"][0]
        retry = {"task_id": running["task_id"], "food_tag_id": running["food_tag_id"]}
        self.assertEqual(self.tasks.start(retry, self.client)[0], HTTPStatus.ACCEPTED)
        self.assertEqual(self.client.sent, [retry, retry])

    def test_plan_input_rejects_duplicate_unknown_and_invalid_duration(self):
        for adjustment in ({"food_tag_id": 7}, {"food_tag_id": 99}, {"cook_seconds": True}):
            self.plan["items"][1] = {
                "task_id": identifier(), "food_tag_id": 8, "cook_seconds": 10, **adjustment,
            }
            with self.subTest(adjustment=adjustment), self.assertRaises(ValueError):
                parse_plan(self.plan, self.menu)
