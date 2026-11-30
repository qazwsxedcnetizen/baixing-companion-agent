"""工具调用闭环自测 —— 不碰 API、不联网。

守四件事：
  ① 模型要查 → 真的执行工具
  ② 工具结果以 ToolMessage 回填，模型第二轮**看得到**
  ③ 没有 key 时，搜索只回一句「查不了」，不抛异常、不拖垮聊天
  ④ DeepSeek Search 的返回能被压成模型读得懂的短文本（优先 summary）

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_tool_loop.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

from langchain_core.messages import AIMessageChunk, ToolMessage  # noqa: E402

import config  # noqa: E402
import tools  # noqa: E402
import turn  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


class FakeSearch:
    """假的 search_web：只记录参数，返回一段固定资料。"""

    name = "search_web"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def ainvoke(self, args: dict[str, Any]) -> str:
        self.calls.append(args)
        return "1. 绍兴天气\n今天小雨，19°C。\nhttps://example.com"


class ToolThenAnswerModel:
    """第一轮发 tool_call（参数故意切两块），第二轮看到 ToolMessage 后回答。"""

    def __init__(self) -> None:
        self.rounds = 0
        self.payloads: list[list[Any]] = []

    async def astream(self, payload):
        self.rounds += 1
        self.payloads.append(list(payload))
        if not any(isinstance(m, ToolMessage) for m in payload):
            # 真实 LangChain 流里就是 AIMessageChunk.tool_call_chunks
            yield AIMessageChunk(
                content="",
                tool_call_chunks=[
                    {
                        "index": 0,
                        "id": "call_1",
                        "name": "search_web",
                        "args": '{"query": "绍兴',
                    }
                ],
            )
            yield AIMessageChunk(
                content="",
                tool_call_chunks=[{"index": 0, "args": '天气"}'}],
            )
        else:
            yield AIMessageChunk(content="……查到了，")
            yield AIMessageChunk(content="绍兴今天小雨。")


def test_format() -> None:
    """④ 官方返回结构 → 短文本：优先 summary，没 summary 退回 snippet。"""
    print("── ④ 结果格式化（DeepSeek 返回结构）──────────")
    data = {
        "results": [
            {
                "title": "绍兴天气",
                "url": "https://example.com/a",
                "snippet": "短摘要不该被用到",
                "summary": "绍兴今天小雨，19 度。",
            },
            {
                "title": "另一个来源",
                "url": "https://example.com/b",
                "snippet": "这条没有 summary。",
                "summary": "",
            },
        ]
    }
    text = tools._format_results(data)
    check("★ 优先用 summary", "绍兴今天小雨" in text, True)
    check("有 summary 时不重复贴 snippet", "短摘要不该被用到" in text, False)
    check("没 summary 时退回 snippet", "这条没有 summary" in text, True)
    check("带上链接", "https://example.com/b" in text, True)
    check("空结果说清楚", "没有查到" in tools._format_results({"results": []}), True)


async def run() -> None:
    fake = FakeSearch()
    old = tools.TOOL_MAP["search_web"]
    old_key = config.DEEPSEEK_API_KEY
    tools.TOOL_MAP["search_web"] = fake  # type: ignore[assignment]
    try:
        print("── ① 工具调用 → 回填 → 第二轮流式 ──────────")
        model = ToolThenAnswerModel()
        pieces = [
            piece
            async for piece in turn.stream_chunks(
                model,
                [{"role": "user", "content": "绍兴今天天气？"}],
                idle_timeout=5,
            )
        ]
        text = "".join(pieces)
        check("正文只来自第二轮", text, "……查到了，绍兴今天小雨。")
        check("模型跑了两轮", model.rounds, 2)
        check("★ 工具真的被调用", fake.calls, [{"query": "绍兴天气"}])
        check(
            "★ 第二轮 payload 里有 ToolMessage",
            any(isinstance(m, ToolMessage) for m in model.payloads[-1]),
            True,
        )
        tool_msgs = [m for m in model.payloads[-1] if isinstance(m, ToolMessage)]
        if tool_msgs:
            check("ToolMessage 的 id 对得上", tool_msgs[0].tool_call_id, "call_1")
            check("工具结果原样回填", "今天小雨" in tool_msgs[0].content, True)
        else:
            check("★ 有 ToolMessage 可检查", False, True)

        print("\n── ② 没有 key：礼貌失败，不抛异常 ──────────")
        config.DEEPSEEK_API_KEY = ""
        no_key = await tools._deepseek_search("随便问问")
        check("明确说查不了", "查不了" in no_key, True)
    finally:
        tools.TOOL_MAP["search_web"] = old  # type: ignore[assignment]
        config.DEEPSEEK_API_KEY = old_key

    print()
    test_format()


print("═══ 工具调用闭环（假模型 + 假搜索，不碰 API）═══\n")
asyncio.run(run())
print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
