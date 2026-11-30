"""mood.py 自测 —— 全程不碰 API、不碰真库。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_mood.py

（不是 pytest —— 本仓库没装 pytest。它就是普通脚本，全绿退出码 0。）
"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

_COMPANION = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_COMPANION))

import config  # noqa: E402
import mood  # noqa: E402
from memory import Memory  # noqa: E402

# 测试库放系统临时目录 —— 不往源码树里丢文件（跑挂了也不会留下脏 db）
DB = Path(tempfile.mkdtemp()) / "test_mood.db"

ok = 0
fail = 0


def check(label: str, got, want, tol: float = 1e-9) -> None:
    global ok, fail
    good = abs(got - want) <= tol if isinstance(want, (int, float)) else got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


print("── ① 回归：向基线（50）靠近 ──────────────────")
check("regress(80) → 75.5（走掉 15% 的差）", mood.regress(80.0), 80 + (50 - 80) * 0.15)
check("regress(20) → 24.5（往上回）", mood.regress(20.0), 20 + (50 - 20) * 0.15)
check("regress(50) → 50（基线不动）", mood.regress(50.0), 50.0)

print("\n── ② 事件：分数写死在 config，模型只分类 ──────")
check("warmth_received → +8", mood.apply_event(50.0, "warmth_received"), 58.0)
check("user_low → -3", mood.apply_event(50.0, "user_low"), 47.0)
check("mentioned_other → -10", mood.apply_event(50.0, "mentioned_other"), 40.0)
check("nothing → 不变", mood.apply_event(50.0, "nothing"), 50.0)

print("\n── ③ 兜底：未知事件 = nothing，不抛异常 ────────")
check("apply_event(50, '乱码') → 50", mood.apply_event(50.0, "乱码"), 50.0)
check("apply_event(50, '') → 50", mood.apply_event(50.0, ""), 50.0)
check("step(50, '乱码') → 50", mood.step(50.0, "乱码"), 50.0)

print("\n── ④ 夹取：不越界 ────────────────────────────")
check("apply_event(98, 'warmth_received') → 100", mood.apply_event(98.0, "warmth_received"), 100.0)
check("apply_event(3, 'mentioned_other') → 0", mood.apply_event(3.0, "mentioned_other"), 0.0)

print("\n── ⑤ step = 先回归、再叠加事件 ─────────────────")
check("step(80, 'nothing') → 75.5", mood.step(80.0, "nothing"), 75.5)

print("\n── ⑥ 持久化：存/读 roundtrip ──────────────────")
mem = Memory(db_path=DB)
check("空库 → 基线", mood.load(mem), 50.0)
mood.save(mem, 72.5)
check("save 后 load → 72.5", mood.load(mem), 72.5)

print("\n── ⑦ 跨会话衰减：4h 半衰期 ────────────────────")
check("decay_gap(90, 0h) → 90", mood.decay_gap(90.0, 0.0), 90.0)
check("decay_gap(90, 4h) → 70（差的一半）", mood.decay_gap(90.0, 4.0), 50 + 40 * 0.5)
check("decay_gap(90, 24h) → ≈50", mood.decay_gap(90.0, 24.0), 50 + 40 * 0.5**6, tol=1e-6)

print("\n── ⑧ start_of_session：读库 → 衰减 → absent ───")
# 场景：库里有 80，但上次更新在 8 小时前，且你 3 天没说话了
mem.set_state("mood", "80.00")
mem.set_state("mood_updated_at", (datetime.now() - timedelta(hours=8)).isoformat(timespec="seconds"))
mem.conn.execute(
    "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
    ("user", "hi", (datetime.now() - timedelta(days=3)).isoformat(timespec="seconds")),
)
mem.conn.commit()
start = mood.start_of_session(mem)
# 80 → 8h衰减 → 50+30*0.25=57.5 → absent -8 → 49.5
check("start_of_session（8h 空档 + 3 天没来）→ 49.5", start, 49.5, tol=0.01)
check("结果已写回库", mood.load(mem), 49.5, tol=0.01)
check("第二次开会话不再重复扣 absent", mood.start_of_session(mem), 49.5, tol=0.5)

mem.close()
DB.unlink()

print(f"\n{'=' * 40}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
