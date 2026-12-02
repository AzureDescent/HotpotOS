"""Check candidate waypoints using the vendor PiPER-X URDF."""

import argparse
import math
import xml.etree.ElementTree as ET

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

# TCP positions in base_link, in meters. See the layout notes for assumptions.
WAYPOINTS = (
    ("取篮", (0.28, -0.24, 0.102)),
    ("取篮后抬升", (0.28, -0.24, 0.27)),
    ("横移中点", (0.42, 0.0, 0.27)),
    ("远侧锅位上方", (0.28, 0.20, 0.27)),
    ("远侧锅内放篮", (0.28, 0.20, 0.19)),
    ("锅外出料位上方", (0.28, 0.36, 0.27)),
    ("锅外出料位", (0.28, 0.36, 0.102)),
)


def read_chain(urdf):
    root = ET.parse(urdf).getroot()
    chain, bounds = [], []
    for number in range(1, 7):
        joint = root.find(f"./joint[@name='joint{number}']")
        origin = joint.find("origin")
        offset = np.fromstring(origin.attrib["xyz"], sep=" ")
        rotation = Rotation.from_euler("xyz", np.fromstring(origin.attrib["rpy"], sep=" "))
        axis = np.fromstring(joint.find("axis").attrib["xyz"], sep=" ")
        limit = joint.find("limit")
        chain.append((offset, rotation, axis))
        bounds.append((float(limit.attrib["lower"]), float(limit.attrib["upper"])))
    return chain, np.array(bounds).T


def tcp_pose(chain, angles):
    position = np.zeros(3)
    attitude = Rotation.identity()
    for (offset, rotation, axis), angle in zip(chain, angles, strict=True):
        position += attitude.apply(offset)
        attitude = attitude * rotation * Rotation.from_rotvec(axis * angle)
    return position + attitude.apply([0, 0, 0.1425]), attitude


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urdf", help="厂商 piper_x_description.urdf 路径")
    parser.add_argument("--yaw", type=float, default=0, help="向下工具姿态的偏航角，单位为度")
    parser.add_argument("--base-height", type=float, default=0, help="基座比台面高多少米")
    args = parser.parse_args()
    chain, (lower, upper) = read_chain(args.urdf)
    print(f"J1 URDF 限位：{math.degrees(lower[0]):.1f}° 至 {math.degrees(upper[0]):.1f}°")
    target_rotation = Rotation.from_euler("xyz", [180, 0, args.yaw], degrees=True)
    rng = np.random.default_rng(5)
    midpoint = (lower + upper) / 2
    previous = midpoint
    all_reachable = True

    for name, (x, y, z) in WAYPOINTS:
        goal = (x, y, z - args.base_height)
        def residual(angles):
            position, attitude = tcp_pose(chain, angles)
            angle_error = (target_rotation.inv() * attitude).as_rotvec()
            return np.r_[position - goal, 0.15 * angle_error]

        seeds = [previous, midpoint, *rng.uniform(lower, upper, size=(12, 6))]
        for seed in seeds:
            solution = least_squares(residual, seed, bounds=(lower, upper), max_nfev=100)
            position_error = np.linalg.norm(solution.fun[:3])
            angle_error = np.linalg.norm(solution.fun[3:]) / 0.15
            if position_error <= 0.001 and angle_error <= math.radians(1):
                previous = solution.x
                print(f"{name} {goal} m：通过，J1={math.degrees(previous[0]):+.1f}°")
                break
        else:
            all_reachable = False
            print(f"{name} {goal} m：未在给定种子中找到解")

    return 0 if all_reachable else 1


if __name__ == "__main__":
    raise SystemExit(main())
