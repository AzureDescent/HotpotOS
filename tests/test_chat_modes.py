import json
import os
import threading
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from hotpotos.chat import ChatAssistant, parse_chat, parse_persona, parse_proactive
from hotpotos.console import ConsoleHandler, ConsoleTasks
from hotpotos.menu import DEMO_MENU, parse_menu


class DummyClient:
    def ready(self):
        return True

    def submit(self, _request):
        return None


class ChatModesTest(unittest.TestCase):
    def setUp(self):
        self._no_dotenv = patch("hotpotos.chat._load_dotenv", return_value=None)
        self._no_dotenv.start()
        self.addCleanup(self._no_dotenv.stop)

    def test_parse_chat_backward_compatible_and_persona(self):
        msgs = parse_chat({"message": "肥牛卷怎么吃？", "history": []})
        self.assertEqual(msgs, [{"role": "user", "content": "肥牛卷怎么吃？"}])
        self.assertEqual(parse_persona({"message": "hi", "history": []}), "quiet")

        msgs2 = parse_chat({"message": "聊聊", "history": [], "persona": "talkative"})
        self.assertEqual(len(msgs2), 1)
        self.assertEqual(parse_persona({"persona": "talkative"}), "talkative")

        with self.assertRaises(ValueError):
            parse_chat({"message": "hi", "history": [], "persona": "invalid"})

    def test_parse_proactive_validation(self):
        ev = parse_proactive({"trigger": "draft", "food_name": "肥牛卷", "recent_replies": []})
        self.assertEqual(ev["trigger"], "draft")
        self.assertEqual(ev["food_name"], "肥牛卷")
        with self.assertRaises(ValueError):
            parse_proactive({"trigger": "unknown"})

    def test_talkative_proactive_replies_cover_dishes_and_rotate(self):
        with patch.dict(os.environ, {}, clear=True):
            assistant = ChatAssistant()
            menu_names = ("肥牛卷", "鱼丸", "土豆块")
            r1 = assistant.proactive_reply(
                parse_proactive({"trigger": "draft", "food_name": "肥牛卷"}),
                "还没有提交食材。",
                menu_names=menu_names,
            )
            self.assertEqual(r1["source"], "proactive")
            self.assertIn("肥牛卷可以这样吃", r1["reply"])

            r2 = assistant.proactive_reply(
                parse_proactive({
                    "trigger": "idle",
                    "food_name": "肥牛卷",
                    "recent_replies": [r1["reply"]],
                }),
                "还没有提交食材。",
                menu_names=menu_names,
            )
            self.assertNotEqual(r2["reply"], r1["reply"])

            ready_res = assistant.proactive_reply(
                parse_proactive({"trigger": "ready", "food_name": "鱼丸"}),
                "「鱼丸」的任务已完成。",
                menu_names=menu_names,
            )
            self.assertIn("鱼丸", ready_res["reply"])
            self.assertIn("到点", ready_res["reply"])

            # Custom dish outside hardcoded list still gets personalized eating advice.
            custom = assistant.proactive_reply(
                parse_proactive({"trigger": "draft", "food_name": "手工鲜虾丸"}),
                "还没有提交食材。",
                menu_names=("手工鲜虾丸",),
            )
            self.assertIn("手工鲜虾丸", custom["reply"])

    def test_http_chat_and_proactive_endpoints(self):
        with patch.dict(os.environ, {}, clear=True):
            server = ThreadingHTTPServer(("127.0.0.1", 0), ConsoleHandler)
            server.tasks = ConsoleTasks()
            server.task_client = DummyClient()
            server.mode = "mock"
            server.menu = parse_menu(DEMO_MENU)
            server.chat = ChatAssistant()
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(f"{base}/") as resp:
                html = resp.read().decode("utf-8")
                self.assertIn('data-persona="quiet"', html)
                self.assertIn('data-persona="talkative"', html)
                self.assertIn("普通模式", html)
                self.assertIn("话痨模式", html)

            req1 = Request(
                f"{base}/api/chat",
                data=json.dumps({"message": "你好", "history": [], "persona": "talkative"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(req1) as resp:
                body1 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, HTTPStatus.OK)
                self.assertEqual(body1["source"], "demo")
                self.assertIn("肥牛卷", body1["reply"])

            req2 = Request(
                f"{base}/api/chat/proactive",
                data=json.dumps({"trigger": "enter", "food_name": "肥牛卷"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(req2) as resp:
                body2 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, HTTPStatus.OK)
                self.assertEqual(body2["source"], "proactive")
                self.assertIn("肥牛卷可以这样吃", body2["reply"])

            bad_req = Request(
                f"{base}/api/chat/proactive",
                data=json.dumps({"trigger": "bogus"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(HTTPError) as ctx:
                urlopen(bad_req)
            self.assertEqual(ctx.exception.code, HTTPStatus.BAD_REQUEST)
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)

    def test_deepseek_env_defaults_and_model_proactive_request(self):
        captured = []

        class FakeOpenAI(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                captured.append({
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "body": json.loads(self.rfile.read(length).decode("utf-8")),
                })
                payload = {"choices": [{"message": {"content": "肥牛卷涮 15 秒蘸干碟最绝！"}}]}
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAI)
        ft = threading.Thread(target=fake.serve_forever, daemon=True)
        ft.start()
        try:
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test-ds"}, clear=True):
                ds = ChatAssistant()
                self.assertEqual(ds.mode, "model")
                self.assertEqual(ds.model, "deepseek-chat")
                self.assertEqual(ds.endpoint, "https://api.deepseek.com/v1/chat/completions")
                self.assertEqual(ds.api_key, "sk-test-ds")

            with patch.dict(os.environ, {
                "DEEPSEEK_API_KEY": "sk-test-ds",
                "HOTPOTOS_CHAT_BASE_URL": f"http://127.0.0.1:{fake.server_port}/v1",
            }, clear=True):
                ds = ChatAssistant()
                res = ds.proactive_reply(
                    parse_proactive({"trigger": "draft", "food_name": "肥牛卷"}),
                    "还没有提交食材。",
                    menu_names=("肥牛卷",),
                )
                self.assertEqual(res["source"], "proactive-model")
                self.assertIn("肥牛卷", res["reply"])
                self.assertEqual(captured[0]["auth"], "Bearer sk-test-ds")
                self.assertEqual(captured[0]["body"]["model"], "deepseek-chat")
                self.assertEqual(captured[0]["path"], "/v1/chat/completions")

            for env_vars, expected_key, expected_val in (
                (
                    {
                        "HOTPOTOS_CHAT_BASE_URL": f"http://127.0.0.1:{fake.server_port}/v1",
                        "HOTPOTOS_CHAT_MODEL": "gemini-2.5-flash",
                        "HOTPOTOS_CHAT_API_KEY": "gk-test",
                        "HOTPOTOS_CHAT_DISABLE_THINKING": "1",
                    },
                    "reasoning_effort",
                    "none",
                ),
                (
                    {
                        "HOTPOTOS_CHAT_BASE_URL": f"http://127.0.0.1:{fake.server_port}/v1",
                        "HOTPOTOS_CHAT_MODEL": "qwen-flash",
                        "HOTPOTOS_CHAT_API_KEY": "qk-test",
                        "HOTPOTOS_CHAT_DISABLE_THINKING": "1",
                    },
                    "enable_thinking",
                    False,
                ),
                (
                    {
                        "HOTPOTOS_CHAT_BASE_URL": f"http://127.0.0.1:{fake.server_port}/v1",
                        "HOTPOTOS_CHAT_MODEL": "glm-4.5-flash",
                        "HOTPOTOS_CHAT_API_KEY": "zk-test",
                        "HOTPOTOS_CHAT_DISABLE_THINKING": "1",
                    },
                    "thinking",
                    {"type": "disabled"},
                ),
            ):
                captured.clear()
                with patch.dict(os.environ, env_vars, clear=True):
                    assistant = ChatAssistant()
                    assistant.reply([{"role": "user", "content": "肥牛怎么吃"}], "空闲", persona="talkative")
                    self.assertEqual(captured[0]["body"][expected_key], expected_val)
        finally:
            fake.shutdown()
            fake.server_close()
            ft.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
