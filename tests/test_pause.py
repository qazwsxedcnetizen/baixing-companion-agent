"""pause.py 自测 —— 纯函数，不碰 API、不碰网络。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_pause.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import config  # noqa: E402
import pause  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


def run(pieces: list[str]) -> tuple[list[tuple[str, dict]], str]:
    """把一串 chunk 喂进解析器，返回 (事件序列, 净文本)。"""
    parser = pause.PauseParser(config.PAUSE_SECONDS)
    events: list[tuple[str, dict]] = []
    for piece in pieces:
        events.extend(parser.feed(piece))
    events.extend(parser.flush())
    return events, parser.reply


print("── ① 基本：标记被摘掉，变成 pause 事件 ────────")
ev, text = run(["嗯。", "（停）", "我在。"])
check("事件序列", [(k, d.get("text") or d.get("kind")) for k, d in ev],
      [("delta", "嗯。"), ("pause", "short"), ("delta", "我在。")])
check("净文本不含标记", text, "嗯。我在。")
check("pause 带秒数（来自 config）", ev[1][1]["seconds"], config.PAUSE_SECONDS["short"])

print("\n── ② ★ 标记被切在两个 chunk 里 ──────────────")
ev, text = run(["嗯。", "（停", "）", "我在。"])
check("照样解析出来", [k for k, _ in ev], ["delta", "pause", "delta"])
check("净文本不含标记", text, "嗯。我在。")

ev, text = run(["呃", "（", "停", "久", "）", "好。"])
check("（停久）切成四块也认得", [d.get("kind") for k, d in ev if k == "pause"], ["long"])
check("净文本", text, "呃好。")

print("\n── ③ （停久）用 long 档 ──────────────────────")
ev, text = run(["……", "（停久）", "你这句话。"])
check("档位 = long", [d["kind"] for k, d in ev if k == "pause"], ["long"])
check("秒数 = long 那档", [d["seconds"] for k, d in ev if k == "pause"], [config.PAUSE_SECONDS["long"]])

print("\n── ④ 没有标记：一个字符都不许少 ──────────────")
raw = "……你今天说话，像没睡醒。"
ev, text = run([raw])
check("净文本 == 原文", text, raw)
check("只有一个 delta", [k for k, _ in ev], ["delta"])

print("\n── ⑤ ★ 末尾残留的半个标记：当作普通文本吐出去 ──")
ev, text = run(["好。", "（停"])
check("（停 没等到 ）→ 原文吐出", text, "好。（停")
ev, text = run(["好。", "（"])
check("孤零零一个（ → 照样吐出", text, "好。（")

print("\n── ⑥ 半角容错 ────────────────────────────────")
ev, text = run(["(停)", "好。"])
check("半角 (停) 也认", [d["kind"] for k, d in ev if k == "pause"], ["short"])
check("半角标记不进正文", text, "好。")

print("\n── ⑦ 一条回复里两个标记 ──────────────────────")
ev, text = run(["……", "（停久）", "你这句话太重了。", "（停）", "我不想假装没听见。"])
check("两个 pause，前长后短", [d["kind"] for k, d in ev if k == "pause"], ["long", "short"])
check("净文本干净", text, "……你这句话太重了。我不想假装没听见。")

print("\n── ⑧ ★ 标记独占一行：不许留下成串空行 ──────────")
# 她的原文长这样：'那就别撑着。\n\n（停）\n\n我在。'
# 把「（停）」摘掉后若留下 \n\n\n\n，气泡里会撑出三个空行（实测踩过的 bug）
ev, text = run(["那就别撑着。", "\n\n（停）\n\n", "我在。"])
check("空行被收走，只留一个换行", text, "那就别撑着。\n我在。")
check("标记照旧是 pause", [d["kind"] for k, d in ev if k == "pause"], ["short"])

ev, text = run(["\n\n（停）\n\n", "……"])
check("回复开头的空行去掉", text, "……")

ev, text = run(["好。", "\n\n（停）\n\n"])
check("结尾不留空行", text, "好。")

ev, text = run(["……有。", "（停）", "……不说了。"])
check("紧贴着写的标记 → 不硬塞换行", text, "……有。……不说了。")

print("\n── ⑨ ★ 她自己写的空行要留着（不能误伤）───────")
ev, text = run(["嗯。睡吧。", "\n\n", "窗户别忘了开条缝。"])
check("跨 chunk 也留着", text, "嗯。睡吧。\n\n窗户别忘了开条缝。")
ev, text = run(["嗯。睡吧。\n\n窗户别忘了开条缝。"])
check("整块也一样", text, "嗯。睡吧。\n\n窗户别忘了开条缝。")

print("\n── ⑩ 事件表与 config 同步 ────────────────────")
check("标记档位都在 PAUSE_SECONDS 里", set(pause._MARKS.values()), set(config.PAUSE_SECONDS))

print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
