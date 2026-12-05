import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from threading import Event
from uuid import uuid4

from hotpotos.task_manager import TaskManager


def task(tag=7):
    return {"task_id": str(uuid4()), "food_tag_id": tag}


def finish(tag, report):
    report({"status": "running", "fsm": "global_planner", "stage": "RETURN"})
    return {"status": "succeeded", "fsm": "global_planner", "stage": "RETURN"}


def next_status(feedback, wanted):
    while True:
        item = feedback.get(timeout=3)
        if item["status"] == wanted:
            return item


class TaskManagerTest(unittest.TestCase):
    def test_one_active_task_and_same_id_runs_only_once(self):
        feedback = Queue()
        entered, release = Event(), Event()
        calls = []

        def run(tag, report):
            calls.append(tag)
            report({"status": "running", "fsm": "global_planner", "stage": "DETECT"})
            entered.set()
            if not release.wait(3):
                raise AssertionError("the test never released the planner")
            return {"status": "succeeded", "stage": "RETURN"}

        manager = TaskManager((7, 8), run, feedback.put)
        first = task()
        try:
            manager.submit(first)
            self.assertEqual(feedback.get(timeout=3), {**first, "status": "accepted"})
            self.assertTrue(entered.wait(3))
            self.assertEqual(feedback.get(timeout=3)["stage"], "DETECT")
            with ThreadPoolExecutor(max_workers=4) as callers:
                list(callers.map(manager.submit, [first] * 4))
            for _ in range(4):
                self.assertEqual(feedback.get(timeout=3)["status"], "running")

            manager.submit({**first, "food_tag_id": 8})
            self.assertEqual(feedback.get(timeout=3)["error_code"], "TASK_ID_CONFLICT")
            manager.submit(task(9))
            self.assertEqual(feedback.get(timeout=3)["error_code"], "INVALID_TAG")
            busy = task(8)
            manager.submit(busy)
            self.assertEqual(feedback.get(timeout=3)["error_code"], "BUSY")
            release.set()
            self.assertEqual(next_status(feedback, "succeeded")["task_id"], first["task_id"])
            manager.submit(busy)
            self.assertEqual(feedback.get(timeout=3)["error_code"], "BUSY")
            manager.submit(first)
            self.assertEqual(feedback.get(timeout=3)["status"], "succeeded")
            self.assertEqual(calls, [7])
        finally:
            release.set()
            manager.close()

    def test_terminal_result_replays_after_restart_and_lock_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.sqlite3"
            feedback = Queue()
            request = task()
            manager = TaskManager((7,), finish, feedback.put, state_db=path)
            try:
                with self.assertRaisesRegex(RuntimeError, "already owns"):
                    TaskManager((7,), finish, feedback.put, state_db=path)
                manager.submit(request)
                result = next_status(feedback, "succeeded")
            finally:
                manager.close()

            def unexpected(*_args):
                self.fail("a repeated task ran again")

            manager = TaskManager((7,), unexpected, feedback.put, state_db=path)
            try:
                self.assertFalse(manager.recovery_required)
                manager.submit(request)
                self.assertEqual(feedback.get(timeout=3), result)
                manager.replay_latest()
                self.assertEqual(feedback.get(timeout=3), result)
            finally:
                manager.close()

    def test_crash_records_interrupted_task_and_requires_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.sqlite3"
            request = task()
            child = """
import json
import os
import sys
from threading import Event
from hotpotos.task_manager import TaskManager

def run(tag, report):
    report({"status": "running", "fsm": "global_planner", "stage": "GRAB"})
    raise AssertionError("the process should have exited during the progress report")

def emit(feedback):
    if feedback["status"] == "running":
        os._exit(19)

manager = TaskManager((7,), run, emit, state_db=sys.argv[1])
manager.submit(json.loads(sys.argv[2]))
Event().wait(4)
"""
            crashed = subprocess.run(
                [sys.executable, "-c", child, str(path), json.dumps(request)],
                timeout=6, check=False,
            )
            self.assertEqual(crashed.returncode, 19)
            feedback = Queue()
            blocked = task()
            manager = TaskManager((7,), finish, feedback.put, state_db=path)
            try:
                self.assertTrue(manager.recovery_required)
                manager.replay_latest()
                result = feedback.get(timeout=3)
                self.assertEqual(result["task_id"], request["task_id"])
                self.assertEqual(result["error_code"], "TASK_INTERRUPTED")
                self.assertEqual(result["stage"], "GRAB")
                manager.submit(request)
                self.assertEqual(feedback.get(timeout=3), result)
                manager.submit(blocked)
                self.assertEqual(feedback.get(timeout=3)["error_code"], "RECOVERY_REQUIRED")
            finally:
                manager.close()

            manager = TaskManager((7,), finish, feedback.put, state_db=path, ack_recovery=True)
            try:
                self.assertFalse(manager.recovery_required)
                manager.submit(blocked)
                self.assertEqual(feedback.get(timeout=3)["error_code"], "RECOVERY_REQUIRED")
                following = task()
                manager.submit(following)
                self.assertEqual(next_status(feedback, "succeeded")["task_id"], following["task_id"])
            finally:
                manager.close()

    def test_feedback_publication_error_does_not_repeat_planner(self):
        feedback = Queue()
        calls = []

        def emit(item):
            if item["status"] == "accepted":
                raise RuntimeError("feedback transport not available")
            feedback.put(item)

        def run(tag, report):
            calls.append(tag)
            return finish(tag, report)

        manager = TaskManager((7,), run, emit)
        request = task()
        try:
            with self.assertLogs(level="ERROR"):
                manager.submit(request)
                result = next_status(feedback, "succeeded")
            manager.submit(request)
            self.assertEqual(feedback.get(timeout=3), result)
            self.assertEqual(calls, [7])
        finally:
            manager.close()

    def test_shutdown_stops_planner_at_the_next_stage_boundary(self):
        feedback = Queue()
        stop, release = Event(), Event()
        continued = Event()

        def run(tag, report):
            report({"status": "running", "stage": "DETECT"})
            if not release.wait(3):
                raise AssertionError("the test never released the planner")
            report({"status": "running", "stage": "MOVE_TO_FOOD"})
            continued.set()
            return {"status": "succeeded"}

        manager = TaskManager((7,), run, feedback.put, stop=stop)
        try:
            manager.submit(task())
            self.assertEqual(next_status(feedback, "running")["stage"], "DETECT")
            with ThreadPoolExecutor(max_workers=1) as executor:
                closing = executor.submit(manager.close)
                try:
                    self.assertTrue(stop.wait(3))
                finally:
                    release.set()
                closing.result(timeout=3)
            failed = next_status(feedback, "failed")
            self.assertEqual(failed["error_code"], "TASK_INTERRUPTED")
            self.assertEqual(failed["stage"], "DETECT")
            self.assertFalse(continued.is_set())
        finally:
            release.set()
            manager.close()
