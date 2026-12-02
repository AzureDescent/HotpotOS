"""Run one basket cycle with a simulated arm."""

import argparse
import math
import time
from collections.abc import Callable
from typing import Protocol


# Labels and times are for the simulated demo.
DEMO_INGREDIENTS = {"demo_a": ("肥牛卷", 3), "demo_b": ("蟹味菇", 5)}


class BasketExecutor(Protocol):
    """Return after successful completion, or raise on failure."""

    def place_basket(self) -> None: ...
    def retrieve_basket(self) -> None: ...


def run_cycle(
    executor: BasketExecutor,
    cook_seconds: float,
    report: Callable[[str], None] = print,
    wait: Callable[[float], None] = time.sleep,
    *,
    on_stage: Callable[[str, str], None] | None = None,
) -> bool:
    if not math.isfinite(cook_seconds) or cook_seconds < 0:
        raise ValueError("cook time must be finite and nonnegative")

    def emit(stage: str, message: str) -> None:
        report(message)
        if on_stage is not None:
            on_stage(stage, message)

    emit("placing", "放篮中")
    try:
        executor.place_basket()
    except (RuntimeError, TimeoutError) as error:
        emit("failed", f"放篮失败，等待人工处理：{error}")
        return False

    emit("cooking", f"计时中（{cook_seconds:g} 秒）")
    wait(cook_seconds)

    emit("retrieving", "取篮中")
    try:
        executor.retrieve_basket()
    except (RuntimeError, TimeoutError) as error:
        emit("failed", f"取篮失败，等待人工处理：{error}")
        return False

    emit("completed", "完成")
    return True


class SimulatedExecutor:
    def __init__(self, failure: str | None = None, *, action_seconds: float = 0):
        self.failure = failure
        self.action_seconds = action_seconds

    def place_basket(self) -> None:
        print("[仿真] 取篮 → 抬升 → 移至锅位 → 放篮")
        if self.action_seconds:
            time.sleep(self.action_seconds)
        if self.failure == "place":
            raise TimeoutError("模拟放篮超时")

    def retrieve_basket(self) -> None:
        print("[仿真] 从锅位取篮 → 抬升 → 放回出料位")
        if self.action_seconds:
            time.sleep(self.action_seconds)
        if self.failure == "retrieve":
            raise TimeoutError("模拟取篮超时")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ingredient_id", help="来自扫码或人工输入的食材 ID")
    parser.add_argument("--yes", action="store_true", help="预先确认模拟任务")
    parser.add_argument("--fail", choices=("place", "retrieve"), help="模拟动作超时")
    args = parser.parse_args()

    if args.ingredient_id not in DEMO_INGREDIENTS:
        parser.error("未知食材 ID，可选 demo_a 或 demo_b")

    _, cook_seconds = DEMO_INGREDIENTS[args.ingredient_id]
    print(f"待确认：{args.ingredient_id}，模拟计时 {cook_seconds} 秒")
    try:
        if not args.yes and input("输入 y 确认启动：").strip().lower() != "y":
            print("已取消")
            return 0
        return 0 if run_cycle(SimulatedExecutor(args.fail), cook_seconds) else 1
    except (EOFError, KeyboardInterrupt):
        print("\n已停止模拟任务")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
