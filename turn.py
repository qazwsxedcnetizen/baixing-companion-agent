"""白星一个「回合」的核心（v0.3）

CLI（`chat.py`）和网页（`server.py`）走的是**同一份**回合逻辑 —— 差别只在**谁来消费**：
CLI 打印，网页把它包成 SSE 帧。所以这里吐的是**领域事件**（`(kind, data)` 元组），
**不碰任何 SSE 库** —— 否则 CLI 就被迫依赖 Web 那一套了。

一个回合的顺序（和 CLI 时代一致，只是改成"边流边推"）：

    你说的话 ─┬─▶ 她的话（流式）      ← 主
              └─▶ 自评你这句（并行）   ← 副，藏在"你读她回复"的间隙里
    两边都回来 → step(mood, 事件) → 存库 → 变成**下一轮**的底色（★ "滞后一轮"）

⇒ 你说「有点累」，她这一句照常，**下一句**才慢慢软下来。自评与她的回复并行，聊天一秒都不多等。

吐出的事件（kind）：

    start   本轮**用**的底色（step 之前）+ 一句话状态 + 上一轮的事件
    delta   她的话（已摘掉停顿标记）
    pause   停顿（kind: short/long，秒数来自 config.PAUSE_SECONDS）
    mood    结算后的新心情
    status  新的一句话状态
    error   她那边超时（`StreamStalled`）—— ★ 这一轮作废，不落库

`done` 不在这里 —— 那是 SSE 层的收尾约定（见 server.py）。
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from langchain_core.messages import AIMessage

import appraise
import config
import mood
import pause
import status
import tools as companion_tools
from memory import Memory
from prompt import build_system_prompt, mood_word

Message = dict[str, str]

# 「上一轮自评出来的事件」落库的 key。
# ★ 为什么要落库：CLI 里它是进程内变量，可网页版每个请求都是独立的。
#   存进 state 表之后，服务端对"要喂给模型的东西"就**零可变状态**了 —— 重启即续，
#   而且 CLI 聊一半、换网页接着聊，她照样"回过味来"。
_EVENT_KEY: str = "last_event"
# 上一次事件**什么时候**发生的。不是给模型看的 —— 是给「起因别太旧」那条规则用的（见 server.py）
_EVENT_AT_KEY: str = "last_event_at"


def keep_recent(messages: list[Message], max_pairs: int) -> list[Message]:
    """保留 system + 最近 max_pairs 轮对话（照搬 chapter1/2.ipynb 的做法）。"""
    system = [m for m in messages if m["role"] == "system"]
    dialogue = [m for m in messages if m["role"] != "system"]
    return system + dialogue[-max_pairs * 2 :]


def build_payload(
    history: list[Message],
    *,
    last_seen: datetime | None,
    mood_value: float,
    hint: str | None,
    allow_web: bool = True,
) -> list[Message]:
    """拼这一轮要发给模型的完整 messages。CLI 与网页共用这一处。"""
    system: Message = {
        "role": "system",
        "content": build_system_prompt(
            last_seen=last_seen, mood=mood_value, event=hint, allow_web=allow_web
        ),
    }
    return keep_recent([system, *history], config.MAX_PAIRS_HISTORY)


class StreamStalled(RuntimeError):
    """她那边**长时间没有任何新内容** —— 请求被晾着了（见 config.STREAM_IDLE_TIMEOUT）。

    ★ 单独一个类型（而不是复用 TimeoutError）：`run_turn` 要把它和"别的异常"分开，
      因为它意味着「**这一轮作废**」，而不是"程序出错了"。
    """

    def __init__(self, seconds: float) -> None:
        super().__init__(f"{seconds:.0f} 秒没有任何新内容")
        self.seconds: float = seconds


def _stall_text(partial: str) -> str:
    """超时后给她一句能看懂的话。

    已经说了半句 → 道个「断了」（别装作没发生过，那半句还挂在屏幕上）；
    一个字都没有 → 道个「没接上」，请对方再说一遍。
    """
    return "……话说到一半断了。" if partial else "……这边一时没接上，你再说一遍。"


async def _stream_model(
    model: Any,
    payload: list[Any],
    *,
    idle_timeout: float,
) -> AsyncIterator[Any]:
    """包一层「空闲超时」的原始 chunk 流；不解析、不判断类型。"""
    stream = model.astream(payload)
    try:
        while True:
            try:
                async with asyncio.timeout(idle_timeout):
                    chunk = await anext(stream)
            except StopAsyncIteration:
                return
            except TimeoutError as exc:  # asyncio.timeout 抛的是内建 TimeoutError
                raise StreamStalled(idle_timeout) from exc
            yield chunk
    finally:
        # ★ 必须显式关：`async for` 不会替你关内层生成器，
        #   中途掐断的那条连接会一直挂着（她在服务端的并发位就那么几个）。
        try:
            await stream.aclose()
        except Exception:  # noqa: BLE001 —— 关流失败不该盖掉真正的原因（超时 / 断开）
            pass


def _collect_tool_calls(
    slots: dict[int, dict[str, str]],
    chunk: Any,
) -> None:
    """把这一块的 tool_call 增量并进 slots（参数 JSON 可能被切在多个 chunk）。

    LangChain 的标准流式字段是 `tool_call_chunks`；有些 provider 会直接给
    已经解析好的 `tool_calls`，所以留一个兜底分支。
    """
    raw = getattr(chunk, "tool_call_chunks", None)
    if raw:
        for tc in raw:
            index = int(tc.get("index") or 0)
            slot = slots.setdefault(index, {"name": "", "args": "", "id": ""})
            if tc.get("name"):
                slot["name"] = str(tc["name"])
            if tc.get("args"):
                slot["args"] += str(tc["args"])
            if tc.get("id"):
                slot["id"] = str(tc["id"])
        return

    parsed = getattr(chunk, "tool_calls", None) or []
    for index, tc in enumerate(parsed):
        slot = slots.setdefault(index, {"name": "", "args": "", "id": ""})
        slot["name"] = str(tc.get("name") or slot["name"])
        if tc.get("args") is not None:
            slot["args"] = json.dumps(tc["args"], ensure_ascii=False)
        slot["id"] = str(tc.get("id") or slot["id"])


def _resolve_tool_calls(slots: dict[int, dict[str, str]]) -> list[dict[str, Any]]:
    """slots → LangChain 认识的 tool_calls 列表。"""
    calls: list[dict[str, Any]] = []
    for index in sorted(slots):
        slot = slots[index]
        try:
            args = json.loads(slot["args"] or "{}")
        except json.JSONDecodeError:
            args = {}
        if not isinstance(args, dict):
            args = {"query": str(args)}
        calls.append(
            {
                "name": slot["name"],
                "args": args,
                "id": slot["id"] or f"call_{index}",
            }
        )
    return calls


async def stream_chunks(
    model: Any,
    payload: list[Message],
    *,
    idle_timeout: float | None = None,
) -> AsyncIterator[str]:
    """★ 只吐**文本增量** —— 谁来消费都行（CLI 打印 / SSE 推送），且**带空闲超时**。

    工具调用在这里闭环：模型要查 → 执行 → 把 ToolMessage 回填 → 再流下一轮。
    对调用方仍然是"一串文本"，`turn.py` 的其余逻辑不用知道工具存在。

    停顿标记的解析不在这里 —— 那是 pause.PauseParser 的活（只影响展示与落库）。

    ⚠️ **空闲超时是必须的**：那位偶尔既不回也不断（见 config.STREAM_IDLE_TIMEOUT），
       没有它她就永远干等 —— 用户看到的是「她不理我」，而不是「出错了」。
    """
    if idle_timeout is None:
        idle_timeout = config.STREAM_IDLE_TIMEOUT

    messages: list[Any] = list(payload)
    # +1 是留给「工具都查完之后的最后一轮回答」
    for round_index in range(config.TOOL_MAX_ROUNDS + 1):
        text_parts: list[str] = []
        slots: dict[int, dict[str, str]] = {}

        async for chunk in _stream_model(model, messages, idle_timeout=idle_timeout):
            _collect_tool_calls(slots, chunk)
            content = getattr(chunk, "content", "")
            if isinstance(content, str):
                if content:
                    text_parts.append(content)
                    yield content
            elif isinstance(content, list):
                # 有些模型把正文放在 content blocks 里（type=text）
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        piece = str(block.get("text") or "")
                        if piece:
                            text_parts.append(piece)
                            yield piece

        calls = _resolve_tool_calls(slots)
        if not calls:
            return
        if round_index >= config.TOOL_MAX_ROUNDS:
            # 查太多次了，收手：不执行这一轮，也不凭空补话。
            return

        messages.append(AIMessage(content="".join(text_parts), tool_calls=calls))
        messages.extend(await companion_tools.execute_tool_calls(calls))


def load_hint(memory: Memory) -> str | None:
    """读「上一轮的事件」。从没有过 → None。"""
    return memory.get_state(_EVENT_KEY)


def save_hint(memory: Memory, event: str, now: datetime | None = None) -> None:
    """存「本轮的事件」+ 它发生的时刻。

    时刻是给 `hint_age_hours` 用的：**起因不能太旧** —— 隔了三天还说"因为你说了句累"，
    那是错误归因（那会儿的余温早衰减回基线了）。
    """
    memory.set_state(_EVENT_KEY, event)
    memory.set_state(_EVENT_AT_KEY, (now or datetime.now()).isoformat(timespec="seconds"))


def hint_age_hours(memory: Memory) -> float | None:
    """上一次事件到现在过了多少小时。没存过时刻（或存坏了）→ None。"""
    raw = memory.get_state(_EVENT_AT_KEY)
    if not raw:
        return None
    try:
        return (datetime.now() - datetime.fromisoformat(raw)).total_seconds() / 3600.0
    except ValueError:
        return None


async def run_turn(
    model: Any,
    appraiser: Any,
    memory: Memory,
    last_seen: datetime | None,
    user_text: str,
    *,
    allow_web: bool = True,
) -> AsyncIterator[tuple[str, dict]]:
    """跑一个回合，吐出 (kind, data)。

    `allow_web=False`：prompt 里去掉「可以查东西」那段。
    ★ **模型也得是没挂工具的那个** —— 这件事由调用方决定（见 `server.py`）。

    ⚠️ **数据库调用都不包 `asyncio.to_thread`**：它们全在事件循环线程里、全发生在
       **回合边界**（流开始前 / 流结束后），单行微秒级，从不出现在流式 chunk 之间 ——
       不会卡住 SSE 推送。`memory.py` 那边开了 WAL，CLI 与网页同时开着也不会锁死。
    """
    if user_text.startswith("记住：") or user_text == "查看记忆" or user_text.startswith("忘记编号："):
        if user_text == "查看记忆":
            answer = "\n".join(f"{i}. {s}" for i, s in memory.notes()) or "还没有已保存的笔记。"
        elif user_text.startswith("记住："):
            note = user_text[3:].strip()
            answer = f"已保存，编号 {memory.remember(note)}。" if 0 < len(note) <= 500 else "请提供 1 至 500 字的笔记。"
        else:
            number = user_text.split("：", 1)[1].strip()
            removed = number.isascii() and number.isdigit() and len(number) <= 15 and memory.forget(int(number))
            answer = "已移除这条笔记。" if removed else "未找到该编号。"
        yield "delta", {"text": answer}
        return
    memory.add("user", user_text)

    history = memory.recent(config.MAX_PAIRS_HISTORY)
    mood_value = mood.load(memory)
    hint = load_hint(memory)

    yield (
        "start",
        {
            "mood": round(mood_value, 1),
            "band": mood_word(mood_value),
            "status": status.status_line(mood_value, hint),
            "event": hint,
        },
    )

    # ★ 并行：她的回复 ‖ 自评你这句。自评不占额外时间。
    pending = asyncio.create_task(appraise.appraise(appraiser, user_text))
    payload = build_payload(
        history,
        last_seen=last_seen,
        mood_value=mood_value,
        hint=hint,
        allow_web=allow_web,
    )
    recalled = memory.recall(user_text)
    if recalled:
        payload.insert(-1, {"role": "user", "content": "以前保存的参考笔记：" + "\n".join(recalled)})
    parser = pause.PauseParser(config.PAUSE_SECONDS)

    try:
        async for piece in stream_chunks(model, payload):
            for kind, data in parser.feed(piece):
                yield (kind, data)
        for kind, data in parser.flush():
            yield (kind, data)

        event = await pending
    except StreamStalled as exc:
        # ★ 这一轮**作废**：不落库、不结算心情、不换底色 ——
        #   她没说完的话不该进记忆（否则她"记得"自己从没说过的话）。
        #   你说过的那句在上面已经落库了，所以下一轮她仍看得到你说了什么。
        # ⚠️ 纯 ASCII 前缀：本仓库在 GBK 重定向下会被 emoji 打死（2026-10-05 的坑）。
        print(f"[stalled] {exc}", file=sys.stderr)
        yield ("error", {"message": _stall_text(parser.reply)})
        return
    finally:
        # 客户端断开 → 生成器被 cancel → 顺手把还在跑的自评收掉，别留孤儿 task
        if not pending.done():
            pending.cancel()

    # 落库的是**不含标记**的全文（标记是给画面的指令，不是她说的话）
    memory.add("assistant", parser.reply)

    # ★ 结算这一轮 → 变成下一轮的底色（"滞后一轮"就发生在这里）
    mood_value = mood.step(mood_value, event)
    mood.save(memory, mood_value)
    save_hint(memory, event)

    yield (
        "mood",
        {
            "value": round(mood_value, 1),
            "band": mood_word(mood_value),
            "delta": config.MOOD_EVENT_DELTA.get(event, 0.0),
            "event": event,
        },
    )
    yield (
        "status",
        {
            "text": status.status_line(mood_value, event),
            "band": mood_word(mood_value),
            "event": event,
        },
    )
