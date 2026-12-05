"""Shared task messages for the Web console and Task Manager."""

from uuid import UUID

SUBMIT_TOPIC = "/hotpotos/task/submit"
FEEDBACK_TOPIC = "/hotpotos/task/feedback"
DEMO_FOOD_TAG_ID = 7
TERMINAL_STATUSES = {"succeeded", "failed", "rejected"}
FEEDBACK_STATUSES = {"accepted", "running"} | TERMINAL_STATUSES


def parse_task_id(task_id):
    if not isinstance(task_id, str) or str(UUID(task_id)) != task_id:
        raise ValueError("expected a canonical UUID")
    return task_id


def parse_request(payload):
    if not isinstance(payload, dict) or payload.keys() != {"task_id", "food_tag_id"}:
        raise ValueError("expected task_id and food_tag_id")
    parse_task_id(payload["task_id"])
    food_tag_id = payload["food_tag_id"]
    if type(food_tag_id) is not int or food_tag_id < 0:
        raise ValueError("expected a nonnegative AprilTag ID")
    return payload
