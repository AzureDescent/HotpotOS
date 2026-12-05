"""Run a software-only Task Manager with the demo task protocol."""

import argparse
from threading import Event, Lock, Thread

from hotpotos.task_protocol import DEMO_FOOD_TAG_ID, TERMINAL_STATUSES

MOCK_STEPS = (
    ("DETECT", "look_at_pot"),
    ("DETECT", "look_at_food"),
    ("MOVE_TO_FOOD", None),
    ("GRAB", None),
    ("MOVE_TO_POT", None),
    ("RELEASE", None),
    ("RETURN", None),
)


class MockTaskManager:
    def __init__(self, food_tag_id, emit, *, fail_detect=False):
        self._food_tag_id = food_tag_id
        self._emit = emit
        self._fail_detect = fail_detect
        self._lock = Lock()
        self._stop = Event()
        self._feedback = {}
        self._active_id = None
        self._worker = None

    def ready(self):
        return not self._stop.is_set()

    def close(self):
        with self._lock:
            self._stop.set()
            worker = self._worker
        if worker is not None:
            worker.join()

    def submit(self, request):
        task_id = request["task_id"]
        with self._lock:
            if self._stop.is_set():
                raise RuntimeError("mock Task Manager is closed")
            previous = self._feedback.get(task_id)
            if previous is not None:
                if previous["food_tag_id"] == request["food_tag_id"]:
                    self._emit(previous)
                else:
                    self._emit({
                        **request, "status": "rejected", "error_code": "TASK_ID_CONFLICT",
                        "message": "此任务 ID 已关联其他食材",
                    })
                return
            if request["food_tag_id"] != self._food_tag_id:
                self._update(request, "rejected", error_code="INVALID_TAG", message="未配置该食材标签")
                return
            if self._active_id is not None:
                self._update(request, "rejected", error_code="BUSY", message="已有任务正在执行")
                return
            self._active_id = task_id
            self._update(request, "accepted")
            self._worker = Thread(target=self._run, args=(request,), daemon=True)
            self._worker.start()

    def _update(self, request, status, **details):
        task_id = request["task_id"]
        feedback = {**request, "status": status, **details}
        self._feedback[task_id] = feedback
        if self._active_id == task_id and status in TERMINAL_STATUSES:
            self._active_id = None
        self._emit(feedback)

    def _run(self, request):
        if self._stop.wait(0.4):
            return
        for stage, sub_stage in MOCK_STEPS:
            progress = {"fsm": "global_planner", "stage": stage}
            if sub_stage is not None:
                progress["sub_stage"] = sub_stage
            with self._lock:
                if self._stop.is_set():
                    return
                self._update(request, "running", **progress)
            if self._stop.wait(0.7):
                return
            if self._fail_detect and sub_stage == "look_at_food":
                with self._lock:
                    if not self._stop.is_set():
                        self._update(
                            request, "failed", **progress,
                            error_code="TAG_NOT_FOUND", message="检测阶段未找到食材标签",
                        )
                return
        with self._lock:
            if not self._stop.is_set():
                self._update(request, "succeeded", fsm="global_planner", stage="RETURN")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--food-tag-id", type=int, default=DEMO_FOOD_TAG_ID)
    parser.add_argument("--fail", choices=("detect",))
    args = parser.parse_args()
    if args.food_tag_id < 0:
        parser.error("--food-tag-id must be nonnegative")
    try:
        from hotpotos.ros_tasks import serve_mock
    except ImportError as error:
        parser.exit(1, f"ROS 2 unavailable; source the Humble environment first: {error}\n")
    serve_mock(args.food_tag_id, fail_detect=args.fail == "detect")


if __name__ == "__main__":
    main()
