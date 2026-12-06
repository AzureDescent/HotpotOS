import math
import unittest
from dataclasses import replace

from hotpotos.global_planner import Detection, GlobalPlanner, PlannerConfig, Pose

IDENTITY = (0.0, 0.0, 0.0, 1.0)
QUARTER_TURN = (0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5))
CAMERA_POSE = Pose((0.0, 0.0, 0.5), IDENTITY)
POT_TAG = 11
FOOD_TAG = 7
POT_JOINTS = (0.4, 0.0, 0.0, 0.0, 0.0, 0.0)
FOOD_JOINTS = (-0.4, 0.0, 0.0, 0.0, 0.0, 0.0)
CONFIG = PlannerConfig(
    pot_tag_id=POT_TAG,
    pot_view_joints_rad=POT_JOINTS,
    food_view_joints_rad=FOOD_JOINTS,
    tag_to_grasp=Pose((0.04, 0.0, 0.0), IDENTITY),
    tag_to_release=Pose((0.0, 0.02, 0.0), IDENTITY),
    clearance_m=0.10,
    detect_timeout_sec=2.0,
    motion_timeout_sec=3.0,
)


class FakeDevices:
    def __init__(self):
        self.calls = []
        self.detections = {
            POT_TAG: Detection(POT_TAG, CAMERA_POSE, 10.25),
            FOOD_TAG: Detection(FOOD_TAG, CAMERA_POSE, 20.75),
        }
        self.base_poses = {
            10.25: Pose((0.5, 0.1, 0.2), IDENTITY),
            20.75: Pose((0.4, -0.1, 0.1), QUARTER_TURN),
        }
        self.retreat_times_out = False
        self.release_fails = False

    def move_joints(self, joints_rad, **options):
        self.calls.append(("move_joints", joints_rad, options))

    def detect(self, *, min_stamp_sec, want_ids, timeout_sec):
        self.calls.append(("detect", min_stamp_sec, want_ids, timeout_sec))
        return self.detections[want_ids[0]]

    def transform(self, pose_camera, *, stamp_sec, timeout_sec):
        self.calls.append(("transform", pose_camera, stamp_sec, timeout_sec))
        return self.base_poses[stamp_sec]

    def go_home(self, **options):
        self.calls.append(("go_home", options))

    def execute_waypoints(self, poses, **options):
        self.calls.append(("execute", poses, options))
        if len(poses) == 1 and self.retreat_times_out:
            raise TimeoutError("撤离未到位")

    def gripper(self, *, closed, timeout_sec):
        self.calls.append(("gripper", closed, timeout_sec))
        if not closed and self.release_fails:
            raise RuntimeError("夹爪服务拒绝释放")


