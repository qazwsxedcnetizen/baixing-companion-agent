"""prompt.py 自测 —— 只验「事件段」的开关与心情分档。全程不碰 API。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_prompt.py
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import config  # noqa: E402
import prompt  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


_KEY = "你回过味来"  # 事件段的标题里独有的字样

print("── ① 事件段：该出现时才出现 ──────────────────")
check("不传 event → 无该段", _KEY in prompt.build_system_prompt(), False)
check("event=None → 无该段", _KEY in prompt.build_system_prompt(event=None), False)
check("event=nothing → 无该段", _KEY in prompt.build_system_prompt(event="nothing"), False)
check("未知事件 → 无该段（兜底）", _KEY in prompt.build_system_prompt(event="香蕉"), False)
for name in prompt._EVENT_HINT:
    check(f"event={name} → 有该段", _KEY in prompt.build_system_prompt(event=name), True)

print("\n── ② 心情分档 ────────────────────────────────")
check("mood=80 → 暖", prompt.mood_word(80.0), "暖")
check("边界 65 → 暖", prompt.mood_word(config.MOOD_HIGH), "暖")
check("mood=50 → 平", prompt.mood_word(50.0), "平")
check("边界 35 → 低", prompt.mood_word(config.MOOD_LOW), "低")
check("mood=20 → 低", prompt.mood_word(20.0), "低")

print("\n── ③ 事件表同步（import 时已断言）────────────")
check(
    "提示表 + nothing == config 事件表",
    set(prompt._EVENT_HINT) | {"nothing"},
    set(config.MOOD_EVENT_DELTA),
)

print("\n── ④ 天气类别（窗外背景用）────────────────────")
# ★ 它必须和「她说出口的天气」同源 —— 从同一张表的文字里推，不另立一张月份表。
check("2 月 → rain", prompt.weather_kind(datetime(2026, 2, 1)), "rain")
check("6 月（梅雨）→ rain", prompt.weather_kind(datetime(2026, 6, 1)), "rain")
check("8 月（雷阵雨）→ rain", prompt.weather_kind(datetime(2026, 8, 1)), "rain")
check("10 月 → rain", prompt.weather_kind(datetime(2026, 10, 1)), "rain")
check("7 月（晴热）→ clear", prompt.weather_kind(datetime(2026, 7, 1)), "clear")
check("1 月（阴）→ overcast", prompt.weather_kind(datetime(2026, 1, 1)), "overcast")
check(
    "12 个月都落在三种之内",
    set(prompt.weather_kind(datetime(2026, m, 1)) for m in range(1, 13))
    <= {"rain", "clear", "overcast"},
    True,
)
check(
    "kind 与文本同源（说了雨就得画雨）",
    all(
        ("雨" in prompt.weather_text(datetime(2026, m, 1))) ==
        (prompt.weather_kind(datetime(2026, m, 1)) == "rain")
        for m in range(1, 13)
    ),
    True,
)

print("\n── ⑤ 联网开关：整块撤掉，不留「手机在兜里」 ──")
check(
    "开着 → 有「你可以查东西」",
    "你可以查东西" in prompt.build_system_prompt(allow_web=True),
    True,
)
check(
    "★ 关着 → 一个字都没有",
    "你可以查东西" in prompt.build_system_prompt(allow_web=False),
    False,
)
check(
    "关着也别留下「手边有手机」（她会说「我查一下」然后没下文）",
    "手边有手机" in prompt.build_system_prompt(allow_web=False),
    False,
)

print("\n── ⑥ 体积 ────────────────────────────────────")
base = len(prompt.build_system_prompt())
ev = len(prompt.build_system_prompt(event="user_low"))
print(f"   baseline = {base} 字符，带事件 = {ev}（+{ev - base}）")
check("事件段只占小头（< 400 字符）", ev - base < 400, True)

print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
