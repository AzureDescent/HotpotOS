"""GLM Vision integration for automatic hotpot dish & cook-time recognition."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

GLM_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
DEFAULT_GLM_MODEL = "glm-4v-flash"
REPO_ROOT = Path(__file__).resolve().parent.parent


class FoodVisionError(RuntimeError):
    """Raised when vision snapshot recognition fails."""


def load_env_value(key: str, *, env_file: Path | None = None) -> str:
    """Read a config value from os.environ first, then fallback to repo .env."""
    val = os.environ.get(key, "").strip()
    if val:
        return val
    path = env_file or (REPO_ROOT / ".env")
    if not path.is_file():
        return ""
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() != key:
                continue
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            return v.strip()
    except OSError:
        return ""
    return ""


def extract_json_payload(text: str) -> dict[str, Any]:
    """Extract a JSON object from raw model output (tolerating markdown fences)."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("模型返回为空")

    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, flags=re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"items": parsed}
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"无法解析模型返回的 JSON：{cleaned[:200]}")


def _coerce_cook_seconds(value: Any, default: int = 15) -> int:
    try:
        if isinstance(value, bool):
            return default
        sec = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    if sec <= 0:
        return default
    return max(1, min(3600, sec))


def _parse_tag_id(raw_tid: Any) -> int | None:
    if isinstance(raw_tid, bool) or raw_tid is None:
        return None
    if isinstance(raw_tid, int):
        return raw_tid
    try:
        return int(str(raw_tid).strip())
    except ValueError:
        m = re.search(r"\d+", str(raw_tid))
        return int(m.group(0)) if m else None


def _collect_dish_entries(node: Any) -> list[dict[str, Any]]:
    """Recursively collect dish prediction dicts from any nested list/dict structure."""
    found: list[dict[str, Any]] = []
    if isinstance(node, list):
        for elem in node:
            found.extend(_collect_dish_entries(elem))
    elif isinstance(node, dict):
        has_id = any(k in node for k in ("food_tag_id", "tag_id", "id"))
        has_name = any(k in node for k in ("name", "dish", "food_name", "cook_seconds", "cook_time"))
        if has_id and has_name:
            found.append(node)
        else:
            for val in node.values():
                if isinstance(val, (list, dict)):
                    found.extend(_collect_dish_entries(val))
    return found


