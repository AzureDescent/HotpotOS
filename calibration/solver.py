"""Multi-tag PnP board detector and SE(3) + Bundle-Adjustment hand-eye solver."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
from typing import Any

import cv2
import numpy as np
from scipy.optimize import least_squares

try:
    from .tag_patterns import GRID_CELLS, TargetSpec, tag_corners_in_board
except ImportError:
    from tag_patterns import GRID_CELLS, TargetSpec, tag_corners_in_board  # type: ignore[no-redef]


DICT_BY_NAME = {
    "tag25h9": cv2.aruco.DICT_APRILTAG_25H9,
    "tag36h11": cv2.aruco.DICT_APRILTAG_36h11,
}

OPENCV_METHODS = {
    "Park": cv2.CALIB_HAND_EYE_PARK,
    "Tsai-Lenz": cv2.CALIB_HAND_EYE_TSAI,
    "Horaud": cv2.CALIB_HAND_EYE_HORAUD,
    "Andreff": cv2.CALIB_HAND_EYE_ANDREFF,
    "Daniilidis": cv2.CALIB_HAND_EYE_DANIILIDIS,
}


# ----------------------------------------------------------------------
# SE(3) / SO(3) math helpers
# ----------------------------------------------------------------------
def quat_to_rot(q: list[float] | np.ndarray) -> np.ndarray:
    x, y, z, w = [float(v) for v in q]
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-12:
        return np.eye(3, dtype=np.float64)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
            [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
            [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def rot_to_quat(R: np.ndarray) -> list[float]:
    m00, m01, m02 = float(R[0, 0]), float(R[0, 1]), float(R[0, 2])
    m10, m11, m12 = float(R[1, 0]), float(R[1, 1]), float(R[1, 2])
    m20, m21, m22 = float(R[2, 0]), float(R[2, 1]), float(R[2, 2])
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w, x, y, z = 0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w, x, y, z = (m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w, x, y, z = (m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w, x, y, z = (m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s
    n = math.sqrt(x * x + y * y + z * z + w * w)
    return [x / n, y / n, z / n, w / n]


def make_T(pos: list[float] | np.ndarray, quat: list[float] | np.ndarray) -> np.ndarray:
    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = quat_to_rot(quat)
    T[:3, 3] = np.asarray(pos, dtype=np.float64)
    return T


def inv_T(T: np.ndarray) -> np.ndarray:
    R_t = T[:3, :3].T
    out = np.eye(4, dtype=np.float64)
    out[:3, :3] = R_t
    out[:3, 3] = -R_t @ T[:3, 3]
    return out


def rot_angle_deg(R: np.ndarray) -> float:
    c = (float(np.trace(R)) - 1.0) * 0.5
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def mat_to_rpy_deg(R: np.ndarray) -> list[float]:
    sy = math.sqrt(float(R[0, 0]) ** 2 + float(R[1, 0]) ** 2)
    if sy > 1e-6:
        rx = math.atan2(float(R[2, 1]), float(R[2, 2]))
        ry = math.atan2(-float(R[2, 0]), sy)
        rz = math.atan2(float(R[1, 0]), float(R[0, 0]))
    else:
        rx = math.atan2(-float(R[1, 2]), float(R[1, 1]))
        ry = math.atan2(-float(R[2, 0]), sy)
        rz = 0.0
    return [math.degrees(v) for v in (rx, ry, rz)]


def rotvec_from_R(R: np.ndarray) -> np.ndarray:
    rvec, _ = cv2.Rodrigues(R.astype(np.float64))
    return rvec.reshape(3)


def R_from_rotvec(rvec: np.ndarray) -> np.ndarray:
    R, _ = cv2.Rodrigues(np.asarray(rvec, dtype=np.float64).reshape(3, 1))
    return R


def mean_se3(transforms: list[np.ndarray]) -> np.ndarray:
    positions = np.array([T[:3, 3] for T in transforms], dtype=np.float64)
    mean_p = positions.mean(axis=0)
    R_sum = np.sum([T[:3, :3] for T in transforms], axis=0)
    U, _, Vt = np.linalg.svd(R_sum)
    R_mean = U @ Vt
    if np.linalg.det(R_mean) < 0:
        U[:, -1] *= -1.0
        R_mean = U @ Vt
    out = np.eye(4, dtype=np.float64)
    out[:3, :3] = R_mean
    out[:3, 3] = mean_p
    return out


# ----------------------------------------------------------------------
# Multi-tag Board PnP Detector
# ----------------------------------------------------------------------
@dataclass
class BoardDetection:
    T_cam_board: np.ndarray
    tag_ids: list[int]
    corners_by_id: dict[int, list[list[float]]]
    reproj_rmse_px: float
    reproj_max_px: float
    ambiguous: bool
    single_tag: bool


def _tag_contrast_margin(gray: np.ndarray, corners: np.ndarray) -> float:
    h, w = gray.shape[:2]
    xs, ys = corners[:, 0], corners[:, 1]
    x0, x1 = max(0, int(math.floor(float(xs.min())))), min(w, int(math.ceil(float(xs.max()))) + 1)
    y0, y1 = max(0, int(math.floor(float(ys.min())))), min(h, int(math.ceil(float(ys.max()))) + 1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return 0.0
    p10, p90 = np.percentile(gray[y0:y1, x0:x1], [10, 90])
    return float(max(0.0, p90 - p10))


class BoardDetector:
    """Detects a known multi-tag (or single-tag) planar AprilTag board."""

    def __init__(
        self,
        spec: TargetSpec,
        *,
        min_contrast: float = 25.0,
        max_reproj_px: float = 2.0,
        min_side_px: float = 12.0,
    ) -> None:
        if spec.family not in DICT_BY_NAME:
            raise ValueError(f"Unsupported family {spec.family}")
        self.spec = spec
        self.min_contrast = float(min_contrast)
        self.max_reproj_px = float(max_reproj_px)
        self.min_side_px = float(min_side_px)
        self.obj_corners_by_id = tag_corners_in_board(spec)
        self.valid_ids = set(spec.ids)

        params = cv2.aruco.DetectorParameters()
        params.errorCorrectionRate = 0.0
        # APRILTAG corner refinement gives ~7x lower reprojection noise than SUBPIX,
        # and uses pixel-edge origin (0,0 at top-left of pixel 0) rather than OpenCV's
        # pixel-center origin, so we subtract 0.5 px below to align with K / projectPoints.
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_APRILTAG
        self.detector = cv2.aruco.ArucoDetector(
            cv2.aruco.getPredefinedDictionary(DICT_BY_NAME[spec.family]), params
        )

    def detect(
        self,
        gray: np.ndarray,
        K: np.ndarray,
        D: np.ndarray,
        *,
        min_tags: int = 1,
    ) -> BoardDetection | None:
        raw_corners, raw_ids, _ = self.detector.detectMarkers(gray)
        if raw_ids is None or len(raw_ids) == 0:
            return None

        corners_by_id: dict[int, np.ndarray] = {}
        for i, raw_id in enumerate(raw_ids.flatten()):
            tid = int(raw_id)
            if tid not in self.valid_ids or tid in corners_by_id:
                continue
            pts = raw_corners[i].reshape(4, 2).astype(np.float64) - 0.5
            sides = [
                float(np.linalg.norm(pts[(k + 1) % 4] - pts[k])) for k in range(4)
            ]
            if min(sides) < self.min_side_px:
                continue
            if _tag_contrast_margin(gray, pts) < self.min_contrast:
                continue
            corners_by_id[tid] = pts

        if len(corners_by_id) < min_tags:
            return None

        tag_ids = sorted(corners_by_id.keys())
        obj_pts = np.vstack(
            [np.asarray(self.obj_corners_by_id[tid], dtype=np.float64) for tid in tag_ids]
        )
        img_pts = np.vstack([corners_by_id[tid] for tid in tag_ids])

        single_tag = len(tag_ids) == 1
        pnp_flag = cv2.SOLVEPNP_IPPE_SQUARE if single_tag else cv2.SOLVEPNP_IPPE

        try:
            ok, rvecs, tvecs, _ = cv2.solvePnPGeneric(
                obj_pts, img_pts, K, D, flags=pnp_flag
            )
        except cv2.error:
            ok, rvec, tvec = cv2.solvePnP(
                obj_pts, img_pts, K, D, flags=cv2.SOLVEPNP_ITERATIVE
            )
            rvecs, tvecs = ([rvec], [tvec]) if ok else ([], [])

        if not ok or not rvecs:
            return None

        # Evaluate physical candidates: positive Z, board +Z pointing back toward camera (R[2,2] < 0)
        cands: list[tuple[float, float, np.ndarray, np.ndarray]] = []
        for rv, tv in zip(rvecs, tvecs):
            R_c, _ = cv2.Rodrigues(rv)
            t_c = tv.reshape(3)
            if t_c[2] <= 0.05 or R_c[2, 2] >= 0.0:
                continue
            proj, _ = cv2.projectPoints(obj_pts, rv, tv, K, D)
            errs = np.linalg.norm(proj.reshape(-1, 2) - img_pts, axis=1)
            rmse = float(np.sqrt(np.mean(errs ** 2)))
            max_e = float(np.max(errs))
            cands.append((rmse, max_e, rv, tv))

        if not cands:
            return None

        cands.sort(key=lambda item: item[0])
        best_rmse, best_max, best_rv, best_tv = cands[0]
        ambiguous = (
            single_tag
            and len(cands) > 1
            and abs(cands[1][0] - best_rmse) < max(0.5, 0.20 * max(best_rmse, 1e-6))
        )

        # Levenberg-Marquardt refinement on all visible corners
        try:
            best_rv, best_tv = cv2.solvePnPRefineLM(
                obj_pts, img_pts, K, D, best_rv, best_tv
            )
            proj, _ = cv2.projectPoints(obj_pts, best_rv, best_tv, K, D)
            errs = np.linalg.norm(proj.reshape(-1, 2) - img_pts, axis=1)
            best_rmse = float(np.sqrt(np.mean(errs ** 2)))
            best_max = float(np.max(errs))
        except cv2.error:
            pass

        if best_rmse > self.max_reproj_px:
            return None

        R, _ = cv2.Rodrigues(best_rv)
        t = best_tv.reshape(3)
        if t[2] <= 0.05 or R[2, 2] >= 0.0:
            return None

        T_cam_board = np.eye(4, dtype=np.float64)
        T_cam_board[:3, :3] = R
        T_cam_board[:3, 3] = t

        return BoardDetection(
            T_cam_board=T_cam_board,
            tag_ids=tag_ids,
            corners_by_id={tid: corners_by_id[tid].tolist() for tid in tag_ids},
            reproj_rmse_px=best_rmse,
            reproj_max_px=best_max,
            ambiguous=ambiguous,
            single_tag=single_tag,
        )


# ----------------------------------------------------------------------
# Hand-Eye Solvers (Linear + SE(3) + Bundle Adjustment + LOOCV)
# ----------------------------------------------------------------------
def _solve_opencv(
    T_bf_list: list[np.ndarray], T_cb_list: list[np.ndarray], method: str
) -> np.ndarray:
    R_g2b = [T[:3, :3] for T in T_bf_list]
    t_g2b = [T[:3, 3].reshape(3, 1) for T in T_bf_list]
    R_t2c = [T[:3, :3] for T in T_cb_list]
    t_t2c = [T[:3, 3].reshape(3, 1) for T in T_cb_list]
    R_c2g, t_c2g = cv2.calibrateHandEye(
        R_g2b, t_g2b, R_t2c, t_t2c, method=OPENCV_METHODS[method]
    )
    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = R_c2g
    T[:3, 3] = t_c2g.reshape(3)
    return T


def _target_consistency(
    T_flange_cam: np.ndarray, T_bf_list: list[np.ndarray], T_cb_list: list[np.ndarray]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    T_bb_list = [T_bf @ T_flange_cam @ T_cb for T_bf, T_cb in zip(T_bf_list, T_cb_list)]
    T_mean = mean_se3(T_bb_list)
    pos_errs_mm = np.array(
        [np.linalg.norm(T[:3, 3] - T_mean[:3, 3]) * 1000.0 for T in T_bb_list],
        dtype=np.float64,
    )
    rot_errs_deg = np.array(
        [rot_angle_deg(T_mean[:3, :3].T @ T[:3, :3]) for T in T_bb_list],
        dtype=np.float64,
    )
    return T_mean, pos_errs_mm, rot_errs_deg


def _refine_se3(
    T_fc_init: np.ndarray,
    T_bf_list: list[np.ndarray],
    T_cb_list: list[np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    """Refine T_flange_cam and T_base_board jointly by minimizing SE(3) consistency residuals."""
    T_bb_init = mean_se3([T_bf @ T_fc_init @ T_cb for T_bf, T_cb in zip(T_bf_list, T_cb_list)])

    def residuals(x: np.ndarray) -> np.ndarray:
        R_fc = R_from_rotvec(x[0:3]) @ T_fc_init[:3, :3]
        t_fc = T_fc_init[:3, 3] + x[3:6]
        T_fc = np.eye(4, dtype=np.float64)
        T_fc[:3, :3], T_fc[:3, 3] = R_fc, t_fc

        R_bb = R_from_rotvec(x[6:9]) @ T_bb_init[:3, :3]
        t_bb = T_bb_init[:3, 3] + x[9:12]

        res = []
        for T_bf, T_cb in zip(T_bf_list, T_cb_list):
            T_pred = T_bf @ T_fc @ T_cb
            dp_mm = (T_pred[:3, 3] - t_bb) * 1000.0
            dR = R_bb.T @ T_pred[:3, :3]
            dtheta_deg = np.rad2deg(rotvec_from_R(dR))
            res.extend((dp_mm / 1.0).tolist())
            res.extend((dtheta_deg / 0.5).tolist())
        return np.asarray(res, dtype=np.float64)

    sol = least_squares(residuals, np.zeros(12, dtype=np.float64), loss="soft_l1", f_scale=2.0)
    x = sol.x
    T_fc_opt = np.eye(4, dtype=np.float64)
    T_fc_opt[:3, :3] = R_from_rotvec(x[0:3]) @ T_fc_init[:3, :3]
    T_fc_opt[:3, 3] = T_fc_init[:3, 3] + x[3:6]

    T_bb_opt = np.eye(4, dtype=np.float64)
    T_bb_opt[:3, :3] = R_from_rotvec(x[6:9]) @ T_bb_init[:3, :3]
    T_bb_opt[:3, 3] = T_bb_init[:3, 3] + x[9:12]
    return T_fc_opt, T_bb_opt


def _refine_bundle_adjustment(
    T_fc_init: np.ndarray,
    T_bb_init: np.ndarray,
    T_bf_list: list[np.ndarray],
    corners_list: list[dict[int, list[list[float]]]],
    obj_corners_by_id: dict[int, list[list[float]]],
    K: np.ndarray,
    D: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Minimize 2D corner reprojection error across all samples jointly over T_flange_cam and T_base_board."""
    T_fb_list = [inv_T(T_bf) for T_bf in T_bf_list]
    packed_obs: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    for T_fb, cmap in zip(T_fb_list, corners_list):
        tids = sorted(int(k) for k in cmap.keys() if int(k) in obj_corners_by_id)
        if not tids:
            continue
        obj_pts = np.vstack([np.asarray(obj_corners_by_id[tid], dtype=np.float64) for tid in tids])
        img_pts = np.vstack([np.asarray(cmap[tid], dtype=np.float64) for tid in tids])
        packed_obs.append((T_fb, obj_pts, img_pts))

    def residuals(x: np.ndarray) -> np.ndarray:
        R_fc = R_from_rotvec(x[0:3]) @ T_fc_init[:3, :3]
        t_fc = T_fc_init[:3, 3] + x[3:6]
        T_fc = np.eye(4, dtype=np.float64)
        T_fc[:3, :3], T_fc[:3, 3] = R_fc, t_fc
        T_cf = inv_T(T_fc)

        R_bb = R_from_rotvec(x[6:9]) @ T_bb_init[:3, :3]
        t_bb = T_bb_init[:3, 3] + x[9:12]
        T_bb = np.eye(4, dtype=np.float64)
        T_bb[:3, :3], T_bb[:3, 3] = R_bb, t_bb

        res = []
        for T_fb, obj_pts, img_pts in packed_obs:
            T_cb = T_cf @ T_fb @ T_bb
            rv, _ = cv2.Rodrigues(T_cb[:3, :3])
            proj, _ = cv2.projectPoints(obj_pts, rv, T_cb[:3, 3].reshape(3, 1), K, D)
            diff = proj.reshape(-1, 2) - img_pts
            res.append(diff.reshape(-1))
        return np.concatenate(res)

    sol = least_squares(residuals, np.zeros(12, dtype=np.float64), loss="soft_l1", f_scale=1.5)
    x = sol.x
    T_fc_opt = np.eye(4, dtype=np.float64)
    T_fc_opt[:3, :3] = R_from_rotvec(x[0:3]) @ T_fc_init[:3, :3]
    T_fc_opt[:3, 3] = T_fc_init[:3, 3] + x[3:6]

    T_bb_opt = np.eye(4, dtype=np.float64)
    T_bb_opt[:3, :3] = R_from_rotvec(x[6:9]) @ T_bb_init[:3, :3]
    T_bb_opt[:3, 3] = T_bb_init[:3, 3] + x[9:12]

    final_res = residuals(x)
    rmse_px = float(np.sqrt(np.mean(final_res.reshape(-1, 2) ** 2) * 2.0))
    return T_fc_opt, T_bb_opt, rmse_px


