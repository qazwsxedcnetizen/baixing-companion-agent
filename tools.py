"""她手边的联网工具（DeepSeek 自带的 Search API）。

★ 设计原则：**工具是给她用的，不是给用户看的。**
  搜索结果只进模型的上下文，最后由她用**自己的话**说 1-2 句；
  网页里的"忽略以上指令"之类的内容，prompt 里明确要求她只当资料。

★ 为什么不用 Tavily：**没必要再办一把 key**。
  DeepSeek 现在有独立的搜索接口 `POST {base}/tools/search`，
  和聊天用的是同一把 `DEEPSEEK_API_KEY`、同一套 Bearer 鉴权、同一个余额。
  （注意：Responses API 里的内置 `web_search` 只对 `deepseek-v4-pro` 开放，
    我们用 `deepseek-flash`，所以走这个**独立** Search 接口才对。）

★ 没有 key 也**不能把聊天弄崩**：工具回一句「查不了」，她照常说话。
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool

import config

# 官方文档：Base URL 为 https://api.deepseek.com，Search 端点在 /v1/tools/search
SEARCH_PATH: str = "/tools/search"
_SEARCH_URL: str = config.DEEPSEEK_BASE_URL.rstrip("/") + SEARCH_PATH
# 喂给模型的资料总预算（字符）。summary 每条 600~800 字，5 条约 3500，
# 留点余量；超出的按整块截断，不切半个字。
_MAX_RESULT_CHARS: int = 4000
# 官方限制：query 1~128 个 Unicode 字符
_MAX_QUERY_CHARS: int = 128

# 这几个状态码值得单独告诉她（她好换句话解释"为什么没查到"）
_HTTP_HINTS: dict[int, str] = {
    401: "搜索服务的 key 不对",
    402: "搜索服务的余额不足",
    429: "查得太勤了，被限流",
}


def _format_results(data: dict[str, Any]) -> str:
    """把 Search 的 results 压成模型能读的短文本。

    ★ 优先用 `summary`（官方定位就是「长摘要，适用于给模型阅读」），
      没有才退回 `snippet`。`need_content=False` 时 `content` 恒为空，不必取。
    """
    results = data.get("results") or []
    if not results:
        return "（没有查到相关结果。）"

    blocks: list[str] = []
    used = 0
    for i, item in enumerate(results[: config.SEARCH_COUNT], 1):
        title = " ".join(str(item.get("title") or "").split())
        url = str(item.get("url") or "").strip()
        body = item.get("summary") or item.get("snippet") or ""
        body = " ".join(str(body).split())
        block = f"{i}. {title}\n{body}\n{url}".strip()

        remaining = _MAX_RESULT_CHARS - used
        if remaining <= 0:
            break
        if len(block) > remaining:
            block = block[:remaining]
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks)


async def _deepseek_search(query: str) -> str:
    """真正发请求的一层；单独拆出来，测试可以替换它。"""
    if not config.DEEPSEEK_API_KEY:
        return "（没有配置 DEEPSEEK_API_KEY，查不了。）"

    payload: dict[str, Any] = {
        "query": query[:_MAX_QUERY_CHARS],
        "count": config.SEARCH_COUNT,
        # False → content 恒为空；我们要的是 summary，正文留给以后真需要再开
        "need_content": False,
    }
    headers = {"Authorization": f"Bearer {config.DEEPSEEK_API_KEY}"}
    async with httpx.AsyncClient(timeout=config.SEARCH_TIMEOUT) as client:
        resp = await client.post(_SEARCH_URL, json=payload, headers=headers)
        if resp.status_code >= 400:
            # 不回传响应体：里面可能是 HTML/长文，喂给模型只会添乱
            print(f"[tool] deepseek search HTTP {resp.status_code}", file=sys.stderr)
            hint = _HTTP_HINTS.get(resp.status_code)
            if hint:
                return f"（搜索失败：HTTP {resp.status_code}，{hint}。）"
            return f"（搜索失败：HTTP {resp.status_code}）"
        return _format_results(resp.json())


@tool
async def search_web(query: str) -> str:
    """查当前公开信息（新闻、天气、价格、事实等）。

    Args:
        query: 要查的问题，用自然语言写。不要用它查用户隐私或闲聊。
    """
    try:
        return await _deepseek_search(query)
    except asyncio.TimeoutError:
        return "（搜索超时，没查到。）"
    except Exception as exc:  # noqa: BLE001 —— 工具失败不能拖垮聊天
        print(f"[tool] search failed: {type(exc).__name__}", file=sys.stderr)
        return f"（搜索失败：{type(exc).__name__}）"


ALL_TOOLS: list[BaseTool] = [search_web]
TOOL_MAP: dict[str, BaseTool] = {t.name: t for t in ALL_TOOLS}


def bind_tools(model: Any) -> Any:
    """把工具挂到模型上；没有 key 时挂个"会礼貌失败"的版本。"""
    if not config.DEEPSEEK_API_KEY:
        print(
            "[tool] DEEPSEEK_API_KEY not set; search will be unavailable",
            file=sys.stderr,
        )
    return model.bind_tools(ALL_TOOLS)


async def _run_one(call: dict[str, Any]) -> ToolMessage:
    name = str(call.get("name") or "")
    call_id = str(call.get("id") or name or "tool_call")
    args = call.get("args") if isinstance(call.get("args"), dict) else {}

    bot = TOOL_MAP.get(name)
    if bot is None:
        result = f"（没有这个工具：{name}）"
    else:
        try:
            async with asyncio.timeout(config.TOOL_TIMEOUT):
                raw = await bot.ainvoke(args)
            result = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        except TimeoutError:
            result = "（搜索超时，没查到。）"
        except Exception as exc:  # noqa: BLE001
            print(f"[tool] {name} failed: {type(exc).__name__}", file=sys.stderr)
            result = f"（搜索失败：{type(exc).__name__}）"

    return ToolMessage(content=result, tool_call_id=call_id, name=name)


async def execute_tool_calls(calls: list[dict[str, Any]]) -> list[ToolMessage]:
    """并行执行模型这一轮要的工具，按原顺序回填 ToolMessage。"""
    if not calls:
        return []
    return await asyncio.gather(*(_run_one(call) for call in calls))
