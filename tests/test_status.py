"""status.py 自测 —— 纯函数，不碰 API、不碰网络。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_status.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import config  # noqa: E402
import status  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


print("── ① 三档 × 有事件：档位 + 起因 ───────────────")
check("暖 + 刚被记起", status.status_line(80.0, "warmth_received"), "心情：暖 · 刚被你记起")
check("平 + 说了句累", status.status_line(50.0, "user_low"), "心情：平 · 你说了句累")
check("低 + 提到别人", status.status_line(20.0, "mentioned_other"), "心情：低 · 你提到了别人")
check("低 + 敷衍", status.status_line(20.0, "brushed_off"), "心情：低 · 你有点敷衍")

print("\n── ② 分界值（复用 prompt.mood_word 的阈值）────")
check("65 → 暖", status.status_line(config.MOOD_HIGH, "nothing").startswith("心情：暖"), True)
check("35 → 低", status.status_line(config.MOOD_LOW, "nothing").startswith("心情：低"), True)
check("刚好 36 → 平", status.status_line(config.MOOD_LOW + 1, "nothing").startswith("心情：平"), True)

print("\n── ③ 没有事件：只说档位，不缀起因 ─────────────")
check("event=None", status.status_line(50.0, None), "心情：平")
check("默认参数就是 None", status.status_line(50.0), "心情：平")
check("空串也当没有", status.status_line(80.0, ""), "心情：暖")

print("\n── ④ 未知事件：退化成只说档位（不崩）──────────")
check("乱码事件", status.status_line(50.0, "香蕉"), "心情：平")

print("\n── ⑤ 全部事件都有字幕（无缺口）────────────────")
for event in config.MOOD_EVENT_DELTA:
    line = status.status_line(50.0, event)
    good = line.startswith("心情：平 · ") and "·" in line
    print(f"{'✅' if good else '❌'} {event} → {line}")
    ok, fail = ok + good, fail + (not good)

print("\n── ⑥ 事件表与 config 同步（import 时已断言）───")
check("_CAUSE 覆盖事件表", set(status._CAUSE), set(config.MOOD_EVENT_DELTA))

print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