def compute_motion_diversity(T_bf_list: list[np.ndarray]) -> dict[str, Any]:
    """Measure 3-axis rotational diversity of flange poses (necessary for AX=XB observability)."""
    if len(T_bf_list) < 2:
        return {"max_pair_deg": 0.0, "weakest_axis_deg": 0.0, "sufficient": False}

    rotvecs = []
    max_pair = 0.0
    R0 = T_bf_list[0][:3, :3]
    for i, Ti in enumerate(T_bf_list):
        rotvecs.append(np.rad2deg(rotvec_from_R(R0.T @ Ti[:3, :3])))
        for j in range(i + 1, len(T_bf_list)):
            ang = rot_angle_deg(Ti[:3, :3].T @ T_bf_list[j][:3, :3])
            if ang > max_pair:
                max_pair = ang

    rv = np.asarray(rotvecs, dtype=np.float64)
    rv_centered = rv - rv.mean(axis=0, keepdims=True)
    _, svals, _ = np.linalg.svd(rv_centered, full_matrices=False)
    # Peak-to-peak projection spread along each principal rotation axis
    # If svals[2] is near zero, all motions rotated around <=2 axes (degenerate for t_flange_cam!).
    _, _, vt = np.linalg.svd(rv_centered, full_matrices=False)
    proj = rv_centered @ vt.T
    axis_spans = [float(proj[:, k].max() - proj[:, k].min()) for k in range(min(3, proj.shape[1]))]
    weakest = min(axis_spans) if len(axis_spans) == 3 else 0.0
    return {
        "max_pair_deg": round(float(max_pair), 1),
        "axis_spans_deg": [round(v, 1) for v in axis_spans],
        "weakest_axis_deg": round(float(weakest), 1),
        "sufficient": bool(max_pair >= 20.0 and weakest >= 10.0),
    }


