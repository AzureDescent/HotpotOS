"""Supply simulated Detector and Control for the Task Manager demo."""

import argparse
import time
from threading import Event

from hotpotos.global_planner import Detection, GlobalPlanner, PlannerConfig, Pose
from hotpotos.task_manager import TaskManager
from hotpotos.task_protocol import DEMO_FOOD_TAG_ID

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


def make_simulated_runner(food_tag_ids, stop, *, fail_detect=False):
    pot_tag_id = max(food_tag_ids) + 1
    simulated = _SimulatedPlannerIO(stop, pot_tag_id, fail_detect=fail_detect)
    config = PlannerConfig(
        pot_tag_id=pot_tag_id,
        pot_view_joints_rad=(0.2, 0.0, 0.0, 0.0, 0.0, 0.0),
        food_view_joints_rad=(-0.2, 0.0, 0.0, 0.0, 0.0, 0.0),
        tag_to_grasp=Pose((0.0, 0.0, 0.0), IDENTITY),
        tag_to_release=Pose((0.0, 0.0, 0.0), IDENTITY),
        clearance_m=0.10,
    )
    planner = GlobalPlanner(config, simulated, simulated, clock_sec=time.monotonic)

    def run(food_tag_id, report):
        simulated._wait(0.4)
        return planner.run(food_tag_id, report)

    return run


class MockTaskManager(TaskManager):
    def __init__(self, food_tag_ids, emit, *, fail_detect=False):
        tags = (food_tag_ids,) if isinstance(food_tag_ids, int) else tuple(food_tag_ids)
        stop = Event()
        run = make_simulated_runner(tags, stop, fail_detect=fail_detect)
        super().__init__(tags, run, emit, stop=stop)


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
