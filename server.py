"""本地多模态对话与记忆管理系统 —— 网页版后端（FastAPI + SSE）

`chat.py` 是命令行版，这里是网页版 —— **回合逻辑完全共用 `turn.py`**。
本文件只做三件事：把回合事件包成 SSE 帧、托管那个无构建单页、管会话级的状态。

端点：

    POST /api/session/start   页面加载时调一次 —— 冻结"上次说话" + 跑会话起始衰减，返回首帧状态
    POST /api/chat            发一句话，返回一条 SSE 流
                              start → (delta|pause)* → mood → status → done
    GET  /                    那个单页

★ 为什么"开始会话"是 POST 而不是 GET：它**有副作用**（`mood.start_of_session` 会写库、
  并冻结 `last_seen`）。GET 不该有副作用。

★ 为什么冻结 `last_seen` 放在**页面加载**而不是服务器启动：`last_seen` 的语义是
  "**这次会话之前**你多久没来"。服务器可能连开几天，只在启动时取一次的话，
  空档数会一直停在上次重启的时刻。

启动：`python -u run.py` → <http://127.0.0.1:8001>
"""

from __future__ import annotations

import asyncio
import logging
from time import perf_counter
from uuid import uuid4
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain.chat_models import init_chat_model
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

import appraise
import asr
import config
import mood
import status
import tools as companion_tools
import turn
import voice
from memory import Memory
from prompt import gap_text, mood_word, weather_kind, weather_text


class ChatRequest(BaseModel):
    """POST /api/chat 的请求体。"""

    message: str


class ThemeRequest(BaseModel):
    """POST /api/theme 的请求体。"""

    theme: str


class WebRequest(BaseModel):
    """POST /api/web 的请求体。"""

    enabled: bool


class VoiceRequest(BaseModel):
    """POST /api/voice 的请求体。"""

    enabled: bool


class TtsRequest(BaseModel):
    """POST /api/tts 的请求体（一句话）。"""

    text: str


_THEME_KEY: str = "theme"
_THEMES: tuple[str, ...] = ("dark", "light")
# 联网开关同样存 state 表：`"1"` 开 / `"0"` 关；没有这条记录 = 开（老用户不受影响）
_WEB_KEY: str = "web"
# 说话开关（TTS）同理：默认开
_VOICE_KEY: str = "voice"


def _web_enabled(memory: Memory) -> bool:
    return (memory.get_state(_WEB_KEY) or "1") != "0"


def _voice_enabled(memory: Memory) -> bool:
    return (memory.get_state(_VOICE_KEY) or "1") != "0"


class EventStream:
    """SSE 帧工厂：自增 id（前端能发现丢帧）+ retry。

    用**原生 `event:` 字段**分发（而不是把类型塞进 data）—— 前端就能按事件名分支，
    不必自己解一层。
    """

    def __init__(self) -> None:
        self._seq = 0

    def make(self, event: str, data: dict | None = None) -> ServerSentEvent:
        self._seq += 1
        return ServerSentEvent(
            event=event,
            data=json.dumps(data if data is not None else {}, ensure_ascii=False),
            id=str(self._seq),
            retry=3000,
        )


