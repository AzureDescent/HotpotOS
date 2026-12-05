"""Verification tests for screen-AprilTag patterns, multi-tag PnP, and hand-eye solver."""

from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tag_patterns import GRID_CELLS, TAG_PATTERNS, compute_target_spec, tag_corners_in_board


class TestTagPatterns(unittest.TestCase):
    def test_spec_and_board_corners(self) -> None:
        spec = compute_target_spec(
            screen_px=(2560, 1600),
            screen_mm=(345.0, 215.0),
            screen_name="DP-0",
            layout="3x2",
            family="tag36h11",
        )
        self.assertEqual(spec.ids, [0, 1, 2, 3, 4, 5])
        self.assertGreater(spec.tag_width_m, 0.06)
        corners = tag_corners_in_board(spec)
        self.assertEqual(set(corners.keys()), {0, 1, 2, 3, 4, 5})
        # Top-left tag center should be (-pitch_x, +pitch_y/2), bottom-right (+pitch_x, -pitch_y/2)
        c0 = corners[0]
        c5 = corners[5]
        cx0 = sum(p[0] for p in c0) / 4.0
        cy0 = sum(p[1] for p in c0) / 4.0
        cx5 = sum(p[0] for p in c5) / 4.0
        cy5 = sum(p[1] for p in c5) / 4.0
        self.assertAlmostEqual(cx0, -cx5, places=9)
        self.assertAlmostEqual(cy0, -cy5, places=9)
        self.assertLess(cx0, 0.0)
        self.assertGreater(cy0, 0.0)


