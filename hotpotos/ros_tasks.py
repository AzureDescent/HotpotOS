"""ROS 2 transport for the HotpotOS task protocol."""

import json
from contextlib import contextmanager
from threading import Thread

import rclpy
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from hotpotos.task_protocol import FEEDBACK_TOPIC, SUBMIT_TOPIC, parse_request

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

    rclpy.init(args=[])
    node = rclpy.create_node("hotpotos_mock_task_manager")
    try:
        publisher = node.create_publisher(String, FEEDBACK_TOPIC, QOS)

        def emit(feedback):
            if rclpy.ok():
                publisher.publish(String(data=json.dumps(feedback, ensure_ascii=False)))

        mock = MockTaskManager(food_tag_id, emit, fail_detect=fail_detect)
        try:
            def receive(message):
                try:
                    request = parse_request(json.loads(message.data))
                except (ValueError, RecursionError):
                    node.get_logger().warning("Ignoring malformed task submission")
                    return
                mock.submit(request)

            node.create_subscription(String, SUBMIT_TOPIC, receive, QOS)
            node.get_logger().info(f"Mock Task Manager ready for food_tag_id={food_tag_id}")
            rclpy.spin(node)
        finally:
            mock.close()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
