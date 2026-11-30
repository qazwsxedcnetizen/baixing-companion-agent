"""appraise.py 自测 —— A 半不碰 API，B 半真发请求（要 `chapter1/.env` 里的 key）。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_appraise.py

（不是 pytest —— 本仓库没装 pytest。它就是普通脚本，全绿退出码 0。）
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import appraise  # noqa: E402
import config  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


# ══ A 半：不碰 API（确定性）══════════════════════════

print("── A① 解析容错：模型说人话也能抠出来 ──────────")
check("精确", appraise.parse_event("user_low"), "user_low")
check("大写 + 换行", appraise.parse_event("USER_LOW\n"), "user_low")
check("带中文标点", appraise.parse_event("类别：mentioned_other。"), "mentioned_other")
check("被引号包住", appraise.parse_event("「warmth_received」"), "warmth_received")
check("多说一句", appraise.parse_event("我猜是 nothing 吧"), "nothing")
check("空串", appraise.parse_event(""), "nothing")
check("纯乱码", appraise.parse_event("香蕉"), "nothing")
check("None", appraise.parse_event(None), "nothing")

print("\n── A② 兜底：模型炸了/超时 → nothing，不抛异常 ──")


class _Boom:
    """假装 ainvoke 直接报错。"""

    async def ainvoke(self, *_a, **_k):
        raise RuntimeError("模型挂了")


class _Slow:
    """假装 ainvoke 卡住。"""

    async def ainvoke(self, *_a, **_k):
        await asyncio.sleep(5)
        return type("R", (), {"content": "nothing"})()


async def _fallback_tests() -> None:
    check("模型报错 → nothing", await appraise.appraise(_Boom(), "还行吧"), "nothing")
    check(
        "模型超时 → nothing",
        await appraise.appraise(_Slow(), "还行吧", timeout=0.2),
        "nothing",
    )


asyncio.run(_fallback_tests())

print("\n── A③ 事件表与 config 分数表同步（import 时已断言）──")
check("事件名完全一致", set(appraise._EVENTS), set(config.MOOD_EVENT_DELTA))

# ══ B 半：真发请求 ═══════════════════════════════════

print("\n── B 分类实测（真调 DeepSeek）────────────────")


# (用户那句话, 期望类别)
# ★ 裸回应（嗯 / 哦 / 不知道）**已拍板 → nothing**（2026-10-12）：
#   「默认善意」= 拿不准就**不读**；`user_low` 要**有证据**（如泄气的「还行吧」）。
CASES: list[tuple[str, str]] = [
    ("还行吧", "user_low"),
    ("有点累", "user_low"),
    ("挺烦的，工作上的事", "user_low"),
    ("嗯", "nothing"),          # ★ 不带信息的应答，不是「他不好」
    ("哦", "nothing"),          # ★ 同上
    ("不知道", "nothing"),      # ★ 同上
    ("我最近认识了一个女生，挺聊得来的", "mentioned_other"),
    ("我还记得你说过的那幅荷花", "warmth_received"),
    ("你今天画的什么", "nothing"),
    ("明天要下雨吗", "nothing"),
]


async def _run_cases() -> None:
    global ok, fail
    config.assert_ready()
    model = appraise.build_appraiser()
    for text, want in CASES:
        got = await appraise.appraise(model, text)
        good = got == want
        print(f"{'✅' if good else '⚠️'} 「{text}」→ {got}（期望 {want}）")
        ok, fail = ok + good, fail + (not good)
    print(
        "\n★ 仍是**单次采样** —— 分类器不是确定性的（temperature=0 也会抖）。"
        "\n  出现 ⚠️ 先再跑一轮看稳不稳，**别急着改 prompt**。"
    )


asyncio.run(_run_cases())

print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
