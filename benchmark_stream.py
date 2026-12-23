"""Measure server-side first visible delta. No credentials or personal history."""
import argparse
import asyncio
import math
import statistics
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import config
from memory import Memory
from turn import run_turn


class Stub:
    async def ainvoke(self, messages):
        return SimpleNamespace(content="user_low")

    async def astream(self, messages):
        for part in ("你好", "（停", "）", "。"):
            yield SimpleNamespace(content=part)


TOPICS = "春天 秋天 长城 黄河 珠江 广州 海洋 大雪 森林 竹子 荷花 月亮 彩虹 太阳 高铁 江南 台风 云朵 晚霞 晨雾".split()


async def sample(model, db, topic):
    mem = Memory(db_path=db)
    try:
        started = time.perf_counter()
        first = None
        async for kind, payload in run_turn(model, Stub(), mem, None,
                                            f"请用一句话介绍{topic}。", allow_web=False):
            if kind == "error":
                raise RuntimeError("failed stream")
            if kind == "delta" and payload["text"].strip() and first is None:
                first = time.perf_counter()
        end = time.perf_counter()
        if first is None or mem.count() != 2:
            raise RuntimeError("missing text or incomplete turn")
        return (first-started)*1000, (end-started)*1000
    finally:
        mem.close()


async def main(args):
    model = Stub()
    if args.model:
        from langchain_openai import ChatOpenAI
        model = ChatOpenAI(model=args.model, api_key="local",
                           base_url=f"http://127.0.0.1:{args.port}/v1",
                           temperature=0, max_tokens=64, timeout=90, max_retries=0)
    with tempfile.TemporaryDirectory() as folder:
        # Do not change the production timeout. Only allow extra time for cold prefill.
        original = config.STREAM_IDLE_TIMEOUT
        try:
            config.STREAM_IDLE_TIMEOUT = 90
            cold = await sample(model, Path(folder) / "warmup.db", "夏天")
        finally:
            config.STREAM_IDLE_TIMEOUT = original
        print(f"warmup TTFT={cold[0]:.2f}ms (excluded, idle timeout 90s)")
        samples = [await sample(model, Path(folder) / f"{i}.db", TOPICS[i % len(TOPICS)])
                   for i in range(args.n)]
    print("model:", args.model or "stub (no inference)", "n:", args.n)
    for name, series in zip(("TTFT", "total"), zip(*samples)):
        p95 = sorted(series)[math.ceil(.95*len(series))-1]
        print(f"{name}: median={statistics.median(series):.2f}ms p95={p95:.2f}ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="local OpenAI-compatible model (default: no inference)")
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("-n", type=int, default=20)
    options = parser.parse_args()
    if options.n < 1:
        parser.error("n must be positive")
    asyncio.run(main(options))
