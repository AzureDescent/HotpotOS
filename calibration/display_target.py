#!/usr/bin/env python3
"""Display a large, crisp, metric-calibrated AprilTag board on the laptop screen.

Pure Python stdlib (tkinter + xrandr). Automatically detects monitor pixel
dimensions and EDID physical size (mm), computes integer-cell tag sizing, writes
`calibration/target_spec.json`, and draws a physical ruler bar for quick scale
verification.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys

try:
    from .tag_patterns import (
        GRID_CELLS,
        LAYOUT_PRESETS,
        TAG_PATTERNS,
        TargetSpec,
        compute_target_spec,
    )
except ImportError:
    from tag_patterns import (  # type: ignore[no-redef]
        GRID_CELLS,
        LAYOUT_PRESETS,
        TAG_PATTERNS,
        TargetSpec,
        compute_target_spec,
    )


@dataclass
class MonitorInfo:
    name: str
    primary: bool
    width_px: int
    height_px: int
    width_mm: float
    height_mm: float
    offset_x: int
    offset_y: int


_XRANDR_RE = re.compile(
    r"^\s*\d+:\s+(\+\*|\+|\*)?(\S+)\s+(\d+)/(\d+)x(\d+)/(\d+)\+(-?\d+)\+(-?\d+)"
)


def detect_monitors() -> list[MonitorInfo]:
    """Query `xrandr --listmonitors` for exact monitor pixel and mm dimensions."""
    try:
        out = subprocess.check_output(
            ["xrandr", "--listmonitors"], text=True, stderr=subprocess.DEVNULL
        )
    except Exception:
        return []

    monitors: list[MonitorInfo] = []
    for line in out.splitlines():
        m = _XRANDR_RE.match(line)
        if not m:
            continue
        flags, name, w_px, w_mm, h_px, h_mm, ox, oy = m.groups()
        monitors.append(
            MonitorInfo(
                name=name,
                primary="*" in (flags or ""),
                width_px=int(w_px),
                height_px=int(h_px),
                width_mm=float(w_mm),
                height_mm=float(h_mm),
                offset_x=int(ox),
                offset_y=int(oy),
            )
        )
    return monitors


def pick_monitor(monitors: list[MonitorInfo], requested: str | None) -> MonitorInfo | None:
    if not monitors:
        return None
    if requested:
        for m in monitors:
            if m.name == requested:
                return m
        avail = [m.name for m in monitors]
        raise SystemExit(f"Monitor '{requested}' not found. Available: {avail}")
    for m in monitors:
        if m.primary:
            return m
    return monitors[0]


def build_spec_from_args(args: argparse.Namespace) -> tuple[TargetSpec, MonitorInfo | None]:
    monitors = detect_monitors()
    mon = pick_monitor(monitors, args.monitor)
    if mon is not None:
        sw, sh = mon.width_px, mon.height_px
        mm_w, mm_h = mon.width_mm, mon.height_mm
        name = mon.name
    else:
        import tkinter as tk

        tmp = tk.Tk()
        tmp.withdraw()
        sw, sh = tmp.winfo_screenwidth(), tmp.winfo_screenheight()
        mm_w, mm_h = float(tmp.winfo_screenmmwidth()), float(tmp.winfo_screenmmheight())
        tmp.destroy()
        name = "default"

    if args.screen_width_mm is not None:
        ratio = args.screen_width_mm / mm_w
        mm_w = float(args.screen_width_mm)
        mm_h = mm_h * ratio if args.screen_height_mm is None else float(args.screen_height_mm)
    elif args.screen_height_mm is not None:
        ratio = args.screen_height_mm / mm_h
        mm_h = float(args.screen_height_mm)
        mm_w = mm_w * ratio

    if args.measured_bar_mm is not None:
        # User measured the nominal bar (default 150 mm) physically on screen
        scale = float(args.measured_bar_mm) / float(args.ruler_mm)
        mm_w *= scale
        mm_h *= scale

    spec = compute_target_spec(
        screen_px=(sw, sh),
        screen_mm=(mm_w, mm_h),
        screen_name=name,
        layout=args.layout,
        family=args.family,
        margin_ratio=args.margin_ratio,
        gap_cells=args.gap_cells,
        start_id=args.start_id,
    )
    return spec, mon


def run_display(spec: TargetSpec, mon: MonitorInfo | None, args: argparse.Namespace) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title(f"HotpotOS Calibration Target ({spec.family} {spec.layout})")
    root.configure(bg=args.bg)

    sw, sh = spec.screen_px
    ox = mon.offset_x if mon is not None else 0
    oy = mon.offset_y if mon is not None else 0
    root.geometry(f"{sw}x{sh}+{ox}+{oy}")

    fullscreen = not args.windowed
    if fullscreen:
        root.attributes("-fullscreen", True)

    canvas = tk.Canvas(
        root,
        width=sw,
        height=sh,
        bg=args.bg,
        highlightthickness=0,
        bd=0,
    )
    canvas.pack(fill=tk.BOTH, expand=True)

    overlay_items: list[int] = []

    def draw() -> None:
        canvas.delete("all")
        overlay_items.clear()

        grid_w = spec.cols * spec.tag_px + (spec.cols - 1) * spec.gap_px
        grid_h = spec.rows * spec.tag_px + (spec.rows - 1) * spec.gap_px
        start_x = (sw - grid_w) // 2
        start_y = max(20, (sh - 90 - grid_h) // 2)

        cells = GRID_CELLS[spec.family]
        patterns = TAG_PATTERNS[spec.family]

        for idx, tid in enumerate(spec.ids):
            r = idx // spec.cols
            c = idx % spec.cols
            tx0 = start_x + c * (spec.tag_px + spec.gap_px)
            ty0 = start_y + r * (spec.tag_px + spec.gap_px)
            mat = patterns[tid]

            # Fill tag bounding box black first, then punch white cells (crisp edges, zero gaps)
            canvas.create_rectangle(
                tx0,
                ty0,
                tx0 + spec.tag_px,
                ty0 + spec.tag_px,
                fill="#000000",
                outline="",
                width=0,
            )
            for rr in range(cells):
                row_bits = mat[rr]
                for cc in range(cells):
                    if row_bits[cc] == "1":
                        x0 = tx0 + cc * spec.cell_px
                        y0 = ty0 + rr * spec.cell_px
                        canvas.create_rectangle(
                            x0,
                            y0,
                            x0 + spec.cell_px,
                            y0 + spec.cell_px,
                            fill=args.bg,
                            outline="",
                            width=0,
                        )

            lbl = canvas.create_text(
                tx0 + spec.tag_px / 2,
                ty0 + spec.tag_px + 14,
                text=f"id={tid} ({spec.tag_width_m*1000:.1f}mm)",
                fill="#666666",
                font=("DejaVu Sans Mono", 10),
            )
            overlay_items.append(lbl)

        # Physical ruler verification bar at bottom
        ruler_mm = float(args.ruler_mm)
        ruler_px = int(round(ruler_mm / spec.mm_per_px_x))
        ry = sh - 46
        rx0 = (sw - ruler_px) // 2
        rx1 = rx0 + ruler_px

        overlay_items.append(
            canvas.create_line(rx0, ry, rx1, ry, fill="#222222", width=3)
        )
        step_mm = 10.0
        n_ticks = int(round(ruler_mm / step_mm))
        for k in range(n_ticks + 1):
            tx = rx0 + int(round((k * step_mm) / spec.mm_per_px_x))
            tick_h = 14 if k % 5 == 0 else 8
            overlay_items.append(
                canvas.create_line(tx, ry - tick_h, tx, ry + 4, fill="#222222", width=2)
            )
        total_w_mm = (grid_w * spec.mm_per_px_x)
        total_h_mm = (grid_h * spec.mm_per_px_y)
        info = (
            f"Ruler: {ruler_mm:.1f} mm ({ruler_px} px)  |  "
            f"{spec.family} {spec.layout}  tag={spec.tag_width_m*1000:.2f}x{spec.tag_height_m*1000:.2f} mm  "
            f"gap={spec.gap_x_m*1000:.2f} mm  span={total_w_mm:.1f}x{total_h_mm:.1f} mm  |  "
            f"[F] Fullscreen  [I] Hide Info  [Q/Esc] Quit"
        )
        overlay_items.append(
            canvas.create_text(
                sw // 2,
                ry + 20,
                text=info,
                fill="#333333",
                font=("DejaVu Sans Mono", 11),
            )
        )

    info_visible = True

    def toggle_info(_event=None) -> None:
        nonlocal info_visible
        info_visible = not info_visible
        state = tk.NORMAL if info_visible else tk.HIDDEN
        for item in overlay_items:
            canvas.itemconfigure(item, state=state)

    def toggle_fullscreen(_event=None) -> None:
        nonlocal fullscreen
        fullscreen = not fullscreen
        root.attributes("-fullscreen", fullscreen)

    draw()
    root.bind("<Escape>", lambda _e: root.destroy())
    root.bind("q", lambda _e: root.destroy())
    root.bind("Q", lambda _e: root.destroy())
    root.bind("f", toggle_fullscreen)
    root.bind("F", toggle_fullscreen)
    root.bind("i", toggle_info)
    root.bind("I", toggle_info)
    root.mainloop()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Display AprilTag hand-eye target on laptop screen.")
    p.add_argument("--monitor", default=None, help="Monitor name from xrandr (default: primary)")
    p.add_argument("--layout", default="3x2", choices=sorted(LAYOUT_PRESETS.keys()), help="Tag grid layout")
    p.add_argument("--family", default="tag36h11", choices=sorted(GRID_CELLS.keys()), help="AprilTag family")
    p.add_argument("--start-id", type=int, default=0, help="Starting tag ID")
    p.add_argument("--gap-cells", type=float, default=2.5, help="Gap between tags in tag-cell units")
    p.add_argument("--margin-ratio", type=float, default=0.12, help="Outer screen margin ratio")
    p.add_argument("--screen-width-mm", type=float, default=None, help="Override monitor physical width (mm)")
    p.add_argument("--screen-height-mm", type=float, default=None, help="Override monitor physical height (mm)")
    p.add_argument("--ruler-mm", type=float, default=150.0, help="Nominal verification ruler bar length (mm)")
    p.add_argument("--measured-bar-mm", type=float, default=None, help="If you measured the ruler bar, enter real mm")
    p.add_argument("--bg", default="#FFFFFF", help="Background hex color (e.g. #F5F5F5 to reduce glare)")
    p.add_argument("--windowed", action="store_true", help="Start windowed instead of fullscreen")
    p.add_argument(
        "--spec-out",
        type=Path,
        default=Path(__file__).resolve().parent / "target_spec.json",
        help="Path to write TargetSpec JSON",
    )
    p.add_argument("--write-spec-only", action="store_true", help="Only write target_spec.json and exit")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    spec, mon = build_spec_from_args(args)
    spec.save(args.spec_out)
    print(
        f"TargetSpec saved to {args.spec_out}: "
        f"{spec.family} {spec.layout} ids={spec.ids} "
        f"tag={spec.tag_width_m*1000:.2f}x{spec.tag_height_m*1000:.2f}mm "
        f"gap={spec.gap_x_m*1000:.2f}mm screen={spec.screen_name} "
        f"({spec.screen_px[0]}x{spec.screen_px[1]} px, {spec.screen_mm[0]:.1f}x{spec.screen_mm[1]:.1f} mm)"
    )
    if args.write_spec_only:
        return 0
    run_display(spec, mon, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
