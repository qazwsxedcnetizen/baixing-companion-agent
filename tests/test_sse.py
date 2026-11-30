"""server.py 的 SSE 冒烟测试 —— **不碰 API、不起服务器**。

用 httpx 的 ASGITransport 直接在进程内打 app，喂**假模型**（吐带停顿标记的固定片段）
和**假自评**（固定返回 user_low）。所以这个测试是确定性的、免费的。

它守的是接线本身：事件顺序、以及**停顿标记不许泄漏进正文**。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_sse.py
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import httpx  # noqa: E402
from httpx_sse import aconnect_sse  # noqa: E402

import config  # noqa: E402
import server  # noqa: E402
from memory import Memory  # noqa: E402

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


# ★ 故意把「（停）」切成两块 —— 真实流式里标记常常被切在 chunk 中间
FAKE_CHUNKS: list[str] = ["嗯。", "（停", "）", "……累了就靠一会儿。"]


class FakeModel:
    async def astream(self, payload):
        for piece in FAKE_CHUNKS:
            yield SimpleNamespace(content=piece)


class FakeAppraiser:
    async def ainvoke(self, messages):
        return SimpleNamespace(content="user_low")


class Recorder:
    """只数自己被叫了几次 —— 用来分辨"这一轮到底用了哪个模型句柄"。"""

    def __init__(self) -> None:
        self.calls = 0

    async def astream(self, payload):
        self.calls += 1
        yield SimpleNamespace(content="好。")


async def say(client: httpx.AsyncClient, text: str) -> list[tuple[str, dict]]:
    """发一句话、把整条 SSE 流收干，返回 [(event, data), …]。"""
    events: list[tuple[str, dict]] = []
    async with aconnect_sse(client, "POST", "/api/chat", json={"message": text}) as es:
        async for sse in es.aiter_sse():
            events.append((sse.event, sse.json()))
    return events


async def run() -> None:
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "test_sse.db"
    memory = Memory(db_path=db)
    app = server.create_app(model=FakeModel(), appraiser=FakeAppraiser(), memory=memory)

    # ASGITransport 不会自动跑 lifespan —— 手动进一次（否则 app.state 是空的）
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # ── ① 开一场会话 ──────────────────────────────
            print("── ① POST /api/session/start ──────────────────")
            r = await client.post("/api/session/start")
            s = r.json()
            check("200", r.status_code, 200)
            check("首帧心情 = 基线 50", s["mood"], 50.0)
            check("首帧档位", s["band"], "平")
            check("还没有事件 → 字幕只说档位", s["status"], "心情：平")
            check("空库历史", s["history"], [])

            # ── ② 说一句话，收整条 SSE 流 ─────────────────
            print("\n── ② POST /api/chat（SSE）─────────────────────")
            events: list[tuple[str, dict]] = []
            async with aconnect_sse(
                client, "POST", "/api/chat", json={"message": "有点累"}
            ) as es:
                async for sse in es.aiter_sse():
                    events.append((sse.event, sse.json()))

            names = [n for n, _ in events]
            print("   事件序列：", names)
            check("以 start 开头", names[0], "start")
            check("以 done 收尾", names[-1], "done")
            check("有 pause", "pause" in names, True)
            check("有 mood", "mood" in names, True)
            check("有 status", "status" in names, True)
            check("没有 error", "error" not in names, True)

            deltas = "".join(d["text"] for n, d in events if n == "delta")
            print(f"   她的正文：{deltas!r}")
            check("★ 正文 = 拼接结果，标记已摘掉", deltas, "嗯。……累了就靠一会儿。")
            check("★ 正文里没有「（停）」", "（停" in deltas, False)
            check("★ 正文里没有任何括号标记", "）" in deltas, False)

            pauses = [d for n, d in events if n == "pause"]
            check("pause 档位", [p["kind"] for p in pauses], ["short"])
            check("pause 秒数来自 config", pauses[0]["seconds"], config.PAUSE_SECONDS["short"])

            mood_ev = [d for n, d in events if n == "mood"][0]
            check("★ 结算后心情 50-3 = 47", mood_ev["value"], 47.0)
            check("事件 = user_low", mood_ev["event"], "user_low")
            check("delta 字段", mood_ev["delta"], config.MOOD_EVENT_DELTA["user_low"])

            status_ev = [d for n, d in events if n == "status"][0]
            check("★ 字幕带起因", status_ev["text"], "心情：平 · 你说了句累")

            # ── ③ 落库的是"没有标记"的全文 ────────────────
            print("\n── ③ 落库 / 下一轮继承 ───────────────────────")
            stored = memory.recent(1)
            check("存了 2 条（你 + 她）", len(stored), 2)
            check("她那条没带标记", "（停" in stored[1]["content"], False)
            check("她那条内容对", stored[1]["content"], "嗯。……累了就靠一会儿。")
            check("hint 落库了（下一轮会「回过味来」）", memory.get_state("last_event"), "user_low")

            # ── ④ ★ 起因不能太旧（防止错误归因）──────────
            # 隔了好几天打开页面，还说"心情：平 · 你说了句累"就是错误归因 ——
            # 那会儿的余温早衰减回基线了。超过衰减半衰期就该把起因丢掉。
            print("\n── ④ 起因的新鲜度 ───────────────────────────")
            fresh = (await client.post("/api/session/start")).json()
            check("刚发生的起因 → 显示", fresh["status"], "心情：平 · 你说了句累")

            memory.set_state(
                "last_event_at",
                (datetime.now() - timedelta(hours=config.MOOD_GAP_HALFLIFE_HOURS + 1))
                .isoformat(timespec="seconds"),
            )
            stale = (await client.post("/api/session/start")).json()
            check("★ 隔太久的起因 → 丢掉（只说档位）", stale["status"], "心情：平")
            check("丢掉起因不影响心情值", stale["mood"], fresh["mood"])

            # ── ⑤ 昼夜选择（存在 state 表）──────────────────
            print("\n── ⑤ 昼夜主题 ───────────────────────────────")
            check("没选过 → 空串（前端跟随系统）", stale["theme"], "")
            saved = (await client.post("/api/theme", json={"theme": "dark"})).json()
            check("存得下", saved["theme"], "dark")
            again = (await client.post("/api/session/start")).json()
            check("★ 下次开页面记得", again["theme"], "dark")
            bad = (await client.post("/api/theme", json={"theme": "香蕉"})).json()
            check("乱值 → 退回 light", bad["theme"], "light")

            # ── ⑥ 联网开关（state 表 + 换模型句柄）──────────
            print("\n── ⑥ 联网开关 ───────────────────────────────")
            check("默认开（老库没记录）", stale["web"], True)
            off = (await client.post("/api/web", json={"enabled": False})).json()
            check("关得掉", off["web"], False)
            check(
                "★ 下次开页面记得是关着的",
                (await client.post("/api/session/start")).json()["web"],
                False,
            )

            # ★ 关掉时必须换成**没挂工具**的模型 —— 不是"发了 tool_call 再拒绝"
            bound, plain = Recorder(), Recorder()
            app.state.model = bound
            app.state.model_plain = plain
            await say(client, "关着网说一句")
            check("★ 关着 → 用没挂工具的模型", (plain.calls, bound.calls), (1, 0))

            await client.post("/api/web", json={"enabled": True})
            await say(client, "开着网说一句")
            check("★ 开着 → 用挂工具的模型", (plain.calls, bound.calls), (1, 1))

    memory.close()
    shutil.rmtree(tmp, ignore_errors=True)


print("═══ server.py SSE 冒烟（假模型，不碰 API）═══\n")
asyncio.run(run())
print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