class TestSolverAndPnP(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            import cv2  # noqa: F401
            import numpy  # noqa: F401
            import scipy  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"cv2/numpy/scipy not installed locally: {exc}")

    def test_rendered_board_pnp_and_handeye_recovery(self) -> None:
        import cv2
        import numpy as np
        import yaml
        from solver import (
            BoardDetector,
            format_handeye_yaml,
            inv_T,
            make_T,
            rot_angle_deg,
            rot_to_quat,
            solve_handeye,
        )

        spec = compute_target_spec(
            screen_px=(2560, 1600),
            screen_mm=(345.0, 215.0),
            layout="3x2",
            family="tag36h11",
        )
        K = np.array(
            [[410.0, 0.0, 424.0], [0.0, 410.0, 265.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        D = np.zeros(5, dtype=np.float64)

        # Render the exact synthetic target texture matching display_target.py
        px_per_m = 4000.0
        tag_px = int(round(spec.tag_width_m * px_per_m))
        gap_px = int(round(spec.gap_x_m * px_per_m))
        cells = GRID_CELLS[spec.family]
        cell_px = tag_px // cells
        tag_px = cell_px * cells
        # Match spec to exact rendered pixels
        spec.tag_width_m = tag_px / px_per_m
        spec.tag_height_m = tag_px / px_per_m
        spec.gap_x_m = gap_px / px_per_m
        spec.gap_y_m = gap_px / px_per_m
        spec.tag_size_m = spec.tag_width_m
        spec.gap_m = spec.gap_x_m

        grid_w = spec.cols * tag_px + (spec.cols - 1) * gap_px
        grid_h = spec.rows * tag_px + (spec.rows - 1) * gap_px
        pad = cell_px * 3
        board_img = np.full((grid_h + 2 * pad, grid_w + 2 * pad), 255, dtype=np.uint8)
        for idx, tid in enumerate(spec.ids):
            r, c = idx // spec.cols, idx % spec.cols
            x0 = pad + c * (tag_px + gap_px)
            y0 = pad + r * (tag_px + gap_px)
            mat = TAG_PATTERNS[spec.family][tid]
            for rr in range(cells):
                for cc in range(cells):
                    if mat[rr][cc] == "0":
                        board_img[
                            y0 + rr * cell_px : y0 + (rr + 1) * cell_px,
                            x0 + cc * cell_px : x0 + (cc + 1) * cell_px,
                        ] = 0

        # Project synthetic board image into virtual camera at known T_cam_board
        R_cb_gt, _ = cv2.Rodrigues(np.array([2.85, -0.25, 0.15]))  # ~180 deg flip around X (front-facing)
        T_cb_gt = np.eye(4, dtype=np.float64)
        T_cb_gt[:3, :3] = R_cb_gt
        T_cb_gt[:3, 3] = np.array([0.01, -0.005, 0.42])

        # Homography from board pixel coords -> camera image coords
        hw_m = 0.5 * (grid_w / px_per_m)
        hh_m = 0.5 * (grid_h / px_per_m)
        src_px = np.array(
            [
                [pad - 0.5, pad - 0.5],
                [pad + grid_w - 0.5, pad - 0.5],
                [pad + grid_w - 0.5, pad + grid_h - 0.5],
                [pad - 0.5, pad + grid_h - 0.5],
            ],
            dtype=np.float32,
        )
        board_3d = np.array(
            [
                [-hw_m, hh_m, 0.0],
                [hw_m, hh_m, 0.0],
                [hw_m, -hh_m, 0.0],
                [-hw_m, -hh_m, 0.0],
            ],
            dtype=np.float64,
        )
        rv_gt, _ = cv2.Rodrigues(T_cb_gt[:3, :3])
        dst_px, _ = cv2.projectPoints(board_3d, rv_gt, T_cb_gt[:3, 3], K, D)
        H = cv2.getPerspectiveTransform(src_px, dst_px.reshape(4, 2).astype(np.float32))
        cam_img = cv2.warpPerspective(cv2.GaussianBlur(board_img, (5, 5), 1.0), H, (848, 530), borderValue=240)

        det = BoardDetector(spec).detect(cam_img, K, D, min_tags=2)
        self.assertIsNotNone(det)
        assert det is not None
        self.assertEqual(det.tag_ids, [0, 1, 2, 3, 4, 5])
        pos_err_mm = float(np.linalg.norm(det.T_cam_board[:3, 3] - T_cb_gt[:3, 3]) * 1000.0)
        rot_err_deg = rot_angle_deg(T_cb_gt[:3, :3].T @ det.T_cam_board[:3, :3])
        self.assertLess(pos_err_mm, 0.5)
        self.assertLess(rot_err_deg, 0.1)

        # Synthetic 18-pose hand-eye recovery with 1 injected outlier + 0.25 px corner noise
        rng = np.random.default_rng(42)
        R_fc_gt, _ = cv2.Rodrigues(np.array([0.02, -0.015, 0.05]))
        T_fc_gt = np.eye(4, dtype=np.float64)
        T_fc_gt[:3, :3] = R_fc_gt
        T_fc_gt[:3, 3] = np.array([-0.0063, -0.0935, 0.0290])

        R_bb_gt, _ = cv2.Rodrigues(np.array([-1.4, 0.1, 0.2]))
        T_bb_gt = np.eye(4, dtype=np.float64)
        T_bb_gt[:3, :3] = R_bb_gt
        T_bb_gt[:3, 3] = np.array([0.38, 0.02, 0.16])

        obj_by_id = tag_corners_in_board(spec)
        samples = []
        for i in range(18):
            # Diverse rotations around all 3 axes looking toward T_bb_gt
            ang = 2.0 * math.pi * i / 18.0
            rvec_b = np.array([
                0.35 * math.sin(ang),
                0.35 * math.cos(ang),
                0.30 * math.sin(2.0 * ang),
            ])
            R_delta, _ = cv2.Rodrigues(rvec_b)
            # Base flange orientation roughly facing board (+Zcam -> board)
            R_cb_i = R_delta @ np.diag([1.0, -1.0, -1.0])
            t_cb_i = np.array([0.04 * math.sin(ang), 0.03 * math.cos(ang), 0.35 + 0.06 * math.sin(3 * ang)])
            T_cb_i = np.eye(4, dtype=np.float64)
            T_cb_i[:3, :3], T_cb_i[:3, 3] = R_cb_i, t_cb_i

            T_bf_i = T_bb_gt @ inv_T(T_cb_i) @ inv_T(T_fc_gt)

            # Inject noisy 2D corners (and 1 gross outlier on sample 7)
            rv_cb, _ = cv2.Rodrigues(T_cb_i[:3, :3])
            corners_by_id = {}
            for tid in spec.ids:
                obj = np.asarray(obj_by_id[tid], dtype=np.float64)
                proj, _ = cv2.projectPoints(obj, rv_cb, T_cb_i[:3, 3], K, D)
                pts = proj.reshape(4, 2) + rng.normal(0.0, 0.25, size=(4, 2))
                corners_by_id[tid] = pts.tolist()

            T_cb_meas = T_cb_i.copy()
            if i == 7:
                T_cb_meas[:3, 3] += np.array([0.025, -0.015, 0.020])
                for tid in spec.ids:
                    corners_by_id[tid] = (np.asarray(corners_by_id[tid]) + 18.0).tolist()

            samples.append(
                {
                    "index": i,
                    "enabled": True,
                    "flange": {"T": T_bf_i.tolist()},
                    "target": {"T": T_cb_meas.tolist()},
                    "corners_by_id": corners_by_id,
                }
            )

        res = solve_handeye(samples, K=K, D=D, spec=spec, auto_reject_outliers=True, use_bundle_adjustment=True)
        self.assertIn(7, res["rejected_indices"])
        T_fc_est = np.asarray(res["T_flange_cam"], dtype=np.float64)
        est_pos_err_mm = float(np.linalg.norm(T_fc_est[:3, 3] - T_fc_gt[:3, 3]) * 1000.0)
        est_rot_err_deg = rot_angle_deg(T_fc_gt[:3, :3].T @ T_fc_est[:3, :3])
        self.assertLess(est_pos_err_mm, 0.6)
        self.assertLess(est_rot_err_deg, 0.15)
        self.assertTrue(res["diversity"]["sufficient"])

        yml = yaml.safe_load(format_handeye_yaml(res, spec=spec, session_name="test"))
        self.assertEqual(yml["parent_frame"], "flange")
        self.assertEqual(yml["child_frame"], "camera_color_optical_frame")
        self.assertEqual(len(yml["translation_mm"]), 3)
        self.assertEqual(len(yml["rotation_quat_xyzw"]), 4)


if __name__ == "__main__":
    unittest.main()
