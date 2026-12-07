"""Serve the localhost-only HotpotOS Task Manager console."""

import argparse
import json
import logging
import math
import time
import uuid
from contextlib import ExitStack
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
import urllib.error
import urllib.request
from urllib.parse import urlparse

from hotpotos.chat import ChatAssistant, describe_task, parse_chat, parse_persona, parse_proactive
from hotpotos.food_vision import FoodVisionError, recognize_dishes_from_snapshot
from hotpotos.menu import DEFAULT_TWO_DISH_MENU, DEMO_MENU, SINGLE_FOOD_DEMO, parse_menu, parse_plan
from hotpotos.mock_task_manager import MockTaskManager
from hotpotos.task_protocol import (
    FEEDBACK_STATUSES,
    TERMINAL_STATUSES,
    parse_request,
    parse_task_id,
)
from hotpotos.telemetry import DEFAULT_BACKEND_URL, TelemetryBridge

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/console.js": ("console.js", "text/javascript"),
    "/arm_twin.js": ("arm_twin.js", "text/javascript"),
    "/planning_scene.js": ("planning_scene.js", "text/javascript"),
    "/chat.js": ("chat.js", "text/javascript"),
    "/ddc2026.svg": ("ddc2026.svg", "image/svg+xml"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/favicon.ico": ("favicon.svg", "image/svg+xml"),
    "/hotpot-hero.webp": ("hotpot-hero.webp", "image/webp"),
}
ACK_TIMEOUT_SECONDS = 3
ACTIVE_PLAN_STATUSES = {"queued", "submitted", "unconfirmed", "accepted", "running", "timing"}
ARM_BUSY_STATUSES = {"queued", "submitted", "unconfirmed", "accepted", "running"}


def _free_pot_slot_by_food(pot_slots_path, food_tag_id):
    if not pot_slots_path:
        return False
    path = Path(pot_slots_path)
    if not path.is_file():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("occupied"), dict):
            return False
        occ = raw["occupied"]
        freed = [k for k, v in occ.items() if int(v) == int(food_tag_id)]
        if not freed:
            return False
        for k in freed:
            del occ[k]
        path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception as exc:
        logging.warning("Failed to free pot slot in %s: %s", path, exc)
        return False


def _clear_all_pot_slots(pot_slots_path):
    if not pot_slots_path:
        return False
    path = Path(pot_slots_path)
    if not path.is_file():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raw = {}
        raw["occupied"] = {}
        path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception as exc:
        logging.warning("Failed to clear pot slots in %s: %s", path, exc)
        return False


