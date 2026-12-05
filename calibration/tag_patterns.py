"""Pure-Python AprilTag bit patterns and board geometry specification.

Bit matrices match OpenCV `cv2.aruco.generateImageMarker` (row-major, '0' = black,
'1' = white), including the 1-cell black outer border (8x8 for tag36h11, 7x7 for
tag25h9). Callers must surround each tag with a white quiet zone (>= 1 cell).
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
import json
from pathlib import Path
from typing import Any

# Extracted directly from OpenCV 4.11 cv2.aruco.getPredefinedDictionary(...)
TAG_PATTERNS: dict[str, dict[int, list[str]]] = {
    "tag36h11": {
        0: ["00000000", "00010000", "00110100", "00001010", "00001100", "01011100", "01010110", "00000000"],
        1: ["00000000", "01001000", "01011010", "00001100", "00011110", "01110100", "00110110", "00000000"],
        2: ["00000000", "00111000", "00010000", "01001000", "00000010", "00100100", "01110110", "00000000"],
        3: ["00000000", "00001100", "00100110", "01001010", "01110010", "01110000", "01001110", "00000000"],
        4: ["00000000", "00100010", "00000010", "00101000", "01111010", "00011110", "00101110", "00000000"],
        5: ["00000000", "00011010", "00111000", "01101010", "00110110", "01000110", "00011110", "00000000"],
        6: ["00000000", "01010000", "00100000", "01011100", "01001010", "00110100", "01000000", "00000000"],
        7: ["00000000", "00010100", "01110000", "00111010", "00010100", "00110000", "00010000", "00000000"],
        8: ["00000000", "01011010", "00101110", "01111100", "01110000", "01101010", "00001000", "00000000"],
        9: ["00000000", "00100110", "01000100", "00000100", "01101010", "01010010", "01001000", "00000000"],
        10: ["00000000", "00110000", "00111010", "01000100", "00101110", "01111000", "01011000", "00000000"],
        11: ["00000000", "01010100", "01100110", "00100010", "01010010", "01111110", "01111000", "00000000"],
    },
    "tag25h9": {
        0: ["0000000", "0100010", "0111110", "0010010", "0110100", "0101010", "0000000"],
        1: ["0000000", "0011010", "0101100", "0001010", "0100100", "0011110", "0000000"],
        2: ["0000000", "0000100", "0110110", "0010000", "0011010", "0111010", "0000000"],
        3: ["0000000", "0101100", "0011100", "0010010", "0101010", "0011110", "0000000"],
        4: ["0000000", "0011100", "0011000", "0101000", "0001110", "0010010", "0000000"],
        5: ["0000000", "0110110", "0101000", "0010010", "0010100", "0110000", "0000000"],
        6: ["0000000", "0011000", "0111110", "0101010", "0011100", "0111000", "0000000"],
        7: ["0000000", "0110100", "0101100", "0111010", "0001100", "0000010", "0000000"],
        8: ["0000000", "0111000", "0111010", "0000100", "0101010", "0110110", "0000000"],
        9: ["0000000", "0000100", "0001010", "0100100", "0101110", "0101100", "0000000"],
        10: ["0000000", "0111000", "0100100", "0011010", "0110000", "0000100", "0000000"],
        11: ["0000000", "0100000", "0010010", "0001100", "0110000", "0101000", "0000000"],
    },
}

GRID_CELLS: dict[str, int] = {"tag36h11": 8, "tag25h9": 7}

LAYOUT_PRESETS: dict[str, tuple[int, int]] = {
    "3x2": (3, 2),
    "2x2": (2, 2),
    "1x1": (1, 1),
}


@dataclass
class TargetSpec:
    """Metric and pixel geometry of the displayed AprilTag calibration target."""

    family: str
    layout: str
    cols: int
    rows: int
    ids: list[int]
    tag_size_m: float
    gap_m: float
    tag_width_m: float
    tag_height_m: float
    gap_x_m: float
    gap_y_m: float
    cell_px: int
    tag_px: int
    gap_px: int
    screen_name: str
    screen_px: tuple[int, int]
    screen_mm: tuple[float, float]
    mm_per_px_x: float
    mm_per_px_y: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "TargetSpec":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            family=str(data["family"]),
            layout=str(data["layout"]),
            cols=int(data["cols"]),
            rows=int(data["rows"]),
            ids=[int(x) for x in data["ids"]],
            tag_size_m=float(data["tag_size_m"]),
            gap_m=float(data["gap_m"]),
            tag_width_m=float(data.get("tag_width_m", data["tag_size_m"])),
            tag_height_m=float(data.get("tag_height_m", data["tag_size_m"])),
            gap_x_m=float(data.get("gap_x_m", data["gap_m"])),
            gap_y_m=float(data.get("gap_y_m", data["gap_m"])),
            cell_px=int(data["cell_px"]),
            tag_px=int(data["tag_px"]),
            gap_px=int(data["gap_px"]),
            screen_name=str(data.get("screen_name", "unknown")),
            screen_px=(int(data["screen_px"][0]), int(data["screen_px"][1])),
            screen_mm=(float(data["screen_mm"][0]), float(data["screen_mm"][1])),
            mm_per_px_x=float(data["mm_per_px_x"]),
            mm_per_px_y=float(data["mm_per_px_y"]),
        )


def compute_target_spec(
    *,
    screen_px: tuple[int, int],
    screen_mm: tuple[float, float],
    screen_name: str = "screen",
    layout: str = "3x2",
    family: str = "tag36h11",
    margin_ratio: float = 0.14,
    gap_cells: float = 2.5,
    start_id: int = 0,
) -> TargetSpec:
    """Fit the largest crisp integer-cell AprilTag grid inside the screen."""
    if layout not in LAYOUT_PRESETS:
        raise ValueError(f"Unsupported layout '{layout}', choose from {list(LAYOUT_PRESETS)}")
    if family not in GRID_CELLS:
        raise ValueError(f"Unsupported family '{family}', choose from {list(GRID_CELLS)}")

    cols, rows = LAYOUT_PRESETS[layout]
    cells = GRID_CELLS[family]
    sw, sh = screen_px
    mm_w, mm_h = screen_mm

    # Reserve bottom strip (~85 px) for ruler bar & status text so it never crowds tags.
    usable_w = sw * (1.0 - 2.0 * margin_ratio)
    usable_h = (sh - 90) * (1.0 - 1.5 * margin_ratio)

    # Width in cells: cols * cells + (cols - 1) * gap_cells
    total_cells_x = cols * cells + max(0, cols - 1) * gap_cells
    total_cells_y = rows * cells + max(0, rows - 1) * gap_cells
    cell_px = max(8, int(min(usable_w / total_cells_x, usable_h / total_cells_y)))

    tag_px = cell_px * cells
    gap_px = int(round(cell_px * gap_cells)) if (cols > 1 or rows > 1) else 0

    mm_per_px_x = mm_w / float(sw)
    mm_per_px_y = mm_h / float(sh)

    tag_w_m = tag_px * mm_per_px_x * 1e-3
    tag_h_m = tag_px * mm_per_px_y * 1e-3
    gap_x_m = gap_px * mm_per_px_x * 1e-3
    gap_y_m = gap_px * mm_per_px_y * 1e-3

    ids = [start_id + i for i in range(cols * rows)]
    max_id = max(TAG_PATTERNS[family].keys())
    if any(i < 0 or i > max_id for i in ids):
        raise ValueError(f"Tag IDs {ids} exceed embedded pattern range 0..{max_id}")

    return TargetSpec(
        family=family,
        layout=layout,
        cols=cols,
        rows=rows,
        ids=ids,
        tag_size_m=0.5 * (tag_w_m + tag_h_m),
        gap_m=0.5 * (gap_x_m + gap_y_m),
        tag_width_m=tag_w_m,
        tag_height_m=tag_h_m,
        gap_x_m=gap_x_m,
        gap_y_m=gap_y_m,
        cell_px=cell_px,
        tag_px=tag_px,
        gap_px=gap_px,
        screen_name=screen_name,
        screen_px=(sw, sh),
        screen_mm=(mm_w, mm_h),
        mm_per_px_x=mm_per_px_x,
        mm_per_px_y=mm_per_px_y,
    )


def tag_corners_in_board(spec: TargetSpec) -> dict[int, list[list[float]]]:
    """Return 3D [TL, TR, BR, BL] corner coordinates (m) in the board frame for each tag ID.

    Board frame: origin at grid center, +X right on screen, +Y up on screen, +Z out of screen.
    """
    hw = 0.5 * spec.tag_width_m
    hh = 0.5 * spec.tag_height_m
    pitch_x = spec.tag_width_m + spec.gap_x_m
    pitch_y = spec.tag_height_m + spec.gap_y_m

    out: dict[int, list[list[float]]] = {}
    for idx, tid in enumerate(spec.ids):
        r = idx // spec.cols
        c = idx % spec.cols
        cx = (c - 0.5 * (spec.cols - 1)) * pitch_x
        cy = (0.5 * (spec.rows - 1) - r) * pitch_y
        out[tid] = [
            [cx - hw, cy + hh, 0.0],  # TL
            [cx + hw, cy + hh, 0.0],  # TR
            [cx + hw, cy - hh, 0.0],  # BR
            [cx - hw, cy - hh, 0.0],  # BL
        ]
    return out
