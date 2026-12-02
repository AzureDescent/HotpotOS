"""Serve the localhost-only HotpotOS simulation console."""

import argparse
import json
import math
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread

from hotpotos.scheduler import DEMO_INGREDIENTS, SimulatedExecutor, run_cycle

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/console.js": ("console.js", "text/javascript"),
}
ACTIVE_STAGES = {"placing", "cooking", "retrieving"}


class Simulation:
    def __init__(self):
        self.lock = Lock()
        self.stage = "idle"
        self.ingredient_id = None
        self.message = "等待开始"
        self.deadline = None

    def status(self):
        with self.lock:
            remaining = None
            if self.deadline is not None:
                remaining = max(0, math.ceil(self.deadline - time.monotonic()))
            return {
                "stage": self.stage,
                "ingredient_id": self.ingredient_id,
                "message": self.message,
                "remaining_seconds": remaining,
            }

    def start(self, ingredient_id):
        with self.lock:
            if self.stage in ACTIVE_STAGES:
                return False
            self.stage = "placing"
            self.ingredient_id = ingredient_id
            self.message = "放篮中"
            self.deadline = None
            Thread(target=self._run, args=(ingredient_id,), daemon=True).start()
        return True

    def _run(self, ingredient_id):
        _, seconds = DEMO_INGREDIENTS[ingredient_id]

        def update(stage, message):
            with self.lock:
                self.stage = stage
                self.message = message
                self.deadline = time.monotonic() + seconds if stage == "cooking" else None

        try:
            run_cycle(SimulatedExecutor(action_seconds=1), seconds, on_stage=update)
        except Exception:
            update("failed", "模拟任务异常，请重新开始")
            raise


class ConsoleHandler(BaseHTTPRequestHandler):
    def send_content(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, value):
        self.send_content(status, json.dumps(value, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        if self.path == "/api/status":
            self.send_json(HTTPStatus.OK, self.server.simulation.status())
        elif self.path == "/api/ingredients":
            self.send_json(HTTPStatus.OK, [
                {"id": key, "name": name, "seconds": seconds}
                for key, (name, seconds) in DEMO_INGREDIENTS.items()
            ])
        elif self.path in ASSETS:
            name, content_type = ASSETS[self.path]
            self.send_content(HTTPStatus.OK, (WEB / name).read_bytes(), content_type)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if self.path != "/api/start":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < size <= 256:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict) or payload.keys() != {"ingredient_id"}:
                raise ValueError
            ingredient_id = payload["ingredient_id"]
            if not isinstance(ingredient_id, str) or ingredient_id not in DEMO_INGREDIENTS:
                raise ValueError
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"message": "请选择有效的食材"})
            return
        if not self.server.simulation.start(ingredient_id):
            self.send_json(HTTPStatus.CONFLICT, {"message": "已有模拟任务运行中"})
            return
        self.send_json(HTTPStatus.ACCEPTED, self.server.simulation.status())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), ConsoleHandler) as server:
        server.simulation = Simulation()
        print(f"模拟控制台 http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