class ConsoleTasks:
    def __init__(self, clock=time.monotonic, *, auto_retrieve=False):
        self._clock = clock
        self._auto_retrieve = bool(auto_retrieve)
        self._lock = Lock()
        self._current_id = None
        self._tasks = {}
        self._ack_deadline = 0
        self._plan = None
        self._last_submitted_plan = None
        self._cook_deadlines = {}
        self._retrieve_tags = {}
        self._auto_retrieved_ids = set()

    def _snapshot(self, task):
        if task["status"] == "submitted" and self._clock() >= self._ack_deadline:
            return {**task, "status": "unconfirmed"}
        return task

    def status(self):
        with self._lock:
            return self._snapshot(self._tasks.get(self._current_id, {"status": "idle"}))

    def dashboard(self):
        with self._lock:
            current = self._snapshot(self._tasks.get(self._current_id, {"status": "idle"}))
            return {**current, "plan": self._plan_snapshot(), "auto_retrieve": self._auto_retrieve}

    def _plan_snapshot(self):
        if self._plan is None:
            return None
        now = self._clock()
        rows = []
        for item in self._plan["items"]:
            task_id = item["task_id"]
            row = {**item, **self._snapshot(self._tasks[task_id])}
            if task_id in self._cook_deadlines:
                remaining = max(0, math.ceil(self._cook_deadlines[task_id] - now))
                row.update(status="timing" if remaining else "ready", remaining_seconds=remaining)
            rows.append(row)
        states = {row["status"] for row in rows}
        return {
            "plan_id": self._plan["plan_id"], "items": rows,
            "active": bool(states & ACTIVE_PLAN_STATUSES),
            "paused": "queued" in states and bool(states & {"failed", "rejected"}),
        }

    def _busy(self):
        return (
            self._current_id is not None
            and self._tasks[self._current_id]["status"] not in (TERMINAL_STATUSES | {"retrieved"})
        )

    def _arm_busy_locked(self, plan_snapshot=None):
        if self._busy():
            return True
        if plan_snapshot:
            return any(row["status"] in ARM_BUSY_STATUSES for row in plan_snapshot["items"])
        return False

    def create_plan(self, plan, client):
        with self._lock:
            if self._last_submitted_plan and self._last_submitted_plan["plan_id"] == plan["plan_id"]:
                if plan == self._last_submitted_plan:
                    return HTTPStatus.OK, self._plan_snapshot()
                return HTTPStatus.CONFLICT, {"message": "该计划 ID 已用于其他食材"}
            previous = self._plan_snapshot()
            if self._arm_busy_locked(previous):
                return HTTPStatus.CONFLICT, {"message": "机械臂正在执行下锅队列，请等本轮进锅后再追加"}
            if any(item["task_id"] in self._tasks for item in plan["items"]):
                return HTTPStatus.CONFLICT, {"message": "计划含已使用的任务 ID"}
            kept_items = [
                {
                    "task_id": row["task_id"],
                    "food_tag_id": row["food_tag_id"],
                    "cook_seconds": row["cook_seconds"],
                }
                for row in (previous["items"] if previous else [])
                if row["status"] in {"timing", "ready"}
            ]
            in_pot_tags = {item["food_tag_id"] for item in kept_items}
            dup_tags = [item["food_tag_id"] for item in plan["items"] if item["food_tag_id"] in in_pot_tags]
            if dup_tags:
                return HTTPStatus.CONFLICT, {
                    "message": f"Tag {dup_tags[0]} 仍在锅内未取出，请先点击「取出」或「强制删除」后再下锅"
                }
            if not client.ready():
                return HTTPStatus.SERVICE_UNAVAILABLE, {"message": "等待 Task Manager 连接"}
            kept_ids = {item["task_id"] for item in kept_items}
            for tid in list(self._cook_deadlines):
                if tid not in kept_ids:
                    del self._cook_deadlines[tid]
            self._last_submitted_plan = plan
            self._plan = {"plan_id": plan["plan_id"], "items": kept_items + list(plan["items"])}
            for item in plan["items"]:
                self._tasks[item["task_id"]] = {
                    "task_id": item["task_id"], "food_tag_id": item["food_tag_id"], "status": "queued",
                }
            return HTTPStatus.ACCEPTED, self._plan_snapshot()

    def delete_plan_item(self, task_id, *, force=False, pot_slots_path=None):
        with self._lock:
            if not self._plan:
                return HTTPStatus.NOT_FOUND, {"message": "找不到该任务记录"}
            target = next((item for item in self._plan["items"] if item["task_id"] == task_id), None)
            if target is None:
                return HTTPStatus.NOT_FOUND, {"message": "找不到该任务记录"}
            snap = self._snapshot(self._tasks[task_id])
            if snap["status"] in {"submitted", "unconfirmed", "accepted", "running"} and not force:
                return HTTPStatus.CONFLICT, {"message": "该任务正在执行中，请使用强制删除"}
            self._plan["items"] = [item for item in self._plan["items"] if item["task_id"] != task_id]
            self._cook_deadlines.pop(task_id, None)
            self._auto_retrieved_ids.discard(task_id)
            if snap["status"] not in TERMINAL_STATUSES:
                self._tasks[task_id]["status"] = "skipped"
            if self._current_id == task_id:
                self._current_id = None
            if not self._plan["items"]:
                self._plan = None
            food_tag_id = target["food_tag_id"]
        _free_pot_slot_by_food(pot_slots_path, food_tag_id)
        with self._lock:
            return HTTPStatus.OK, self._plan_snapshot()

    def clear_finished(self):
        with self._lock:
            if not self._plan:
                return HTTPStatus.OK, None
            finished = {"retrieved", "failed", "rejected", "skipped"}
            kept = []
            for item in self._plan["items"]:
                tid = item["task_id"]
                snap = self._snapshot(self._tasks[tid])
                if snap["status"] in finished and tid not in self._cook_deadlines:
                    continue
                kept.append(item)
            self._plan["items"] = kept
            if not kept:
                self._plan = None
            return HTTPStatus.OK, self._plan_snapshot()

    def reset_all(self, *, force=False, pot_slots_path=None):
        with self._lock:
            if self._busy() and not force:
                return HTTPStatus.CONFLICT, {"message": "机械臂正在执行任务，若确认需初始化请强制复位"}
            if self._plan:
                for item in self._plan["items"]:
                    tid = item["task_id"]
                    if tid in self._tasks and self._tasks[tid].get("status") not in TERMINAL_STATUSES:
                        self._tasks[tid]["status"] = "skipped"
            self._plan = None
            self._cook_deadlines.clear()
            self._retrieve_tags.clear()
            self._auto_retrieved_ids.clear()
            self._current_id = None
            self._ack_deadline = None
        _clear_all_pot_slots(pot_slots_path)
        return HTTPStatus.OK, None

    def cancel_pending(self, plan_id):
        with self._lock:
            if not self._plan or self._plan["plan_id"] != plan_id:
                return HTTPStatus.NOT_FOUND, {"message": "找不到该计时计划"}
            for item in self._plan["items"]:
                task = self._tasks[item["task_id"]]
                if task["status"] == "queued":
                    task["status"] = "skipped"
            return HTTPStatus.OK, self._plan_snapshot()

    def enqueue_dish(self, food_tag_id, cook_seconds, client):
        with self._lock:
            if not client.ready():
                return HTTPStatus.SERVICE_UNAVAILABLE, {"message": "等待 Task Manager 连接"}
            previous = self._plan_snapshot()
            active_tags = {
                row["food_tag_id"]
                for row in (previous["items"] if previous else [])
                if row["status"] in (ACTIVE_PLAN_STATUSES | {"ready"})
            }
            if food_tag_id in active_tags:
                return HTTPStatus.CONFLICT, {"message": f"Tag {food_tag_id} 已在队列或锅中，请先拿取或等待完成"}
            task_id = str(uuid.uuid4())
            entry = {"task_id": task_id, "food_tag_id": food_tag_id, "cook_seconds": cook_seconds}
            if self._plan is None:
                self._plan = {"plan_id": str(uuid.uuid4()), "items": [entry]}
            else:
                kept = [
                    item
                    for item in self._plan["items"]
                    if item["food_tag_id"] != food_tag_id
                    or self._snapshot(self._tasks[item["task_id"]])["status"] in (ACTIVE_PLAN_STATUSES | {"ready"})
                ]
                self._plan["items"] = kept + [entry]
            self._tasks[task_id] = {
                "task_id": task_id,
                "food_tag_id": food_tag_id,
                "status": "queued",
            }
            return HTTPStatus.ACCEPTED, self._plan_snapshot()

    def advance_plan(self, client):
        request = None
        with self._lock:
            if self._plan is None or self._busy() or not client.ready():
                return
            plan = self._plan_snapshot()
            if self._auto_retrieve:
                ready_item = next(
                    (
                        row
                        for row in plan["items"]
                        if row["status"] == "ready" and row["task_id"] not in self._auto_retrieved_ids
                    ),
                    None,
                )
                if ready_item is not None:
                    self._auto_retrieved_ids.add(ready_item["task_id"])
                    ret_id = str(uuid.uuid4())
                    request = {
                        "task_id": ret_id,
                        "food_tag_id": ready_item["food_tag_id"],
                        "action": "retrieve",
                    }
                    self._retrieve_tags[ret_id] = ready_item["food_tag_id"]
                    self._prepare_send(request)
            if request is None:
                # A failed placement holds the rest of the queue for the operator.
                if plan["paused"]:
                    return
                item = next((row for row in plan["items"] if row["status"] == "queued"), None)
                if item is None:
                    return
                request = {"task_id": item["task_id"], "food_tag_id": item["food_tag_id"]}
                self._prepare_send(request)
        self._send(request, client)

    def start(self, request, client):
        task_id = request["task_id"]
        with self._lock:
            previous = self._tasks.get(task_id)
            if previous is not None:
                if previous["food_tag_id"] != request["food_tag_id"]:
                    return HTTPStatus.CONFLICT, {"message": "此任务 ID 已关联其他食材"}
                if previous["status"] in {"queued", "skipped"}:
                    return HTTPStatus.CONFLICT, {"message": "此任务由计时计划管理"}
                snapshot = self._snapshot(previous)
                if snapshot["status"] != "unconfirmed":
                    return HTTPStatus.OK, snapshot
            else:
                plan = self._plan_snapshot()
                if self._arm_busy_locked(plan):
                    return HTTPStatus.CONFLICT, {"message": "请等待当前机械臂动作完成后再操作"}
            if not client.ready():
                return HTTPStatus.SERVICE_UNAVAILABLE, {"message": "等待 Task Manager 连接"}
            if request.get("action") == "retrieve":
                self._retrieve_tags[task_id] = request["food_tag_id"]
            self._prepare_send(request)
        self._send(request, client)
        with self._lock:
            return HTTPStatus.ACCEPTED, self._snapshot(self._tasks[task_id])

    def _prepare_send(self, request):
        self._current_id = request["task_id"]
        self._tasks[self._current_id] = {**request, "status": "submitted"}
        self._ack_deadline = self._clock() + ACK_TIMEOUT_SECONDS

    def _send(self, request, client):
        # The local mock can deliver a receipt during submit(), so release the lock first.
        try:
            client.submit(request)
        except Exception:
            logging.exception("Unable to confirm task publication")
            with self._lock:
                if self._current_id == request["task_id"] and self._tasks[self._current_id]["status"] == "submitted":
                    self._ack_deadline = 0

    def receive_feedback(self, feedback):
        if not isinstance(feedback, dict):
            return
        task_id = feedback.get("task_id")
        status = feedback.get("status")
        if not isinstance(task_id, str) or not isinstance(status, str) or status not in FEEDBACK_STATUSES:
            return
        with self._lock:
            previous = self._tasks.get(task_id)
            if previous is None or previous["status"] in TERMINAL_STATUSES | {"queued", "skipped"}:
                return
            if feedback.get("food_tag_id", previous["food_tag_id"]) != previous["food_tag_id"]:
                return
            if previous["status"] == "running" and status in {"accepted", "rejected"}:
                return
            details = {
                key: feedback[key]
                for key in ("fsm", "fsm_state", "stage", "sub_stage", "error_code", "message")
                if isinstance(feedback.get(key), str)
            }
            if status in {"failed", "succeeded"}:
                for key in ("fsm", "stage"):
                    if key in previous:
                        details.setdefault(key, previous[key])
                if details.get("stage") == previous.get("stage") and "sub_stage" in previous:
                    details.setdefault("sub_stage", previous["sub_stage"])
            self._tasks[task_id] = {
                "task_id": task_id,
                "food_tag_id": previous["food_tag_id"],
                "status": status,
                **details,
            }
            if status == "succeeded" and self._plan is not None:
                retrieved_tag = self._retrieve_tags.pop(task_id, None)
                if retrieved_tag is not None:
                    for item in self._plan["items"]:
                        if item["food_tag_id"] == retrieved_tag:
                            tid = item["task_id"]
                            cur_st = self._tasks.get(tid, {}).get("status")
                            if tid in self._cook_deadlines or cur_st not in {"retrieved", "skipped"}:
                                self._cook_deadlines.pop(tid, None)
                                self._auto_retrieved_ids.discard(tid)
                                self._tasks[tid]["status"] = "retrieved"
                else:
                    for item in self._plan["items"]:
                        if item["task_id"] == task_id:
                            self._cook_deadlines[task_id] = self._clock() + item["cook_seconds"]
                            break
            elif status in {"failed", "rejected"}:
                self._retrieve_tags.pop(task_id, None)


