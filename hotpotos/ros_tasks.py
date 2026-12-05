"""ROS 2 transport for the HotpotOS task protocol."""

import json
from contextlib import contextmanager
from threading import Thread

import rclpy
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor, SingleThreadedExecutor
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from hotpotos.task_protocol import FEEDBACK_TOPIC, SUBMIT_TOPIC

QOS = QoSProfile(
    history=HistoryPolicy.KEEP_LAST,
    depth=10,
    reliability=ReliabilityPolicy.RELIABLE,
    durability=DurabilityPolicy.VOLATILE,
)


class RosTaskClient:
    def __init__(self, node):
        self._node = node
        self._publisher = node.create_publisher(String, SUBMIT_TOPIC, QOS)

    def ready(self):
        return (
            rclpy.ok()
            and self._publisher.get_subscription_count() > 0
            and self._node.count_publishers(FEEDBACK_TOPIC) > 0
        )

    def submit(self, request):
        self._publisher.publish(String(data=json.dumps(request)))


@contextmanager
def open_task_client(receive_feedback):
    rclpy.init(args=[])
    node = rclpy.create_node("hotpotos_web_tasks")
    executor = SingleThreadedExecutor()
    try:
        client = RosTaskClient(node)

        def receive(message):
            try:
                feedback = json.loads(message.data)
            except (ValueError, RecursionError):
                node.get_logger().warning("Ignoring malformed task feedback JSON")
                return
            receive_feedback(feedback)

        node.create_subscription(String, FEEDBACK_TOPIC, receive, QOS)
        executor.add_node(node)

        def spin():
            try:
                executor.spin()
            except ExternalShutdownException:
                pass

        thread = Thread(target=spin, daemon=True)
        thread.start()
        try:
            yield client
        finally:
            executor.shutdown()
            thread.join()
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def serve_mock(food_tag_id, *, fail_detect):
    from hotpotos.mock_task_manager import MockTaskManager

    def create_manager(_node, emit):
        return MockTaskManager(food_tag_id, emit, fail_detect=fail_detect)

    serve_task_manager(create_manager, node_name="hotpotos_mock_task_manager")


def serve_task_manager(create_manager, *, node_name):
    rclpy.init(args=[])
    node = rclpy.create_node(node_name)
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)
    spin_thread = Thread(target=executor.spin, daemon=True)
    try:
        publisher = node.create_publisher(String, FEEDBACK_TOPIC, QOS)

        def emit(feedback):
            if rclpy.ok():
                publisher.publish(String(data=json.dumps(feedback, ensure_ascii=False)))

        manager = create_manager(node, emit)
        try:
            def receive(message):
                try:
                    manager.submit(json.loads(message.data))
                except (ValueError, RecursionError):
                    node.get_logger().warning("Ignoring malformed task submission")

            node.create_subscription(String, SUBMIT_TOPIC, receive, QOS)
            node.create_timer(1.0, manager.replay_latest)
            if manager.recovery_required:
                node.get_logger().warning("Task Manager awaiting station recovery confirmation")
            else:
                node.get_logger().info("Task Manager ready")
            spin_thread.start()
            while spin_thread.is_alive():
                spin_thread.join(timeout=0.2)
        except (KeyboardInterrupt, ExternalShutdownException):
            pass
        finally:
            # Executor is still spinning here so cancel/stop ROS callbacks complete cleanly
            manager.close()
    finally:
        executor.shutdown()
        if spin_thread.is_alive():
            spin_thread.join(timeout=2.0)
        node.destroy_node()
        rclpy.try_shutdown()