class GlobalPlannerTest(unittest.TestCase):
    def setUp(self):
        self.devices = FakeDevices()
        self.progress = []
        observation_clock = iter((10.0, 20.0))
        self.planner = GlobalPlanner(
            CONFIG, self.devices, self.devices, clock_sec=lambda: next(observation_clock)
        )

    def test_each_view_uses_its_own_stamp_and_task_order_preserves_clearance(self):
        result = self.planner.run(FOOD_TAG, self.progress.append)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["stage"], "RETURN")
        self.assertEqual(
            [(item["stage"], item.get("sub_stage")) for item in self.progress],
            [
                ("DETECT", "look_at_pot"), ("DETECT", "look_at_food"),
                ("DETECT", "return_from_detection"), ("MOVE_TO_FOOD", None),
                ("GRAB", None), ("MOVE_TO_POT", None), ("RELEASE", None),
                ("RETURN", "retreat"), ("RETURN", "go_home"),
            ],
        )
        calls = self.devices.calls
        self.assertEqual(
            [call[0] for call in calls],
            [
                "move_joints", "detect", "transform", "move_joints", "detect", "transform",
                "go_home", "execute", "gripper", "execute", "gripper", "execute", "go_home",
            ],
        )
        self.assertEqual(calls[1], ("detect", 10.0, (POT_TAG,), 2.0))
        self.assertEqual(calls[2], ("transform", CAMERA_POSE, 10.25, 3.0))
        self.assertEqual(calls[4], ("detect", 20.0, (FOOD_TAG,), 2.0))
        self.assertEqual(calls[5], ("transform", CAMERA_POSE, 20.75, 3.0))
        self.assertEqual(calls[8], ("gripper", True, 3.0))
        self.assertEqual(calls[10], ("gripper", False, 3.0))
        approach, grasp = calls[7][1]
        lift, above_pot, release = calls[9][1]
        retreat, = calls[11][1]
        self.assertAlmostEqual(grasp.position_m[0], 0.4)
        self.assertAlmostEqual(grasp.position_m[1], -0.06)
        self.assertAlmostEqual(release.position_m[1], 0.12)
        self.assertEqual(approach, lift)
        self.assertEqual(lift.position_m[:2], grasp.position_m[:2])
        self.assertEqual(lift.orientation_xyzw, grasp.orientation_xyzw)
        self.assertEqual(retreat, above_pot)
        self.assertEqual(retreat.position_m[:2], release.position_m[:2])
        self.assertEqual(retreat.orientation_xyzw, release.orientation_xyzw)
        self.assertAlmostEqual(lift.position_m[2], 0.30)
        self.assertAlmostEqual(retreat.position_m[2], 0.30)
        for index in (7, 9, 11):
            self.assertEqual(
                calls[index][2], {"frame": "base", "speed_ratio": 0.3, "timeout_sec": 3.0}
            )

    def test_stale_food_detection_never_reaches_transform_or_gripper(self):
        self.devices.detections[FOOD_TAG] = Detection(FOOD_TAG, CAMERA_POSE, 19.5)
        result = self.planner.run(FOOD_TAG, self.progress.append)
        self.assertEqual(result["fsm_state"], "ERROR")
        self.assertEqual(result["error_code"], "STALE_DETECTION")
        self.assertEqual(result["sub_stage"], "look_at_food")
        self.assertEqual(self.devices.calls[-1], ("detect", 20.0, (FOOD_TAG,), 2.0))

    def test_missing_stamp_stops_before_transform(self):
        self.devices.detections[POT_TAG] = Detection(POT_TAG, CAMERA_POSE, None)
        result = self.planner.run(FOOD_TAG, self.progress.append)
        self.assertEqual(result["error_code"], "INVALID_STAMP")
        self.assertEqual(result["stage"], "DETECT")
        self.assertEqual([call[0] for call in self.devices.calls], ["move_joints", "detect"])

    def test_failed_release_stops_before_retreat(self):
        self.devices.release_fails = True
        result = self.planner.run(FOOD_TAG, self.progress.append)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["stage"], "RELEASE")
        self.assertEqual(self.devices.calls[-1], ("gripper", False, 3.0))

    def test_retreat_timeout_stops_before_final_home(self):
        self.devices.retreat_times_out = True
        result = self.planner.run(FOOD_TAG, self.progress.append)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "TIMEOUT")
        self.assertEqual(result["sub_stage"], "retreat")
        self.assertEqual(self.devices.calls[-1][0], "execute")

    def test_pot_id_cannot_be_used_as_food_and_speed_has_cap(self):
        result = self.planner.run(POT_TAG, self.progress.append)
        self.assertEqual(result["error_code"], "INVALID_TAG")
        self.assertEqual(self.devices.calls, [])
        self.assertEqual(self.progress, [])
        with self.assertRaisesRegex(ValueError, "speed_ratio"):
            replace(CONFIG, speed_ratio=0.51)
        with self.assertRaisesRegex(ValueError, "drip_pause_sec"):
            replace(CONFIG, drip_pause_sec=-0.5)

    def test_retrieve_drip_pause_waits_after_lift_before_serve(self):
        sleeps = []
        planner = GlobalPlanner(
            replace(CONFIG, drip_pause_sec=2.0),
            self.devices,
            self.devices,
            clock_sec=lambda: 20.0,
            sleep_fn=lambda s: (self.devices.calls.append(("sleep", s)), sleeps.append(s)),
        )
        progress = []
        result = planner.run_retrieve(FOOD_TAG, progress.append)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(sleeps, [2.0])
        drip_idx = next(i for i, p in enumerate(progress) if p.get("sub_stage") == "drip")
        self.assertEqual(progress[drip_idx]["stage"], "LIFT_FROM_POT")
        serve_idx = next(i for i, p in enumerate(progress) if p.get("stage") == "MOVE_TO_SERVE")
        self.assertLess(drip_idx, serve_idx)

    def test_retrieve_stops_at_first_hit_view_without_extra_go_home(self):
        v1 = (0.1, 0.2, -0.3, 0.0, 0.0, 0.0)
        v2 = (0.5, 0.2, -0.3, 0.0, 0.0, 0.0)
        planner = GlobalPlanner(
            replace(CONFIG, retrieve_view_joints_rad=(v1, v2)),
            self.devices,
            self.devices,
            clock_sec=lambda: 20.0,
        )
        progress = []
        result = planner.run_retrieve(FOOD_TAG, progress.append)
        self.assertEqual(result["status"], "succeeded")
        detect_views = [p.get("sub_stage") for p in progress if p["stage"] == "DETECT"]
        # Hit on view 1 -> never visits view 2 and skips return_from_detection go_home
        self.assertEqual(detect_views, ["retrieve_view_1"])
        move_targets = [c[1] for c in self.devices.calls if c[0] == "move_joints"]
        self.assertEqual(move_targets, [v1])

    def test_retrieve_with_tag0_storage_runs_serve_waypoints_then_vertical_drop(self):
        wp1 = (0.1, 0.3, -0.4, 0.0, 0.0, 0.0)
        stor_view = (0.6, 0.2, -0.3, 0.0, 0.0, 0.0)
        self.devices.detections[0] = Detection(0, CAMERA_POSE, 30.5)
        self.devices.base_poses[30.5] = Pose((0.3, 0.25, 0.15), IDENTITY)
        clocks = iter((20.0, 30.0))
        planner = GlobalPlanner(
            replace(
                CONFIG,
                serve_waypoints_joints_rad=(wp1,),
                storage_tag_id=0,
                storage_view_joints_rad=stor_view,
                storage_tag_to_release=Pose((0.05, -0.05, -0.05), IDENTITY),
                storage_above_z_m=0.09,
            ),
            self.devices,
            self.devices,
            clock_sec=lambda: next(clocks),
        )
        progress = []
        result = planner.run_retrieve(FOOD_TAG, progress.append)
        self.assertEqual(result["status"], "succeeded")
        stages = [p["stage"] for p in progress]
        self.assertIn("MOVE_TO_SERVE", stages)
        self.assertIn("DETECT_STORAGE", stages)
        self.assertIn("MOVE_TO_STORAGE", stages)
        self.assertLess(stages.index("MOVE_TO_SERVE"), stages.index("DETECT_STORAGE"))
        self.assertLess(stages.index("DETECT_STORAGE"), stages.index("MOVE_TO_STORAGE"))
        self.assertLess(stages.index("MOVE_TO_STORAGE"), stages.index("RELEASE"))

        storage_exec = next(c for c in self.devices.calls if c[0] == "execute" and c[2].get("frame") == "base_storage")
        above_st, drop_st = storage_exec[1]
        self.assertAlmostEqual(drop_st.position_m[0], 0.35)
        self.assertAlmostEqual(drop_st.position_m[1], 0.20)
        self.assertAlmostEqual(drop_st.position_m[2], 0.10)
        self.assertAlmostEqual(above_st.position_m[2], 0.19)
        # Retreat vertically before go_home
        self.assertEqual(self.devices.calls[-2][0], "execute")
        self.assertEqual(self.devices.calls[-1][0], "go_home")