def _read_pot_tag_id(planner_path):
    if not planner_path or not Path(planner_path).is_file():
        return None
    try:
        import yaml
        raw = yaml.safe_load(Path(planner_path).read_text(encoding="utf-8")) or {}
        val = raw.get("pot_tag_id")
        return int(val) if val is not None else None
    except Exception:
        return None


def _sync_planner_food_tags(planner_path, food_tag_ids):
    if not planner_path or not Path(planner_path).is_file():
        return False
    import yaml
    path = Path(planner_path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw["food_tag_ids"] = [int(t) for t in food_tag_ids]
    path.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return True


def run_plan_queue(tasks, client, stop):
    while not stop.wait(0.25):
        tasks.advance_plan(client)


class ConsoleHandler(BaseHTTPRequestHandler):
    def send_content(self, status, body, content_type, *, cache_control="no-store"):
        self.send_response(status)
        if content_type.startswith(("text/", "application/")):
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        else:
            self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _telemetry(self):
        bridge = getattr(self.server, "telemetry", None)
        if bridge is None:
            bridge = TelemetryBridge(backend_url="")
            self.server.telemetry = bridge
        return bridge

    def send_json(self, status, value):
        self.send_content(status, json.dumps(value, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        path = urlparse(self.path).path
        telemetry = self._telemetry()
        if path == "/api/status":
            self.send_json(HTTPStatus.OK, {
                **self.server.tasks.dashboard(),
                "mode": self.server.mode,
                "manager_ready": self.server.task_client.ready(),
            })
        elif path == "/api/telemetry":
            planner_path = getattr(self.server, "planner_config_path", None)
            self.send_json(HTTPStatus.OK, telemetry.snapshot(
                self.server.tasks.dashboard(),
                self.server.menu,
                _read_pot_tag_id(planner_path),
                mode=getattr(self.server, "mode", "mock"),
            ))
        elif path == "/api/ingredients":
            self.send_json(HTTPStatus.OK, list(self.server.menu.values()))
        elif path == "/api/menu/config":
            planner_path = getattr(self.server, "planner_config_path", None)
            menu_path = getattr(self.server, "menu_path", None)
            self.send_json(HTTPStatus.OK, {
                "items": list(self.server.menu.values()),
                "default_items": list(DEFAULT_TWO_DISH_MENU),
                "pot_tag_id": _read_pot_tag_id(planner_path),
                "menu_path": str(menu_path) if menu_path else None,
                "planner_config_path": str(planner_path) if planner_path and Path(planner_path).is_file() else None,
            })
        elif path == "/api/chat":
            self.send_json(HTTPStatus.OK, {"mode": self.server.chat.mode})
        elif path in ASSETS:
            name, content_type = ASSETS[path]
            self.send_content(HTTPStatus.OK, (WEB / name).read_bytes(), content_type)
        elif path in telemetry.mesh_files:
            self.send_content(
                HTTPStatus.OK,
                telemetry.mesh_files[path].read_bytes(),
                "model/stl",
                cache_control="public, max-age=86400",
            )
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if self.path == "/api/chat":
            self.chat()
            return
        if self.path == "/api/chat/proactive":
            self.proactive_chat()
            return
        if self.path in {"/api/plan", "/api/plan/cancel", "/api/plan/item/delete", "/api/plan/clear_finished", "/api/plan/reset"}:
            self.handle_plan()
            return
        if self.path == "/api/ingredients":
            self.update_ingredients()
            return
        if self.path == "/api/ingredients/scan":
            self.scan_ingredients()
            return
        if self.path == "/api/retrieve":
            self.handle_retrieve()
            return
        if self.path == "/api/dish/cook":
            self.handle_cook_dish()
            return
        if self.path != "/api/start":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            request = parse_request(self.read_json(256))
            if request["food_tag_id"] not in self.server.menu:
                raise ValueError
        except (ValueError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "任务 ID 或食材标签无效"})
            return
        status, result = self.server.tasks.start(request, self.server.task_client)
        self.send_json(status, result)

    def handle_cook_dish(self):
        try:
            body = self.read_json(512)
            if not isinstance(body, dict) or "food_tag_id" not in body:
                raise ValueError
            food_tag_id = int(body["food_tag_id"])
            if isinstance(body["food_tag_id"], bool) or food_tag_id not in self.server.menu:
                raise ValueError
            default_sec = self.server.menu[food_tag_id]["cook_seconds"]
            raw_sec = body.get("cook_seconds", default_sec)
            if isinstance(raw_sec, bool):
                raise ValueError
            cook_seconds = int(raw_sec)
            if not 1 <= cook_seconds <= 3600:
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "食材标签或计时秒数（1–3600）无效"})
            return
        status, result = self.server.tasks.enqueue_dish(food_tag_id, cook_seconds, self.server.task_client)
        self.send_json(status, result)

    def update_ingredients(self):
        plan = self.server.tasks.dashboard().get("plan")
        if plan and plan.get("active"):
            self.send_json(HTTPStatus.CONFLICT, {"message": "当前计时计划执行中，请先完成或取消待下锅菜品后再改菜单"})
            return
        try:
            payload = self.read_json(16384)
            items = payload["items"] if isinstance(payload, dict) and "items" in payload else payload
            new_menu = parse_menu(items)
            planner_path = getattr(self.server, "planner_config_path", None)
            pot_tag_id = _read_pot_tag_id(planner_path)
            if pot_tag_id is not None and pot_tag_id in new_menu:
                raise ValueError(f"Tag {pot_tag_id} 已被设为锅标签 (pot_tag_id)，不能作菜品标签")
        except (ValueError, KeyError, RecursionError) as exc:
            msg = str(exc)
            if "distinct food_tag_id" in msg:
                msg = "Tag ID 不能重复且必须为非负整数"
            elif "distinct dish name" in msg:
                msg = "菜品名称不能重复"
            elif "锅标签" not in msg:
                msg = "请填写 1–12 道菜品，确保名称、Tag ID 和计时秒数（1–3600）均有效且不重复"
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": msg})
            return

        self.server.menu = new_menu
        if hasattr(self.server.task_client, "_lock") and hasattr(self.server.task_client, "_food_tag_ids"):
            with self.server.task_client._lock:
                self.server.task_client._food_tag_ids = frozenset(new_menu.keys())

        menu_path = getattr(self.server, "menu_path", None)
        if menu_path is not None:
            path = Path(menu_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(list(new_menu.values()), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        synced = False
        try:
            synced = _sync_planner_food_tags(planner_path, list(new_menu.keys()))
        except Exception as exc:
            logging.warning("Failed to sync planner_real.yaml: %s", exc)

        self.send_json(HTTPStatus.OK, {
            "items": list(new_menu.values()),
            "pot_tag_id": pot_tag_id,
            "planner_synced": synced,
            "message": f"已生效 {len(new_menu)} 道菜品配置" + ("并同步到调度器" if synced else ""),
        })

    def scan_ingredients(self):
        plan = self.server.tasks.dashboard().get("plan")
        if plan and plan.get("active"):
            self.send_json(HTTPStatus.CONFLICT, {"message": "当前计时计划执行中，请先完成或取消待下锅菜品后再 AI 识菜"})
            return

        move_to_food_view = True
        try:
            size = int(self.headers.get("Content-Length", "0") or 0)
            if size > 0:
                body = self.read_json(1024)
                if isinstance(body, dict) and "move_to_food_view" in body:
                    move_to_food_view = bool(body["move_to_food_view"])
        except (ValueError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "识菜请求参数无效"})
            return

        backend_url = (getattr(self.server, "backend_url", "") or "").rstrip("/")
        if not backend_url:
            self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"message": "当前模式未连接视觉后端（请以 --mode ros 启动或配置 --backend-url）"},
            )
            return

        snap_url = f"{backend_url}/api/vision/snapshot?move_to_food_view={'1' if move_to_food_view else '0'}"
        try:
            with urllib.request.urlopen(snap_url, timeout=25.0) as resp:
                snapshot = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            try:
                err_msg = json.loads(detail).get("error") or detail[:200]
            except Exception:
                err_msg = detail[:200] or f"HTTP {exc.code}"
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": err_msg})
            return
        except urllib.error.URLError as exc:
            self.send_json(
                HTTPStatus.BAD_GATEWAY,
                {"message": f"无法连接视觉后端 ({backend_url})：{exc.reason}"},
            )
            return
        except Exception as exc:
            self.send_json(HTTPStatus.BAD_GATEWAY, {"message": f"获取视觉快照失败：{exc}"})
            return

        if not isinstance(snapshot, dict) or not snapshot.get("ok"):
            self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"message": (snapshot.get("error") if isinstance(snapshot, dict) else None) or "抓拍失败"},
            )
            return

        try:
            result = recognize_dishes_from_snapshot(snapshot)
        except FoodVisionError as exc:
            self.send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "message": str(exc),
                    "image_b64": snapshot.get("image_b64", ""),
                    "detections": snapshot.get("detections", []),
                },
            )
            return

        self.send_json(
            HTTPStatus.OK,
            {
                "items": result["items"],
                "image_b64": snapshot.get("image_b64", ""),
                "width": snapshot.get("width", 0),
                "height": snapshot.get("height", 0),
                "pot_tag_id": snapshot.get("pot_tag_id"),
                "detections": snapshot.get("detections", []),
                "model": result["model"],
                "moved_to_food_view": bool(snapshot.get("moved_to_food_view")),
                "message": f"识别到 {len(result['items'])} 道食材（{result['model']}），请确认后更新菜单",
            },
        )

    def handle_retrieve(self):
        try:
            body = self.read_json(256)
            if not isinstance(body, dict) or "food_tag_id" not in body:
                raise ValueError
            req = {
                "task_id": body.get("task_id") or str(uuid.uuid4()),
                "food_tag_id": body["food_tag_id"],
                "action": "retrieve",
            }
            request = parse_request(req)
            if request["food_tag_id"] not in self.server.menu:
                raise ValueError
        except (ValueError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "取出任务 ID 或食材标签无效"})
            return
        status, result = self.server.tasks.start(request, self.server.task_client)
        self.send_json(status, result)

    def handle_cook_dish(self):
        try:
            body = self.read_json(512)
            if not isinstance(body, dict) or "food_tag_id" not in body:
                raise ValueError
            food_tag_id = int(body["food_tag_id"])
            if isinstance(body["food_tag_id"], bool) or food_tag_id not in self.server.menu:
                raise ValueError
            default_sec = self.server.menu[food_tag_id]["cook_seconds"]
            raw_sec = body.get("cook_seconds", default_sec)
            if isinstance(raw_sec, bool):
                raise ValueError
            cook_seconds = int(raw_sec)
            if not 1 <= cook_seconds <= 3600:
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "食材标签或计时秒数（1–3600）无效"})
            return
        status, result = self.server.tasks.enqueue_dish(food_tag_id, cook_seconds, self.server.task_client)
        self.send_json(status, result)

    def handle_plan(self):
        try:
            payload = self.read_json(4096)
            if self.path == "/api/plan":
                plan = parse_plan(payload, self.server.menu)
                status, result = self.server.tasks.create_plan(plan, self.server.task_client)
            elif self.path == "/api/plan/item/delete":
                if not isinstance(payload, dict) or not {"task_id"}.issubset(payload.keys()) or (payload.keys() - {"task_id", "force"}):
                    raise ValueError
                force = bool(payload.get("force", False))
                pot_slots_path = getattr(self.server, "pot_slots_path", None)
                status, result = self.server.tasks.delete_plan_item(
                    parse_task_id(payload["task_id"]),
                    force=force,
                    pot_slots_path=pot_slots_path,
                )
            elif self.path == "/api/plan/clear_finished":
                status, result = self.server.tasks.clear_finished()
            elif self.path == "/api/plan/reset":
                if not isinstance(payload, dict) or (payload.keys() - {"force"}):
                    raise ValueError
                status, result = self.server.tasks.reset_all(
                    force=bool(payload.get("force", False)),
                    pot_slots_path=getattr(self.server, "pot_slots_path", None),
                )
            else:
                if not isinstance(payload, dict) or payload.keys() != {"plan_id"}:
                    raise ValueError
                status, result = self.server.tasks.cancel_pending(parse_task_id(payload["plan_id"]))
        except (ValueError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "食材、任务 ID 或计时时长无效"})
            return
        self.send_json(status, result)

    def read_json(self, limit):
        size = int(self.headers.get("Content-Length", "0"))
        if self.headers.get_content_type() != "application/json" or not 0 < size <= limit:
            raise ValueError("invalid JSON request size or content type")
        return json.loads(self.rfile.read(size))

    def _task_summary(self):
        task = self.server.tasks.status()
        return describe_task(
            task, self.server.menu.get(task.get("food_tag_id")),
            self.server.task_client.ready(), self.server.mode,
        )

    def _menu_names(self):
        return tuple(item["name"] for item in self.server.menu.values())

    def chat(self):
        try:
            payload = self.read_json(65536)
            messages = parse_chat(payload)
            persona = parse_persona(payload)
        except (ValueError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "请输入 1–300 个字符"})
            return
        self.send_json(
            HTTPStatus.OK,
            self.server.chat.reply(messages, self._task_summary(), persona=persona, menu_names=self._menu_names()),
        )

    def proactive_chat(self):
        try:
            event = parse_proactive(self.read_json(8192))
        except (ValueError, RecursionError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "主动陪聊参数无效"})
            return
        self.send_json(
            HTTPStatus.OK,
            self.server.chat.proactive_reply(event, self._task_summary(), menu_names=self._menu_names()),
        )


