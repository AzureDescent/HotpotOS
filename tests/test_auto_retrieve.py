"""Unit tests for single-dish enqueue and automatic retrieve when countdown ends."""

from __future__ import annotations

import unittest
from http import HTTPStatus

from hotpotos.console import ConsoleTasks


class _FakeClient:
    def __init__(self) -> None:
        self.submitted: list[dict] = []

    def ready(self) -> bool:
        return True

    def submit(self, request: dict) -> None:
        self.submitted.append(dict(request))


class AutoRetrieveTest(unittest.TestCase):
    def test_enqueue_multiple_dishes_and_auto_retrieve_when_ready(self) -> None:
        now = [100.0]
        tasks = ConsoleTasks(clock=lambda: now[0], auto_retrieve=True)
        client = _FakeClient()

        # Enqueue dish 1 (15s) and immediately enqueue dish 3 (30s) while dish 1 is queued/running
        st1, plan1 = tasks.enqueue_dish(1, 15, client)
        self.assertEqual(st1, HTTPStatus.ACCEPTED)
        self.assertEqual(len(plan1["items"]), 1)

        tasks.advance_plan(client)
        self.assertEqual(len(client.submitted), 1)
        self.assertEqual(client.submitted[0]["food_tag_id"], 1)
        self.assertNotIn("action", client.submitted[0])

        # Can enqueue dish 3 even while dish 1 is being placed!
        st2, plan2 = tasks.enqueue_dish(3, 30, client)
        self.assertEqual(st2, HTTPStatus.ACCEPTED)
        self.assertEqual(len(plan2["items"]), 2)

        # Duplicate enqueue of active dish 1 is rejected
        st_dup, _ = tasks.enqueue_dish(1, 15, client)
        self.assertEqual(st_dup, HTTPStatus.CONFLICT)

        # Finish placing dish 1 -> starts 15s countdown
        t1 = client.submitted[0]["task_id"]
        tasks.receive_feedback({"task_id": t1, "food_tag_id": 1, "status": "succeeded"})

        # Advance dispatches dish 3 placement
        tasks.advance_plan(client)
        self.assertEqual(len(client.submitted), 2)
        self.assertEqual(client.submitted[1]["food_tag_id"], 3)

        # Finish placing dish 3 at t=105
        now[0] = 105.0
        t3 = client.submitted[1]["task_id"]
        tasks.receive_feedback({"task_id": t3, "food_tag_id": 3, "status": "succeeded"})

        # At t=110 neither is ready -> no retrieve yet
        now[0] = 110.0
        tasks.advance_plan(client)
        self.assertEqual(len(client.submitted), 2)

        # At t=116 dish 1 countdown (100+15=115) has ended -> auto_retrieve triggers!
        now[0] = 116.0
        tasks.advance_plan(client)
        self.assertEqual(len(client.submitted), 3)
        self.assertEqual(client.submitted[2]["action"], "retrieve")
        self.assertEqual(client.submitted[2]["food_tag_id"], 1)

        # Completing retrieve marks dish 1 as retrieved
        ret_id = client.submitted[2]["task_id"]
        tasks.receive_feedback({"task_id": ret_id, "food_tag_id": 1, "status": "succeeded"})
        dash = tasks.dashboard()
        row1 = next(r for r in dash["plan"]["items"] if r["food_tag_id"] == 1)
        self.assertEqual(row1["status"], "retrieved")

        # Advancing again does NOT re-trigger retrieve for dish 1
        tasks.advance_plan(client)
        self.assertEqual(len(client.submitted), 3)


if __name__ == "__main__":
    unittest.main()