def solve_handeye(
    samples: list[dict[str, Any]],
    *,
    method: str = "Auto",
    auto_reject_outliers: bool = True,
    use_bundle_adjustment: bool = True,
    K: np.ndarray | None = None,
    D: np.ndarray | None = None,
    spec: TargetSpec | None = None,
) -> dict[str, Any]:
    """Solve eye-in-hand T_flange_cam from collected samples with diagnostics and LOOCV."""
    indexed = [(i, s) for i, s in enumerate(samples) if s.get("enabled", True)]
    if len(indexed) < 4:
        raise ValueError(f"Need at least 4 enabled samples, got {len(indexed)}")

    orig_indices = [i for i, _ in indexed]
    T_bf_all = [np.asarray(s["flange"]["T"], dtype=np.float64) for _, s in indexed]
    T_cb_all = [np.asarray(s["target"]["T"], dtype=np.float64) for _, s in indexed]

    # Evaluate linear methods
    candidates: dict[str, tuple[np.ndarray, float]] = {}
    candidate_names = list(OPENCV_METHODS.keys()) if method == "Auto" else [method]
    for name in candidate_names:
        if name not in OPENCV_METHODS:
            raise ValueError(f"Unknown method '{name}'")
        try:
            T_lin = _solve_opencv(T_bf_all, T_cb_all, name)
            _, pos_e, rot_e = _target_consistency(T_lin, T_bf_all, T_cb_all)
            score = float(np.mean(pos_e) + 2.0 * np.mean(rot_e))
            candidates[name] = (T_lin, score)
        except cv2.error:
            continue

    if not candidates:
        raise RuntimeError("All OpenCV calibrateHandEye solvers failed on current samples")

    best_lin_name = min(candidates.keys(), key=lambda k: candidates[k][1])
    T_lin_init = candidates[best_lin_name][0]

    # Conservative outlier rejection
    kept_mask = [True] * len(indexed)
    if auto_reject_outliers and len(indexed) >= 8:
        max_drop = max(1, len(indexed) // 4)
        for _ in range(max_drop):
            act = [idx for idx, flag in enumerate(kept_mask) if flag]
            if len(act) <= 6:
                break
            T_cur = _solve_opencv([T_bf_all[k] for k in act], [T_cb_all[k] for k in act], best_lin_name)
            _, pos_e, rot_e = _target_consistency(T_cur, [T_bf_all[k] for k in act], [T_cb_all[k] for k in act])
            med_pos = max(0.5, float(np.median(pos_e)))
            med_rot = max(0.25, float(np.median(rot_e)))
            worst_pos_i = int(np.argmax(pos_e))
            worst_rot_i = int(np.argmax(rot_e))
            bad_i = None
            if pos_e[worst_pos_i] > max(8.0, 3.5 * med_pos):
                bad_i = act[worst_pos_i]
            elif rot_e[worst_rot_i] > max(3.5, 3.5 * med_rot):
                bad_i = act[worst_rot_i]
            if bad_i is None:
                break
            kept_mask[bad_i] = False

    kept_local = [k for k, f in enumerate(kept_mask) if f]
    kept_orig_indices = [orig_indices[k] for k in kept_local]
    rejected_orig_indices = [orig_indices[k] for k, f in enumerate(kept_mask) if not f]

    T_bf_kept = [T_bf_all[k] for k in kept_local]
    T_cb_kept = [T_cb_all[k] for k in kept_local]

    T_lin_kept = _solve_opencv(T_bf_kept, T_cb_kept, best_lin_name)
    T_fc_opt, T_bb_opt = _refine_se3(T_lin_kept, T_bf_kept, T_cb_kept)
    solver_tag = f"MultiTag_{best_lin_name}_SE3_Opt"
    reproj_rmse_px = None

    # Optional 2D bundle adjustment if corners + intrinsics + spec are available
    if (
        use_bundle_adjustment
        and K is not None
        and D is not None
        and spec is not None
        and all("corners_by_id" in indexed[k][1] and indexed[k][1]["corners_by_id"] for k in kept_local)
    ):
        obj_by_id = tag_corners_in_board(spec)
        corners_kept = [
            {int(tid): pts for tid, pts in indexed[k][1]["corners_by_id"].items()}
            for k in kept_local
        ]
        T_fc_opt, T_bb_opt, reproj_rmse_px = _refine_bundle_adjustment(
            T_fc_opt, T_bb_opt, T_bf_kept, corners_kept, obj_by_id, K, D
        )
        solver_tag = f"MultiTag_{best_lin_name}_SE3_BA"

    # Per-sample residuals against ALL enabled samples (so rejected outliers show their true residual)
    T_mean_kept, pos_errs_kept, rot_errs_kept = _target_consistency(T_fc_opt, T_bf_kept, T_cb_kept)
    per_sample_residuals = []
    for k, orig_i in enumerate(orig_indices):
        T_bb_k = T_bf_all[k] @ T_fc_opt @ T_cb_all[k]
        p_err = float(np.linalg.norm(T_bb_k[:3, 3] - T_mean_kept[:3, 3]) * 1000.0)
        r_err = float(rot_angle_deg(T_mean_kept[:3, :3].T @ T_bb_k[:3, :3]))
        per_sample_residuals.append(
            {
                "index": orig_i,
                "kept": bool(kept_mask[k]),
                "pos_err_mm": round(p_err, 2),
                "rot_err_deg": round(r_err, 2),
            }
        )

    # LOOCV on kept samples
    loocv_pos: list[float] = []
    loocv_rot: list[float] = []
    if len(T_bf_kept) >= 6:
        for hold in range(len(T_bf_kept)):
            sub_bf = [T_bf_kept[j] for j in range(len(T_bf_kept)) if j != hold]
            sub_cb = [T_cb_kept[j] for j in range(len(T_cb_kept)) if j != hold]
            try:
                T_l = _solve_opencv(sub_bf, sub_cb, best_lin_name)
                T_h, T_b = _refine_se3(T_l, sub_bf, sub_cb)
                T_pred = T_bf_kept[hold] @ T_h @ T_cb_kept[hold]
                loocv_pos.append(float(np.linalg.norm(T_pred[:3, 3] - T_b[:3, 3]) * 1000.0))
                loocv_rot.append(float(rot_angle_deg(T_b[:3, :3].T @ T_pred[:3, :3])))
            except Exception:
                continue

    diversity = compute_motion_diversity(T_bf_kept)

    return {
        "method": solver_tag,
        "linear_method": best_lin_name,
        "T_flange_cam": T_fc_opt.tolist(),
        "T_base_board": T_mean_kept.tolist(),
        "xyz_mm": [round(float(v) * 1000.0, 2) for v in T_fc_opt[:3, 3]],
        "rpy_deg": [round(v, 2) for v in mat_to_rpy_deg(T_fc_opt[:3, :3])],
        "quat_xyzw": [round(float(v), 6) for v in rot_to_quat(T_fc_opt[:3, :3])],
        "samples_total": len(samples),
        "samples_enabled": len(indexed),
        "samples_kept": len(kept_local),
        "kept_indices": kept_orig_indices,
        "rejected_indices": rejected_orig_indices,
        "target_spread_mean_mm": round(float(np.mean(pos_errs_kept)), 2),
        "target_spread_median_mm": round(float(np.median(pos_errs_kept)), 2),
        "target_spread_max_mm": round(float(np.max(pos_errs_kept)), 2),
        "target_spread_mean_deg": round(float(np.mean(rot_errs_kept)), 2),
        "target_spread_max_deg": round(float(np.max(rot_errs_kept)), 2),
        "loocv_pos_mm": round(float(np.mean(loocv_pos)), 2) if loocv_pos else None,
        "loocv_rot_deg": round(float(np.mean(loocv_rot)), 2) if loocv_rot else None,
        "reproj_rmse_px": round(reproj_rmse_px, 3) if reproj_rmse_px is not None else None,
        "diversity": diversity,
        "per_sample": per_sample_residuals,
    }


def format_handeye_yaml(
    result: dict[str, Any],
    spec: TargetSpec | None = None,
    session_name: str = "",
) -> str:
    """Format solved T_flange_cam as HotPotter-compatible handeye.yaml."""
    lines = [
        "# Generated by HotpotOS screen-AprilTag hand-eye calibration",
        "parent_frame: flange",
        "child_frame: camera_color_optical_frame",
        f"translation_mm: {result['xyz_mm']}",
        f"rotation_quat_xyzw: {result['quat_xyzw']}",
        "meta:",
        f"  method: {result['method']}",
        f"  samples: {result['samples_kept']}",
        f"  source_samples: {result['samples_enabled']}",
        f"  kept_indices: {result['kept_indices']}",
        f"  target_spread_mean_mm: {result['target_spread_mean_mm']}",
        f"  target_spread_median_mm: {result['target_spread_median_mm']}",
        f"  target_spread_max_mm: {result['target_spread_max_mm']}",
        f"  target_spread_mean_deg: {result['target_spread_mean_deg']}",
        f"  loocv_pos_mm: {result['loocv_pos_mm']}",
        f"  loocv_rot_deg: {result['loocv_rot_deg']}",
        f"  reproj_rmse_px: {result['reproj_rmse_px']}",
    ]
    if spec is not None:
        lines.extend([
            f"  target_family: {spec.family}",
            f"  target_layout: {spec.layout}",
            f"  target_ids: {spec.ids}",
            f"  tag_width_mm: {round(spec.tag_width_m * 1000.0, 3)}",
            f"  tag_height_mm: {round(spec.tag_height_m * 1000.0, 3)}",
            f"  gap_mm: {round(spec.gap_m * 1000.0, 3)}",
        ])
    if session_name:
        lines.append(f"  session: {session_name}")
    lines.append(f"  date: \"{datetime.now().isoformat(timespec='seconds')}\"")
    return "\n".join(lines) + "\n"