def create_app(
    model: Any = None,
    appraiser: Any = None,
    memory: Memory | None = None,
) -> FastAPI:
    """★ 三个依赖都可注入 —— 测试能把真模型整只换掉（见 `tests/test_sse.py`）。"""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if model is None:  # 注入假模型时不必有 key（测试用）
            config.assert_ready()
        # ★ 两份模型句柄：挂了工具的 / 没挂的。联网开关关掉时用没挂的 ——
        #   模型**根本发不出 tool_call**，比"发了再拒绝"干净。
        #   测试注入的假模型就一份，两边都指向它。
        if model is None:
            plain = init_chat_model(
                model=config.MODEL_NAME,
                model_provider="openai",
                api_key=config.DEEPSEEK_API_KEY,
                base_url=config.DEEPSEEK_BASE_URL,
            )
            app.state.model = companion_tools.bind_tools(plain)
            app.state.model_plain = plain
        else:
            app.state.model = model
            app.state.model_plain = model
        app.state.appraiser = appraiser or appraise.build_appraiser()
        app.state.memory = memory or Memory()
        app.state.last_seen = None  # 由 /api/session/start 冻结
        app.state.chat_lock = asyncio.Lock()
        try:
            yield
        finally:
            if memory is None:
                app.state.memory.close()

    app = FastAPI(title="本地多模态对话与记忆管理系统", lifespan=lifespan)

    @app.post("/api/session/start")
    async def session_start(request: Request) -> dict:
        """页面加载调一次。返回首帧状态 + 历史（打开就"她记得"）。"""
        mem: Memory = request.app.state.memory
        now = datetime.now()
        # 语音输入就绪吗？前端拿它决定麦克风按钮是能按还是灰的。
        # ★ 只查依赖和设备，**不加载模型** —— 打开页面不该触发几百 MB 的下载。
        asr_ok, asr_why = asr.available()
        # 冻结「这次会话之前你多久没来」；再跑会话起始衰减（含"你很久没来"，内部已去重）
        last_seen = mem.last_spoke_at()
        request.app.state.last_seen = last_seen
        mood_value = mood.start_of_session(mem)

        # ★ **起因不能太旧**：隔了好几天打开页面，还说"心情：平 · 你说了句累"就是错误归因 ——
        #   那会儿的余温早就衰减回基线了，此刻的「平」是**衰减**的结果，不是那句话的结果。
        #   超过衰减半衰期就把起因丢掉，只说档位。
        hint = turn.load_hint(mem)
        age = turn.hint_age_hours(mem)
        if age is None or age > config.MOOD_GAP_HALFLIFE_HOURS:
            hint = None

        return {
            "mood": round(mood_value, 1),
            "band": mood_word(mood_value),
            "status": status.status_line(mood_value, hint),
            "event": hint,
            "last_seen": gap_text(last_seen, now),
            # 前端要按天分组 -> 用带时间的那份（喂模型的那份保持干净）
            "history": mem.recent_with_time(config.MAX_PAIRS_HISTORY),
            # 关系轴（慢变量）—— 给界面右上角那栏用，v0.3 固定「暧昧」
            "relation": config.RELATION,
            # 你手动选过的昼夜；没选过 → 空串，前端就跟随系统
            "theme": mem.get_state(_THEME_KEY) or "",
            # 联网开关（默认开）
            "web": _web_enabled(mem),
            # 说话开关（默认开）
            "voice": _voice_enabled(mem),
            # 语音输入（麦克风）就绪情况 —— 不可用时按钮置灰，原因写 title
            "asr": {"ok": asr_ok, "why": asr_why},
            # 绍兴的天气 —— 前端拿它当**背景**（下雨就真下）。和她嘴里说的是同一份来源
            "weather": {"kind": weather_kind(now), "text": weather_text(now)},
        }

    @app.post("/api/theme")
    async def set_theme(payload: ThemeRequest, request: Request) -> dict:
        """记住昼夜选择。

        存进 `memory.db` 的 `state` 表 —— 和心情同一张（那张表本来就是通用 key-value）。
        比 localStorage 可靠：pywebview 的窗口未必留得住浏览器存储。
        """
        mode = payload.theme if payload.theme in _THEMES else "light"
        request.app.state.memory.set_state(_THEME_KEY, mode)
        return {"theme": mode}

    @app.post("/api/web")
    async def set_web(payload: WebRequest, request: Request) -> dict:
        """记住「让不让她联网」。下一句话就生效（每轮读一次）。"""
        request.app.state.memory.set_state(_WEB_KEY, "1" if payload.enabled else "0")
        return {"web": payload.enabled}

    @app.post("/api/voice")
    async def set_voice(payload: VoiceRequest, request: Request) -> dict:
        """记住「让不让她出声」。前端下一句自己就不来要音频了（后端不必读它）。"""
        request.app.state.memory.set_state(_VOICE_KEY, "1" if payload.enabled else "0")
        return {"voice": payload.enabled}

    @app.post("/api/tts")
    async def tts(payload: TtsRequest) -> Response:
        """一句话 → mp3 流（`audio/mpeg`）。

        ★ 为什么是 POST 而不是 GET：一句话几十个字，塞进 URL 既难看又可能超长。
        ★ 失败策略：**头已经发出去了就没法改状态码** —— 只能记日志、让流自然结束，
          前端那边表现为"这段没声"。宁可没声，也不能让她的字卡住。
        """
        text = payload.text.strip()
        if not text:
            return Response(status_code=204)

        async def audio() -> AsyncIterator[bytes]:
            try:
                async for piece in voice.synthesize(text):
                    yield piece
            except Exception as exc:  # noqa: BLE001 —— 合成失败不该影响聊天
                voice.log_failure(exc)

        return StreamingResponse(audio(), media_type="audio/mpeg")

    @app.post("/api/asr/begin")
    async def asr_begin() -> dict:
        """按下说话：开始录音。

        ★ 录音在服务端（sounddevice），不在浏览器 —— 见 asr.py 头注释。
        ★ 依赖缺失 / 没麦克风 → 503 + 人话原因；**聊天不受影响**。
        """
        ok, why = asr.available()
        if not ok:
            raise HTTPException(status_code=503, detail=why)
        try:
            await asyncio.to_thread(asr.begin)
        except Exception as exc:  # noqa: BLE001 —— 设备被占 / 被拔掉
            raise HTTPException(status_code=503, detail="麦克风不可用") from exc
        return {"ok": True}

    @app.post("/api/asr/end")
    async def asr_end() -> dict:
        """松开：停流并转写。

        ★ **必须 to_thread**：模型推理是同步阻塞的（CPU 跑几百毫秒到几秒），
          直接写在 async 路由里会把整个事件循环卡住 —— 连她正在说的话都会跟着卡。
        """
        try:
            text = await asyncio.to_thread(asr.end)
        except Exception as exc:  # noqa: BLE001 —— 模型下载失败 / 音频异常
            raise HTTPException(status_code=503, detail="语音转写暂时不可用") from exc
        return {"text": text}

    @app.post("/api/chat")
    async def chat(payload: ChatRequest, request: Request) -> EventSourceResponse:
        # 用 EventSourceResponse（而不是手拼流）的关键收益：**客户端断开时会 cancel 这个生成器**，
        # 于是 turn.run_turn 的 finally 能把并行的自评 task 收掉，不留孤儿。
        return EventSourceResponse(_stream(request, payload.message.strip()), ping=15)

    async def _stream(request: Request, text: str) -> AsyncIterator[ServerSentEvent]:
        stream = EventStream()
        if not text:
            yield stream.make("done", {})
            return
        mem: Memory = request.app.state.memory
        web_on = _web_enabled(mem)
        started = perf_counter()
        first = None
        status = "cancelled"
        try:
            async with request.app.state.chat_lock:
                async for kind, data in turn.run_turn(
                    request.app.state.model if web_on else request.app.state.model_plain,
                    request.app.state.appraiser,
                    mem,
                    request.app.state.last_seen,
                    text,
                    allow_web=web_on,
                ):
                    if kind == "delta" and first is None and data.get("text", "").strip():
                        first = perf_counter()
                    if kind == "error":
                        status = "error"
                    yield stream.make(kind, data)
                if status != "error":
                    status = "complete"
        except asyncio.CancelledError:
            raise  # 客户端断开 —— 收拾现场的事交给 turn.run_turn 的 finally
        except Exception as exc:  # noqa: BLE001 —— 兜底：绝不让前端拿到一条断掉的流
            status = 'error'
            ref = uuid4().hex
            logging.getLogger(__name__).error("chat failed ref=%s type=%s", ref, type(exc).__name__)
            yield stream.make(
                "error", {"message": "对话暂时不可用，请稍后重试。", "request_id": ref}
            )
        finally:
            logging.getLogger(__name__).info(
                "chat status=%s ttft_ms=%s total_ms=%.1f", status,
                "-" if first is None else round(1000 * (first - started), 1),
                1000 * (perf_counter() - started),
            )
        yield stream.make("done", {})

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        """前端单页。"""
        return FileResponse(desktop / "index.html")

    desktop = config.STATIC_DIR.parent / "desktop"
    app.mount("/stage", StaticFiles(directory=desktop / "stage"), name="stage")
    config.STATIC_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
    return app


app = create_app()
