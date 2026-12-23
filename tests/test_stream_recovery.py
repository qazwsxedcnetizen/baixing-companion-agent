"""Concurrent requests share a profile. A broken turn must release the lock."""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from httpx_sse import aconnect_sse
from memory import Memory
from server import create_app


class Fault:
    def __init__(self):
        self.active = self.peak = self.calls = 0

    async def ainvoke(self, messages):
        return SimpleNamespace(content="user_low")

    async def astream(self, messages):
        self.calls += 1
        self.active += 1
        self.peak = max(self.active, self.peak)
        try:
            await asyncio.sleep(.005)
            yield SimpleNamespace(content="第一段")
            if self.calls == 1:
                raise RuntimeError("private-upstream-error")
            yield SimpleNamespace(content="第二段")
        finally:
            self.active -= 1


async def check(mem):
    model = Fault()
    app = create_app(model=model, appraiser=model, memory=mem)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            async def send(i):
                async with aconnect_sse(client, "POST", "/api/chat", json={"message": f"问题{i}"}) as stream:
                    events = [(s.event, s.data) async for s in stream.aiter_sse()]
                assert events[-1][0] == "done" and "private-upstream-error" not in str(events)
                return any(k == "error" for k, _ in events)

            failed = await asyncio.wait_for(asyncio.gather(*(send(i) for i in range(10))), 15)
            assert sum(failed) == 1 and model.peak == 1 and model.active == 0
            history = mem.recent(20)
            # Preserve the user's failed request, never the partial assistant reply.
            users = [m["content"] for m in history if m["role"] == "user"]
            assert len(history) == 19 and sorted(users) == [f"问题{i}" for i in range(10)]
            pairs = [(history[i-1]["content"], m["content"]) for i, m in enumerate(history)
                     if m["role"] == "assistant"]
            assert len(pairs) == 9 and set(pairs) == {
                (f"问题{i}", "第一段第二段") for i, error in enumerate(failed) if not error}
            print("PASS: 10 requests, 1 partial failure, 9 complete turns, no dirty history")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        memory = Memory(db_path=Path(folder) / "test.db")
        try:
            asyncio.run(check(memory))
        finally:
            memory.close()