def main():
    default_planner_cfg = Path(__file__).resolve().parent.parent / "config" / "planner_real.yaml"
    default_menu_json = Path(__file__).resolve().parent.parent / "config" / "menu_real.json"

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--mode", choices=("mock", "ros-mock", "ros"), default="mock")
    parser.add_argument("--food-tag-id", type=int)
    parser.add_argument("--food-name")
    parser.add_argument("--cook-seconds", type=int, help="default countdown for a single food entry")
    parser.add_argument("--menu", type=Path, help="JSON menu with tag IDs, names and cook seconds")
    parser.add_argument("--planner-config", type=Path, default=None, help="planner_real.yaml path to sync food_tag_ids")
    parser.add_argument("--backend-url", default=None, help="hotpotos_backend telemetry URL (empty string disables)")
    parser.add_argument("--mock-fail", choices=("detect",))
    args = parser.parse_args()
    if args.mode == "ros" and args.food_tag_id is None and args.menu is None and not default_menu_json.is_file():
        parser.error("--mode ros requires an actual --food-tag-id, --menu, or config/menu_real.json")
    if args.menu and any(value is not None for value in (args.food_tag_id, args.food_name, args.cook_seconds)):
        parser.error("choose either --menu or the single food flags")
    if args.mock_fail and args.mode != "mock":
        parser.error("--mock-fail is for local mock mode")
    use_demo_menu = args.mode == "mock" and all(
        value is None for value in (args.food_tag_id, args.food_name, args.cook_seconds)
    )
    try:
        if args.menu:
            menu = parse_menu(json.loads(args.menu.read_text(encoding="utf-8")))
        elif args.mode != "mock" and args.food_tag_id is None and default_menu_json.is_file():
            menu = parse_menu(json.loads(default_menu_json.read_text(encoding="utf-8")))
        elif use_demo_menu:
            menu = parse_menu(DEMO_MENU)
        else:
            overrides = {"food_tag_id": args.food_tag_id, "name": args.food_name, "cook_seconds": args.cook_seconds}
            selected = {key: value for key, value in overrides.items() if value is not None}
            menu = parse_menu([{**SINGLE_FOOD_DEMO, **selected}])
    except (OSError, ValueError, RecursionError) as error:
        parser.error(f"invalid menu: {error}")
    tasks = ConsoleTasks(auto_retrieve=True)

    with ExitStack() as stack:
        if args.mode == "mock":
            client = MockTaskManager(menu, tasks.receive_feedback, fail_detect=bool(args.mock_fail))
            stack.callback(client.close)
        else:
            try:
                from hotpotos.ros_tasks import open_task_client
            except ImportError as error:
                parser.exit(1, f"ROS 2 unavailable; source the Humble environment first: {error}\n")
            client = stack.enter_context(open_task_client(tasks.receive_feedback))

        server = stack.enter_context(ThreadingHTTPServer((args.host, args.port), ConsoleHandler))
        server.tasks = tasks
        server.task_client = client
        server.mode = args.mode
        server.menu = menu
        server.menu_path = args.menu or (default_menu_json if args.mode != "mock" else None)
        server.planner_config_path = args.planner_config or (default_planner_cfg if args.mode != "mock" else None)
        if args.mode != "mock":
            cfg_dir = server.planner_config_path.parent if server.planner_config_path else (Path(__file__).resolve().parent.parent / "config")
            server.pot_slots_path = cfg_dir / "pot_slots_state.json"
        else:
            server.pot_slots_path = None
        backend_url = DEFAULT_BACKEND_URL if (args.backend_url is None and args.mode == "ros") else (args.backend_url or "")
        server.backend_url = backend_url.rstrip("/")
        server.telemetry = TelemetryBridge(backend_url=backend_url)
        server.chat = ChatAssistant()
        stop_queue = Event()
        queue_worker = Thread(target=run_plan_queue, args=(tasks, client, stop_queue), daemon=True)
        queue_worker.start()
        stack.callback(queue_worker.join)
        stack.callback(stop_queue.set)
        print(f"HotpotOS ({args.mode}) http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
