"""voice.py 自测 —— **不联网**：把 edge_tts.Communicate 换成假的，只验我们自己的逻辑。

验的是这四件事：
  ① 空文字 / 纯空白 → 一个字都不吐（前端切句会切出空白，不能让它去打网络）
  ② 只吐 audio 块，WordBoundary 之类的元数据要滤掉
  ③ 短句第二次走缓存（不再调合成）；长句不缓存
  ④ 合成挂住时会被 TTS_TIMEOUT 掐断，而不是永远等

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_voice.py
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import config  # noqa: E402
import voice  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


async def collect(text: str) -> list[bytes]:
    return [piece async for piece in voice.synthesize(text)]


# ── 假的合成器：记下被调了几次、收到的文字 ──────────────
calls: list[str] = []


class FakeCommunicate:
    def __init__(self, text: str, voice_name: str, rate: str | None = None) -> None:
        self.text = text
        calls.append(text)

    async def stream(self) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "WordBoundary", "offset": 0}   # 元数据，必须被滤掉
        yield {"type": "audio", "data": b"AAA"}
        yield {"type": "audio", "data": b"BBB"}


class HangingCommunicate:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def stream(self) -> AsyncIterator[dict[str, Any]]:
        await asyncio.sleep(60)                        # 永远等下去
        yield {"type": "audio", "data": b"never"}


def use(fake: Any) -> None:
    voice.edge_tts.Communicate = fake  # type: ignore[assignment]
    voice._CACHE.clear()
    calls.clear()


async def main() -> None:
    global ok, fail

    print("── ① 空文字不吐、也不调合成 ──────────────────")
    use(FakeCommunicate)
    check("空串 → 无音频块", await collect(""), [])
    check("纯空白 → 无音频块", await collect("   \n "), [])
    check("空串没有触发合成", calls, [])

    print("\n── ② 只吐 audio 块 ──────────────────────────")
    use(FakeCommunicate)
    check("两块音频都在", await collect("你好。"), [b"AAA", b"BBB"])
    check("元数据没漏出来", calls, ["你好。"])

    print("\n── ③ 缓存：短句只合成一次，长句不进缓存 ──────")
    use(FakeCommunicate)
    await collect("嗯。")                    # 第一次：调合成
    await collect("嗯。")                    # 第二次：应当命中缓存
    check("短句只调了一次合成", len(calls), 1)
    # ★ 缓存命中吐的是**整段一块**（当初就是这么存进去的）—— 前端只要一个能播的 blob，
    #   分不分块无所谓；这里就按"一块"断言，别指望它还原成两次。
    check("第二次拿到的内容一样", await collect("嗯。"), [b"AAABBB"])

    use(FakeCommunicate)
    long_text = "这是一句足够长的话，长到超出缓存阈值，所以不该被记住。" * 2
    await collect(long_text)
    await collect(long_text)
    check("长句两次都真的合成", len(calls), 2)

    print("\n── ④ 超时：合成挂住会被掐断 ─────────────────")
    use(HangingCommunicate)
    old_timeout = config.TTS_TIMEOUT
    config.TTS_TIMEOUT = 0.2
    try:
        timed_out = False
        try:
            await collect("喂。")
        except TimeoutError:
            timed_out = True
        check("挂住 → 抛 TimeoutError（不永远等）", timed_out, True)
    finally:
        config.TTS_TIMEOUT = old_timeout

    print("\n── ⑤ 超长文字按 TTS_MAX_CHARS 截断 ──────────")
    use(FakeCommunicate)
    await collect("长" * (config.TTS_MAX_CHARS + 50))
    check("送给合成器的字数被截断", len(calls[0]), config.TTS_MAX_CHARS)

    print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
    sys.exit(1 if fail else 0)


asyncio.run(main())
