"""turn.run_turn 的**超时护栏** —— 不碰 API、不起服务器。

守一个真事故（2026-10-15，你亲手撞上的）：
那位偶尔**既不报错、也不断开**，把请求晾在那儿
（实测：裸 httpx 直连也一样 —— 密集打几次 chat 就触发，`GET /models` 却永远正常）。
主流程当时**一个超时都没有** → 她永远干等：界面上"一个字都不说、也不报错"。

这个测试用**假模型**模拟"被晾着"，所以是确定性的、免费的。
它守三件事：
  ① 卡住了要在超时后**放弃**，而不是退化成干等
  ② 这一轮**作废**：她没说完的话不许落库（否则她"记得"自己从没说过的话）
  ③ 护栏**不许误伤慢的** —— 她慢慢写多久都行，只是不许长时间不出声

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_turn.py
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import config  # noqa: E402
import turn  # noqa: E402
from memory import Memory  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


# ── 四个假模型：一个被晾着、一个说半句、一个慢但活着、一个正常 ──────


class SilentModel:
    """一个字都不吐，永远不动 —— 被频控晾住的样子。"""

    async def astream(self, payload):
        await asyncio.sleep(3600)
        yield SimpleNamespace(content="")  # 这行永不执行；为的是让它成为 async generator


class HalfThenSilentModel:
    """说了半句，然后永远不动。"""

    async def astream(self, payload):
        yield SimpleNamespace(content="在。")
        await asyncio.sleep(3600)


class SlowButAliveModel:
    """慢，但**每 0.2 秒**吐一块 —— 不该被超时误伤。"""

    async def astream(self, payload):
        for piece in ["嗯。", "（停", "）", "……你回来了。"]:
            yield SimpleNamespace(content=piece)
            await asyncio.sleep(0.2)


class NormalModel:
    async def astream(self, payload):
        for piece in ["我在。"]:
            yield SimpleNamespace(content=piece)


class FakeAppraiser:
    """自评固定返回 nothing —— 这个测试只关心"她那边卡不卡"。"""

    async def ainvoke(self, messages):
        return SimpleNamespace(content="nothing")


def assistant_texts(mem: Memory) -> list[str]:
    return [m["content"] for m in mem.recent_with_time(50) if m["role"] == "assistant"]


async def collect(model, mem: Memory, text: str) -> tuple[list[str], list[dict], float]:
    """跑一个回合，返回 (事件名序列, 每个事件的数据, 耗时)。"""
    kinds: list[str] = []
    datas: list[dict] = []
    t0 = time.monotonic()
    async for kind, data in turn.run_turn(model, FakeAppraiser(), mem, None, text):
        kinds.append(kind)
        datas.append(data)
    return kinds, datas, time.monotonic() - t0


async def run() -> None:
    tmp = Path(tempfile.mkdtemp())
    mem = Memory(tmp / "test_turn.db")
    # ★ 默认 12 秒；测试里压到 0.6，免得跑一次测试要等到天荒地老。
    #   能被压说明 stream_chunks 是**调用时**读 config，而不是在定义时就把默认值钉死了。
    config.STREAM_IDLE_TIMEOUT = 0.6

    try:
        print("── ① 一个字都不吐（被晾着）─────────────────")
        kinds, datas, dt = await collect(SilentModel(), mem, "在吗")
        check("事件序列", kinds, ["start", "error"])
        check("★ 超时后放弃，不退化成干等（<3s）", dt < 3.0, True)
        check(
            "★ 给她那句「没接上」",
            datas[-1]["message"],
            "……这边一时没接上，你再说一遍。",
        )
        check("★ 她的回复没落库", assistant_texts(mem), [])
        check("你说了什么是落了库的（下一轮她还看得到）", mem.count(), 1)

        print("\n── ② 说了半句就卡住 ────────────────────────")
        kinds, datas, dt = await collect(HalfThenSilentModel(), mem, "你在干嘛")
        check("事件序列（半句先出去，再报卡）", kinds, ["start", "delta", "error"])
        check("★ 半句还在（不装没发生过）", datas[1]["text"], "在。")
        check("★ 措辞换成「断了」", datas[-1]["message"], "……话说到一半断了。")
        check("★ 依然不落库", assistant_texts(mem), [])

        print("\n── ③ 慢但活着（间隔 0.2s，超时 0.6s）───────")
        kinds, datas, dt = await collect(SlowButAliveModel(), mem, "回来了")
        check("★ 没被误伤（无 error）", "error" in kinds, False)
        check("正常走完（有结算）", kinds[-2:], ["mood", "status"])
        saved = assistant_texts(mem)
        check("她的回复落库了", len(saved), 1)
        check("★ 停顿标记没泄漏进落库正文", "（停" in saved[0], False)

        print("\n── ④ 卡过一轮之后，下一轮还正常 ────────────")
        kinds, _datas, dt = await collect(NormalModel(), mem, "还在吗")
        check("没被上一轮带坏", kinds[-2:], ["mood", "status"])
        check("她的回复又落库了", len(assistant_texts(mem)), 2)
    finally:
        mem.close()
        shutil.rmtree(tmp, ignore_errors=True)


print("═══ turn.run_turn 超时护栏（假模型，不碰 API）═══\n")
asyncio.run(run())
print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
