"""Unit tests for hotpotos.food_vision."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hotpotos.food_vision import (
    FoodVisionError,
    extract_json_payload,
    load_env_value,
    recognize_dishes_from_snapshot,
    sanitize_recognized_items,
)


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args) -> None:
        return None


class FoodVisionTest(unittest.TestCase):
    def test_extract_json_payload_handles_markdown_fences(self) -> None:
        raw = '```json\n{"items":[{"food_tag_id":0,"name":"肥牛卷","cook_seconds":15}]}\n```'
        parsed = extract_json_payload(raw)
        self.assertEqual(parsed["items"][0]["name"], "肥牛卷")

    def test_nested_list_wrapped_items_and_string_tag_ids(self) -> None:
        raw = '```json\n[{"items":[{"food_tag_id":"TAG #1","name":"肥牛卷","cook_seconds":15},{"food_tag_id":3,"name":"生菜","cook_seconds":0}]}]\n```'
        parsed = extract_json_payload(raw)
        items = sanitize_recognized_items(
            parsed,
            [{"id": 1, "center_px": [60, 380]}, {"id": 3, "center_px": [240, 340]}],
            pot_tag_id=2,
        )
        self.assertEqual([(i["food_tag_id"], i["name"], i["cook_seconds"]) for i in items], [
            (1, "肥牛卷", 15),
            (3, "生菜", 15),
        ])

    def test_sanitize_filters_pot_and_hallucinated_and_deduplicates_names(self) -> None:
        detections = [
            {"id": 0, "center_px": [100, 100]},
            {"id": 1, "center_px": [300, 100]},
            {"id": 2, "center_px": [500, 100]},  # pot_tag_id
            {"id": 3, "center_px": [200, 300]},  # missing from model output -> fallback
        ]
        raw_payload = {
            "items": [
                {"food_tag_id": 0, "name": "肥牛卷", "cook_seconds": 15, "reason": "薄切易熟"},
                {"food_tag_id": 1, "name": "肥牛卷", "cook_seconds": 99999, "reason": "重复菜名测试"},
                {"food_tag_id": 2, "name": "火锅", "cook_seconds": 10},
                {"food_tag_id": 99, "name": "幻觉菜品", "cook_seconds": 30},
            ]
        }
        items = sanitize_recognized_items(raw_payload, detections, pot_tag_id=2)
        self.assertEqual([i["food_tag_id"] for i in items], [0, 1, 3])
        self.assertEqual(items[0]["name"], "肥牛卷")
        self.assertEqual(items[1]["name"], "肥牛卷#1")
        self.assertEqual(items[1]["cook_seconds"], 3600)
        self.assertEqual(items[2]["name"], "未知食材#3")
        self.assertEqual(items[2]["cook_seconds"], 20)

    def test_load_env_value_reads_dotenv_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text('# comment\nGLM_API_KEY="test-key-123"\n', encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True):
                self.assertEqual(load_env_value("GLM_API_KEY", env_file=env_path), "test-key-123")

    def test_recognize_dishes_from_snapshot_mocked_http(self) -> None:
        snapshot = {
            "ok": True,
            "image_b64": "aGVsbG8=",
            "width": 640,
            "height": 480,
            "pot_tag_id": 2,
            "detections": [
                {"id": 0, "center_px": [120, 200], "bbox_px": [80, 160, 160, 240]},
                {"id": 1, "center_px": [420, 220], "bbox_px": [380, 180, 460, 260]},
            ],
        }
        fake_glm = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "items": [
                                    {"food_tag_id": 0, "name": "毛肚", "cook_seconds": 12, "reason": "七上八下"},
                                    {"food_tag_id": 1, "name": "土豆片", "cook_seconds": 90, "reason": "根茎类需煮透"},
                                ]
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }
        with patch("urllib.request.urlopen", return_value=_FakeResponse(fake_glm)) as mock_open:
            res = recognize_dishes_from_snapshot(snapshot, api_key="dummy-key")
        self.assertEqual(mock_open.call_count, 1)
        self.assertEqual(res["model"], "glm-4v-flash")
        self.assertEqual(len(res["items"]), 2)
        self.assertEqual(res["items"][0]["name"], "毛肚")
        self.assertEqual(res["items"][0]["cook_seconds"], 12)
        self.assertEqual(res["items"][1]["name"], "土豆片")
        self.assertEqual(res["items"][1]["cook_seconds"], 90)

    def test_recognize_raises_when_no_food_tags(self) -> None:
        snapshot = {
            "ok": True,
            "image_b64": "aGVsbG8=",
            "width": 640,
            "height": 480,
            "pot_tag_id": 2,
            "detections": [{"id": 2, "center_px": [300, 240]}],
        }
        with self.assertRaises(FoodVisionError):
            recognize_dishes_from_snapshot(snapshot, api_key="dummy-key")

    def test_prefers_deepseek_flash_when_deepseek_api_key_present(self) -> None:
        snapshot = {
            "ok": True,
            "image_b64": "aGVsbG8=",
            "width": 640,
            "height": 480,
            "pot_tag_id": 2,
            "detections": [{"id": 3, "center_px": [200, 200], "bbox_px": [160, 160, 240, 240]}],
        }
        fake_ds = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"items": [{"food_tag_id": 3, "name": "橙子", "cook_seconds": 15, "reason": "水果演示"}]}
                        )
                    }
                }
            ]
        }
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "sk-ds-test"}, clear=False):
            with patch("urllib.request.urlopen", return_value=_FakeResponse(fake_ds)) as mock_open:
                res = recognize_dishes_from_snapshot(snapshot)
        req = mock_open.call_args[0][0]
        self.assertEqual(req.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(res["model"], "deepseek-flash")
        self.assertEqual(res["items"][0]["name"], "橙子")


if __name__ == "__main__":
    unittest.main()