def sanitize_recognized_items(
    raw_payload: dict[str, Any],
    detections: list[dict[str, Any]],
    *,
    pot_tag_id: int | None = None,
) -> list[dict[str, Any]]:
    """Filter, validate, and deduplicate model dish predictions against detected tags."""
    valid_ids: list[int] = []
    seen_det: set[int] = set()
    for det in detections:
        try:
            tid = int(det["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if pot_tag_id is not None and tid == int(pot_tag_id):
            continue
        if tid not in seen_det:
            seen_det.add(tid)
            valid_ids.append(tid)
    valid_ids.sort()
    valid_set = set(valid_ids)

    raw_items = _collect_dish_entries(raw_payload)

    by_id: dict[int, dict[str, Any]] = {}
    for entry in raw_items:
        raw_tid = entry.get("food_tag_id", entry.get("tag_id", entry.get("id")))
        tid = _parse_tag_id(raw_tid)
        if tid is None or tid not in valid_set or tid in by_id:
            continue
        name = str(entry.get("name", entry.get("food_name", entry.get("dish", "")))).strip()[:24]
        if not name:
            name = f"食材#{tid}"
        cook_seconds = _coerce_cook_seconds(entry.get("cook_seconds", entry.get("cook_time", 15)))
        reason = str(entry.get("reason", "")).strip()[:80]
        by_id[tid] = {
            "food_tag_id": tid,
            "name": name,
            "cook_seconds": cook_seconds,
            "reason": reason,
        }

    for tid in valid_ids:
        if tid not in by_id:
            by_id[tid] = {
                "food_tag_id": tid,
                "name": f"未知食材#{tid}",
                "cook_seconds": 20,
                "reason": "模型未返回该标签，请手动确认",
            }

    # Ensure dish names are strictly unique (required by hotpotos.menu.parse_menu)
    used_names: set[str] = set()
    result: list[dict[str, Any]] = []
    for tid in valid_ids:
        item = by_id[tid]
        base_name = item["name"]
        final_name = base_name
        if final_name in used_names:
            final_name = f"{base_name}#{tid}"
        used_names.add(final_name)
        item["name"] = final_name
        result.append(item)

    return result


def build_glm_messages(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Build OpenAI-compatible vision chat messages for Zhipu GLM."""
    image_b64 = str(snapshot.get("image_b64") or "")
    width = snapshot.get("width", 0)
    height = snapshot.get("height", 0)
    pot_tag_id = snapshot.get("pot_tag_id")
    detections = snapshot.get("detections") or []

    compact_tags = [
        {
            "tag_id": int(d["id"]),
            "center_px": d.get("center_px"),
            "bbox_px": d.get("bbox_px"),
        }
        for d in detections
        if pot_tag_id is None or int(d["id"]) != int(pot_tag_id)
    ]

    system_prompt = (
        "你是智能火锅机器人 HotpotOS 的视觉识菜助手。"
        "用户会提供一张带有绿色标注框和 `TAG #ID` 文字的俯拍菜品图，以及每个 AprilTag 的像素坐标。"
        "每个 AprilTag 贴在对应的食材盘子/滤网/夹取目标旁边。"
        "请根据图片内容和每个 TAG 的位置，识别出每个 TAG 对应的中文火锅食材名称，并给出合理的火锅推荐涮煮秒数（cook_seconds，整数，单位秒）。"
        "严格要求：\n"
        "1. 只返回纯 JSON 对象，不要包含任何额外解释或 Markdown 代码块。\n"
        "2. 只输出给定 tag_id 列表中的标签，不要编造不存在的 tag_id。\n"
        "3. 菜名简洁自然（2-8个中文字，例如：肥牛卷、毛肚、虾滑、土豆片、生菜、蟹柳、冻豆腐、藕片、金针菇等）；若画面里是水果/零食/道具等非典型火锅食材，也请如实简洁命名。\n"
        "4. cook_seconds 推荐在 10 到 300 秒之间（整数）：常见火锅食材按真实口感推荐（如毛肚 12s、肥牛 15s、生菜 15s、土豆片 90s、丸子 180s）；若是水果或演示道具等通常无需久煮的物品，请给 10-15 秒的演示时长并在 reason 中说明，不要返回 0 秒。\n"
        "5. 返回格式必须严格为：\n"
        '{"items":[{"food_tag_id":0,"name":"肥牛卷","cook_seconds":15,"reason":"薄切牛肉变色即熟"}]}'
    )

    user_text = (
        f"图片分辨率：{width}x{height}。\n"
        f"检测到的食材 AprilTag 列表（像素坐标左上角为原点）：\n"
        f"{json.dumps(compact_tags, ensure_ascii=False)}\n"
        "请为列表中的每一个 tag_id 识别对应食材并返回严格 JSON。"
    )

    return [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                },
                {"type": "text", "text": user_text},
            ],
        },
    ]


def recognize_dishes_from_snapshot(
    snapshot: dict[str, Any],
    *,
    api_key: str | None = None,
    model: str | None = None,
    api_url: str | None = None,
    timeout_sec: float = 30.0,
) -> dict[str, Any]:
    """Call Zhipu GLM vision API with annotated snapshot + tag coordinates and return sanitized menu items."""
    image_b64 = str(snapshot.get("image_b64") or "").strip()
    if not image_b64:
        raise FoodVisionError("视觉快照缺少图像数据")

    pot_tag_id = snapshot.get("pot_tag_id")
    detections = list(snapshot.get("detections") or [])
    food_detections = [
        d for d in detections if pot_tag_id is None or int(d.get("id", -1)) != int(pot_tag_id)
    ]
    if not food_detections:
        raise FoodVisionError("画面中未检测到任何食材 AprilTag，请调整菜品位置或检查 food_view 视野后重试")

    resolved_key = (api_key or "").strip() or load_env_value("GLM_API_KEY")
    if not resolved_key:
        raise FoodVisionError("未配置 GLM_API_KEY（请在项目根目录 .env 文件或环境变量中设置）")

    chosen_model = (model or "").strip() or load_env_value("GLM_VISION_MODEL") or DEFAULT_GLM_MODEL
    endpoint = (api_url or "").strip() or load_env_value("GLM_API_URL") or GLM_API_URL

    payload = {
        "model": chosen_model,
        "messages": build_glm_messages(snapshot),
        "temperature": 0.2,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {resolved_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise FoodVisionError(f"GLM API 返回 HTTP {exc.code}：{detail}") from exc
    except urllib.error.URLError as exc:
        raise FoodVisionError(f"无法连接 GLM API：{exc.reason}") from exc
    except Exception as exc:
        raise FoodVisionError(f"调用 GLM API 失败：{exc}") from exc

    choices = resp_data.get("choices") or []
    if not choices:
        raise FoodVisionError(f"GLM API 未返回 choices：{str(resp_data)[:200]}")

    content = choices[0].get("message", {}).get("content", "")
    if isinstance(content, list):
        raw_text = "\n".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        ).strip()
    else:
        raw_text = str(content or "").strip()

    try:
        parsed = extract_json_payload(raw_text)
    except ValueError as exc:
        raise FoodVisionError(str(exc)) from exc

    items = sanitize_recognized_items(parsed, food_detections, pot_tag_id=pot_tag_id)
    return {
        "items": items,
        "model": chosen_model,
        "raw_text": raw_text,
        "detected_tag_ids": [item["food_tag_id"] for item in items],
    }
