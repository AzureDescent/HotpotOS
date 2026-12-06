"""Menu and timing plan input for the Web console."""

from hotpotos.task_protocol import DEMO_FOOD_TAG_ID, parse_request, parse_task_id

SINGLE_FOOD_DEMO = {"food_tag_id": DEMO_FOOD_TAG_ID, "name": "肥牛卷", "cook_seconds": 20}
DEFAULT_TWO_DISH_MENU = (
    {"food_tag_id": 3, "name": "肥牛卷", "cook_seconds": 20},
    {"food_tag_id": 1, "name": "鱼丸", "cook_seconds": 30},
)
DEMO_MENU = (
    {"food_tag_id": DEMO_FOOD_TAG_ID, "name": "鱼丸", "cook_seconds": 240},
    {"food_tag_id": 8, "name": "土豆块", "cook_seconds": 360},
    {"food_tag_id": 9, "name": "玉米段", "cook_seconds": 480},
)
MAX_PLAN_ITEMS = 12


def _valid_seconds(seconds):
    return type(seconds) is int and 1 <= seconds <= 3600


def parse_menu(items):
    if not isinstance(items, (list, tuple)) or not 1 <= len(items) <= MAX_PLAN_ITEMS:
        raise ValueError("menu requires 1–12 entries")
    menu = {}
    seen_names = set()
    for item in items:
        if not isinstance(item, dict) or item.keys() != {"food_tag_id", "name", "cook_seconds"}:
            raise ValueError("menu entries require food_tag_id, name and cook_seconds")
        tag, name, seconds = item["food_tag_id"], item["name"], item["cook_seconds"]
        if type(tag) is not int or tag < 0 or tag in menu:
            raise ValueError("each menu entry needs a distinct nonnegative food_tag_id")
        if not isinstance(name, str):
            raise ValueError("menu entries need a name and 1–3600 cook seconds")
        clean_name = name.strip()
        if not 1 <= len(clean_name) <= 24 or not _valid_seconds(seconds):
            raise ValueError("menu entries need a name and 1–3600 cook seconds")
        if clean_name in seen_names:
            raise ValueError("each menu entry needs a distinct dish name")
        seen_names.add(clean_name)
        menu[tag] = {**item, "name": clean_name}
    return menu


def parse_plan(payload, menu):
    if not isinstance(payload, dict) or payload.keys() != {"plan_id", "items"}:
        raise ValueError("expected plan_id and items")
    parse_task_id(payload["plan_id"])
    items = payload["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_PLAN_ITEMS:
        raise ValueError("plan requires 1–12 entries")
    ids, tags = set(), set()
    for item in items:
        if not isinstance(item, dict) or item.keys() != {"task_id", "food_tag_id", "cook_seconds"}:
            raise ValueError("plan entries require task_id, food_tag_id and cook_seconds")
        task_id, tag = item["task_id"], item["food_tag_id"]
        parse_request({"task_id": task_id, "food_tag_id": tag})
        if task_id in ids or tag in tags or tag not in menu or not _valid_seconds(item["cook_seconds"]):
            raise ValueError("plan entries must have distinct configured tags and valid cook seconds")
        ids.add(task_id)
        tags.add(tag)
    return payload
