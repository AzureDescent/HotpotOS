"""Add the HotpotOS pot to the running MoveIt planning scene."""

import argparse
import math

import rclpy
from geometry_msgs.msg import Pose
from moveit_msgs.msg import CollisionObject
from moveit_msgs.srv import ApplyPlanningScene
from shape_msgs.msg import SolidPrimitive


def make_pot(x, y, base_height):
    radius = 0.16
    height = 0.13
    depth = 0.10
    wall = 0.003
    segments = 32
    bottom = height - depth

    pot = CollisionObject()
    pot.header.frame_id = "base_link"
    pot.id = "hotpotos_pot"
    pot.operation = CollisionObject.ADD

    def add_shape(kind, dimensions, px, py, z, yaw=0.0):
        shape = SolidPrimitive(type=kind, dimensions=dimensions)
        pose = Pose()
        pose.position.x = px
        pose.position.y = py
        pose.position.z = z - base_height
        pose.orientation.z = math.sin(yaw / 2)
        pose.orientation.w = math.cos(yaw / 2)
        pot.primitives.append(shape)
        pot.primitive_poses.append(pose)

    add_shape(SolidPrimitive.CYLINDER, [bottom, radius], x, y, bottom / 2)

    # Each box forms one tangent side of the polygonal wall.
    half_angle = math.pi / segments
    outer_apothem = radius * math.cos(half_angle)
    wall_center = outer_apothem - wall / 2
    side_length = 2 * radius * math.sin(half_angle)
    for index in range(segments):
        yaw = 2 * math.pi * index / segments
        add_shape(
            SolidPrimitive.BOX, [wall, side_length, depth],
            x + wall_center * math.cos(yaw), y + wall_center * math.sin(yaw),
            bottom + depth / 2, yaw,
        )
    return pot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--x", type=float, default=0.36, help="锅中心 X，单位米")
    parser.add_argument("--y", type=float, default=0.12, help="锅中心 Y，单位米")
    parser.add_argument("--base-height", type=float, default=0.0, help="基座高出台面多少米")
    args = parser.parse_args()
    if not all(math.isfinite(value) for value in (args.x, args.y, args.base_height)):
        parser.error("坐标和高度必须是有限数值")

    rclpy.init()
    node = rclpy.create_node("hotpotos_add_pot")
    try:
        client = node.create_client(ApplyPlanningScene, "/apply_planning_scene")
        if not client.wait_for_service(timeout_sec=8):
            raise SystemExit("未找到 /apply_planning_scene，请先启动 MoveIt。")
        request = ApplyPlanningScene.Request()
        request.scene.is_diff = True
        request.scene.robot_state.is_diff = True
        request.scene.world.collision_objects = [make_pot(args.x, args.y, args.base_height)]
        response = client.call_async(request)
        rclpy.spin_until_future_complete(node, response, timeout_sec=8)
        if not response.done() or not response.result().success:
            raise SystemExit("MoveIt 未确认添加锅模型。")
        print("已添加 hotpotos_pot：直径 32 cm，高 13 cm，内深 10 cm。")
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
