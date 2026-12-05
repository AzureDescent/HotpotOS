"""Run a software-only Task Manager with the demo task protocol."""

import argparse
import logging
import time
from threading import Event, Lock, Thread

from hotpotos.global_planner import Detection, GlobalPlanner, PlannerConfig, Pose
from hotpotos.task_protocol import DEMO_FOOD_TAG_ID, TERMINAL_STATUSES

IDENTITY = (0.0, 0.0, 0.0, 1.0)


class _SimulatedPlannerIO:
    def __init__(self, stop, pot_tag_id, *, fail_detect):
        self._stop = stop
        self._pot_tag_id = pot_tag_id
        self._fail_detect = fail_detect

    def _wait(self, seconds):
        if self._stop.wait(seconds):
            raise InterruptedError("mock Task Manager is stopping")

    def move_joints(self, joints_rad, *, speed_ratio, timeout_sec):
        self._wait(0.35)

    def detect(self, *, min_stamp_sec, want_ids, timeout_sec):
        self._wait(0.35)
        tag_id = want_ids[0]
        if tag_id == self._pot_tag_id:
            pose = Pose((0.45, 0.15, 0.15), IDENTITY)
        else:
            if self._fail_detect:
                return None
            pose = Pose((0.45, -0.15, 0.10), IDENTITY)
        return Detection(tag_id, pose, time.monotonic())

    def transform(self, pose_camera, *, stamp_sec, timeout_sec):
        return pose_camera

    def go_home(self, *, speed_ratio, timeout_sec):
        self._wait(0.45)

    def execute_waypoints(self, poses, *, frame, speed_ratio, timeout_sec):
        self._wait(0.65)

    def gripper(self, *, closed, timeout_sec):
        self._wait(0.55)


class MockTaskManager:
    def __init__(self, food_tag_id, emit, *, fail_detect=False):
        self._food_tag_id = food_tag_id
        self._emit = emit
        self._lock = Lock()
        self._stop = Event()
        self._feedback = {}
        self._active_id = None
        self._worker = None
        pot_tag_id = 1 if food_tag_id == 0 else 0
        simulated = _SimulatedPlannerIO(self._stop, pot_tag_id, fail_detect=fail_detect)
        config = PlannerConfig(
            pot_tag_id=pot_tag_id,
            pot_view_joints_rad=(0.2, 0.0, 0.0, 0.0, 0.0, 0.0),
            food_view_joints_rad=(-0.2, 0.0, 0.0, 0.0, 0.0, 0.0),
            tag_to_grasp=Pose((0.0, 0.0, 0.0), IDENTITY),
            tag_to_release=Pose((0.0, 0.0, 0.0), IDENTITY),
            clearance_m=0.10,
        )
        self._planner = GlobalPlanner(config, simulated, simulated, clock_sec=time.monotonic)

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

        def report(feedback):
            with self._lock:
                if not self._stop.is_set():
                    self._update(request, **feedback)

        try:
            result = self._planner.run(request["food_tag_id"], report)
        except InterruptedError:
            if self._stop.is_set():
                return
            result = {
                "status": "failed", "fsm": "global_planner", "fsm_state": "ERROR",
                "error_code": "INTERRUPTED", "message": "模拟任务中断",
            }
        except Exception:
            logging.exception("Unexpected global planner failure")
            result = {
                "status": "failed", "fsm": "global_planner", "fsm_state": "ERROR",
                "error_code": "PLANNER_ERROR", "message": "任务规划异常",
            }
        report(result)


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
