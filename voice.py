"""白星的嗓子 —— edge-tts（微软的免费在线合成），只做一件事：**一句话 → mp3 字节**。

为什么单独一个模块：`server.py` 只需要知道「给我这段文字的音频」，不该知道微软那套
websocket / SSML。以后换供应商（比如上 GPT-SoVITS 克隆音色），只动这个文件。

★ **流式**：`Communicate.stream()` 是边合成边吐块的 —— 第一块常在半秒内就到，
  前端拿到就能开播。要是等整句合成完再播，一句长话能多等好几秒。
★ **缓存短句**：像「……嗯。」这种会反复出现，合成一次就够了。只缓存很短的句子 ——
  长句几乎不重复，存着纯占内存。
★ 合成失败**不吞异常**：让调用方决定怎么兜（这条流一旦开始推就没法改状态码了）。
"""

from __future__ import annotations

import asyncio
import sys
from collections import OrderedDict
from collections.abc import AsyncIterator

import edge_tts

import config

# 多短的句子值得缓存（字符数）。超过这个长度基本不会原样重复。
_SHORT_CHARS: int = 12


class _LruCache:
    """够用的 LRU：key = (音色, 语速, 文字)，value = 整段 mp3。"""

    def __init__(self, max_items: int) -> None:
        self._max: int = max_items
        self._data: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()

    def get(self, key: tuple[str, str, str]) -> bytes | None:
        if key not in self._data:
            return None
        self._data.move_to_end(key)
        return self._data[key]

    def put(self, key: tuple[str, str, str], value: bytes) -> None:
        self._data[key] = value
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()


_CACHE = _LruCache(config.TTS_CACHE_MAX)


def _key(text: str) -> tuple[str, str, str]:
    return (config.TTS_VOICE, config.TTS_RATE, text)


async def synthesize(text: str) -> AsyncIterator[bytes]:
    """把一句话合成成 mp3，边合成边吐。

    ⚠️ 空文字**什么都不吐**（当作正常结束，不报错）—— 前端切句可能切出空白。
    ⚠️ 整个合成受 `config.TTS_TIMEOUT` 约束：微软那边偶尔会挂住，
       不设上限的话前端的播放队列会永远卡在这一句。
    """
    text = " ".join(text.split()).strip()
    if not text:
        return
    text = text[: config.TTS_MAX_CHARS]

    cached = _CACHE.get(_key(text))
    if cached is not None:
        yield cached
        return

    pieces: list[bytes] = []
    communicate = edge_tts.Communicate(text, config.TTS_VOICE, rate=config.TTS_RATE)
    async with asyncio.timeout(config.TTS_TIMEOUT):
        async for chunk in communicate.stream():
            if chunk.get("type") != "audio":
                continue            # WordBoundary 之类的元数据，不要
            data = chunk["data"]
            if not data:
                continue
            pieces.append(data)
            yield data

    if pieces and len(text) <= _SHORT_CHARS:
        _CACHE.put(_key(text), b"".join(pieces))


def log_failure(exc: BaseException) -> None:
    """统一的失败日志（纯 ASCII 前缀：GBK 重定向下中文 / emoji 会打死，见 2026-10-05 的坑）。"""
    print(f"[tts] {type(exc).__name__}: {exc}", file=sys.stderr)
