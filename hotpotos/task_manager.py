"""Admit one task at a time, run its planner, and publish task feedback."""

import argparse
import json
import logging
import os
import sqlite3
from contextlib import ExitStack, closing
from importlib import import_module
from pathlib import Path
from threading import Event, Lock, Thread

from hotpotos.task_protocol import DEMO_FOOD_TAG_ID, TERMINAL_STATUSES, parse_request

INTERRUPTED = {
    "status": "failed",
    "fsm": "global_planner",
    "fsm_state": "ERROR",
    "error_code": "TASK_INTERRUPTED",
    "message": "任务中断，请现场确认设备和工位状态",
}


class _TaskJournal:
    def __init__(self, path):
        with ExitStack() as setup:
            if path is not None:
                import fcntl

                path = Path(path).expanduser().resolve()
                path.parent.mkdir(parents=True, exist_ok=True)
                lock_file = setup.enter_context(path.with_suffix(path.suffix + ".lock").open("a"))
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as error:
                    raise RuntimeError(f"Task Manager already owns {path}") from error
            self._db = setup.enter_context(closing(sqlite3.connect(
                path if path is not None else ":memory:", check_same_thread=False
            )))
            with self._db:
                self._db.execute("""
                    CREATE TABLE IF NOT EXISTS task_feedback (
                        task_id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        feedback TEXT NOT NULL,
                        recovery_required INTEGER NOT NULL DEFAULT 0
                    )
                """)
            self._resources = setup.pop_all()

    def close(self):
        self._resources.close()

    def latest(self, task_id):
        row = self._db.execute(
            "SELECT feedback FROM task_feedback WHERE task_id = ?", (task_id,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def latest_admitted(self):
        row = self._db.execute("""
            SELECT feedback FROM task_feedback
            WHERE status IN ('accepted', 'running', 'succeeded', 'failed')
            ORDER BY rowid DESC LIMIT 1
        """).fetchone()
        return json.loads(row[0]) if row else None

    def _write(self, feedback, recovery_required):
        self._db.execute("""
            INSERT INTO task_feedback (task_id, status, feedback, recovery_required)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                status = excluded.status,
                feedback = excluded.feedback,
                recovery_required = excluded.recovery_required
        """, (feedback["task_id"], feedback["status"],
              json.dumps(feedback, ensure_ascii=False), recovery_required))

    def save(self, feedback, *, recovery_required=False):
        with self._db:
            self._write(feedback, recovery_required)

    def recover(self, confirmed):
        with self._db:
            unfinished = self._db.execute(
                "SELECT feedback FROM task_feedback WHERE status IN ('accepted', 'running')"
            ).fetchall()
            for (payload,) in unfinished:
                self._write({**json.loads(payload), **INTERRUPTED}, recovery_required=True)
            if confirmed:
                self._db.execute("UPDATE task_feedback SET recovery_required = 0 WHERE recovery_required = 1")
            return self._db.execute(
                "SELECT 1 FROM task_feedback WHERE recovery_required = 1 LIMIT 1"
            ).fetchone() is not None


class TaskManager:
    def __init__(
        self, food_tag_ids, run_planner, emit, *, state_db=None, ack_recovery=False, stop=None
    ):
        self._food_tag_ids = frozenset(food_tag_ids)
        if not self._food_tag_ids or any(type(tag) is not int or tag < 0 for tag in self._food_tag_ids):
            raise ValueError("configure at least one nonnegative food tag ID")
        self._run_planner = run_planner
        self._emit = emit
        self._lock = Lock()
        self._stop = stop if stop is not None else Event()
        self._active_id = None
        self._worker = None
        self._journal = _TaskJournal(state_db)
        try:
            self.recovery_required = self._journal.recover(ack_recovery)
        except Exception:
            self._journal.close()
            raise

    def ready(self):
        return not self._stop.is_set()

    def replay_latest(self):
        with self._lock:
            if not self._stop.is_set():
                feedback = self._journal.latest_admitted()
                if feedback is not None:
                    self._publish(feedback)

    def close(self):
        with self._lock:
            if self._stop.is_set():
                return
            self._stop.set()
            worker = self._worker
        if worker is not None:
            worker.join()
        self._journal.close()

    def submit(self, payload):
        request = parse_request(payload).copy()
        task_id = request["task_id"]
        with self._lock:
            if self._stop.is_set():
                raise RuntimeError("Task Manager is closed")
            previous = self._journal.latest(task_id)
            if previous is not None:
                if previous["food_tag_id"] == request["food_tag_id"]:
                    self._publish(previous)
                else:
                    self._publish({
                        **request, "status": "rejected", "error_code": "TASK_ID_CONFLICT",
                        "message": "此任务 ID 已关联其他食材",
                    })
                return
            if request["food_tag_id"] not in self._food_tag_ids:
                self._reject(request, "INVALID_TAG", "未配置该食材标签")
                return
            if self.recovery_required:
                self._reject(request, "RECOVERY_REQUIRED", "请现场确认设备和工位状态后再接单")
                return
            if self._active_id is not None:
                self._reject(request, "BUSY", "已有任务正在执行")
                return
            self._record({**request, "status": "accepted"})
            self._active_id = task_id
            self._worker = Thread(target=self._run, args=(request,), daemon=True)
            try:
                self._worker.start()
            except RuntimeError:
                self._worker = None
                self._record({
                    **request, "status": "failed", "error_code": "PLANNER_START_FAILED",
                    "message": "无法启动任务执行",
                })

    def _reject(self, request, code, message):
        self._record({**request, "status": "rejected", "error_code": code, "message": message})

    def _publish(self, feedback):
        try:
            self._emit(feedback.copy())
        except Exception:
            logging.exception("Unable to publish task feedback for %s", feedback["task_id"])

    def _record(self, feedback, *, recovery_required=False):
        self._journal.save(feedback, recovery_required=recovery_required)
        if feedback["task_id"] == self._active_id and feedback["status"] in TERMINAL_STATUSES:
            self._active_id = None
        self.recovery_required |= recovery_required
        self._publish(feedback)

    def _run(self, request):
        def report(feedback):
            with self._lock:
                if self._stop.is_set():
                    raise InterruptedError("Task Manager is stopping")
                if feedback.get("status") != "running":
                    raise ValueError("expected running planner progress")
                self._record({**feedback, **request})

        needs_recovery = False
        try:
            action = request.get("action", "place")
            if action == "retrieve":
                result = self._run_planner(request["food_tag_id"], report, action="retrieve")
            else:
                result = self._run_planner(request["food_tag_id"], report)
            if result.get("status") not in {"succeeded", "failed"}:
                raise ValueError("expected a terminal planner result")
        except InterruptedError:
            result = INTERRUPTED
            needs_recovery = True
        except Exception:
            logging.exception("Unexpected planner failure for %s", request["task_id"])
            result = {**INTERRUPTED, "error_code": "PLANNER_ERROR", "message": "任务规划异常，请现场确认设备状态"}
            needs_recovery = True
        with self._lock:
            if needs_recovery:
                result = {**self._journal.latest(request["task_id"]), **result}
            self._record({**result, **request}, recovery_required=needs_recovery)


def default_state_db(*, simulate=False):
    state_dir = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    filename = "simulated-tasks.sqlite3" if simulate else "tasks.sqlite3"
    return state_dir / "hotpotos" / filename


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--simulate", action="store_true", help="use simulated Detector and Control")
    mode.add_argument("--adapter", metavar="MODULE:FACTORY", help="build a GlobalPlanner from the ROS node")
    parser.add_argument("--food-tag-id", type=int, action="append", help="repeat for each allowed food tag")
    parser.add_argument("--state-db", type=Path, help="SQLite task history outside the repository")
    parser.add_argument("--ack-recovery", action="store_true", help="confirm the station after an interruption")
    args = parser.parse_args()
    tags = args.food_tag_id or ([DEMO_FOOD_TAG_ID] if args.simulate else [])
    if not tags or any(tag < 0 for tag in tags):
        parser.error("provide one or more nonnegative --food-tag-id values")
    state_db = args.state_db or default_state_db(simulate=args.simulate)

    if args.adapter:
        module, separator, name = args.adapter.partition(":")
        if not separator or not module or not name:
            parser.error("--adapter must use MODULE:FACTORY")
        try:
            build_planner = getattr(import_module(module), name)
        except (ImportError, AttributeError) as error:
            parser.error(f"could not load planner adapter: {error}")
    try:
        from hotpotos.ros_tasks import serve_task_manager
    except ImportError as error:
        parser.exit(1, f"ROS 2 unavailable; source the Humble environment first: {error}\n")

    def create_manager(node, emit):
        stop = Event()
        if args.simulate:
            from hotpotos.mock_task_manager import make_simulated_runner

            run = make_simulated_runner(tags, stop)
        else:
            from hotpotos.global_planner import GlobalPlanner

            planner = build_planner(node)
            if not isinstance(planner, GlobalPlanner):
                raise RuntimeError("the adapter factory must return a GlobalPlanner")
            if planner.config.pot_tag_id in tags:
                raise RuntimeError("the pot tag cannot be configured as a food tag")
            run = planner.run
        return TaskManager(
            tags, run, emit, state_db=state_db, ack_recovery=args.ack_recovery, stop=stop
        )

    try:
        serve_task_manager(create_manager, node_name="hotpotos_task_manager")
    except (OSError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Task Manager could not start: {error}\n")


if __name__ == "__main__":
    main()
