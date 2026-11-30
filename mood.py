"""白星的心情状态（快变量）—— 数值 + 回归衰减 + 持久化。

三条铁律，一条都不能少（见 persona.md 第 3.2 节）：
  ① **不是随机数** —— 每个增减都可追溯到一次事件（事件表在 config.MOOD_EVENT_DELTA）
  ② **有惯性 + 会衰减** —— 不因一句话翻转，也不会永远停在低点
  ③ **绝不改变「话长」** —— 数值只喂给 prompt 的「表现映射」，
     改的是**停顿密度 / 收回快慢 / 分享意愿 / 试探怯度**

分工（很重要）：
  - **模型只做「分类」** —— 从固定事件枚举里选一个（见 appraise.py），**不做打分**
  - **分数写死在这里**（config.MOOD_EVENT_DELTA）—— 可版本化、可 A/B、可回滚

数值 ∈ [MOOD_MIN, MOOD_MAX]，基线 MOOD_BASELINE（50）。
**绝不把具体分数告诉模型** —— 它只看得到「暖 / 平 / 低」这段描述（prompt.py._mood_text）。

持久化：复用 memory.db 里的 state 表（mood.py 只依赖 Memory 的两个读写方法）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import config
from memory import Memory

_MOOD_KEY: str = "mood"
_MOOD_TS_KEY: str = "mood_updated_at"  # 上次更新心情的时刻，跨会话衰减要用
_ABSENT_SEEN_KEY: str = "mood_absent_seen_at"  # 已经结算过的那次「你很久没来」


# ── 纯计算（不碰数据库，好测）────────────────────────


def clamp(mood: float) -> float:
    """把心情夹在 [MOOD_MIN, MOOD_MAX] 里。"""
    return max(config.MOOD_MIN, min(config.MOOD_MAX, mood))


def regress(mood: float, ticks: float = 1.0) -> float:
    """向基线回归（惯性 + 衰减）。`ticks` 允许小数 —— 时间衰减会用得上。

    每 tick 走掉与基线之差的 MOOD_REGRESSION（默认 15%）。
    """
    factor = (1.0 - config.MOOD_REGRESSION) ** ticks
    return clamp(config.MOOD_BASELINE + (mood - config.MOOD_BASELINE) * factor)


def decay_gap(mood: float, hours: float) -> float:
    """跨会话的时间衰减：离开越久，越回归基线（半衰期 MOOD_GAP_HALFLIFE_HOURS）。

    和 regress 是同一个机制，只是"位移"换成了小时数 —— 因为离开的那段时间
    她并没有"什么都没发生"，而是**慢慢平复**。
    """
    if hours <= 0:
        return clamp(mood)
    factor = 0.5 ** (hours / config.MOOD_GAP_HALFLIFE_HOURS)
    return clamp(config.MOOD_BASELINE + (mood - config.MOOD_BASELINE) * factor)


def apply_event(mood: float, event: str) -> float:
    """按事件表增减。

    ★ **未知事件按 nothing 处理**（delta = 0），绝不抛异常 ——
    自评返回垃圾值时，心情最多"没变化"，绝不能让聊天挂掉（兜底原则）。
    """
    return clamp(mood + config.MOOD_EVENT_DELTA.get(event, 0.0))


def step(mood: float, event: str) -> float:
    """推进一轮：**先向基线回归，再叠加事件**。这是 chat.py 每轮调用的入口。"""
    return apply_event(regress(mood), event)


# ── 持久化（读写 memory.db 的 state 表）────────────────


def load(memory: Memory) -> float:
    """读出库里的心情；没有（或读不出）则返回基线。"""
    raw = memory.get_state(_MOOD_KEY)
    if raw is None:
        return config.MOOD_BASELINE
    try:
        return clamp(float(raw))
    except ValueError:
        return config.MOOD_BASELINE


def save(memory: Memory, mood: float, now: datetime | None = None) -> None:
    """写回库，并记下写入时刻（供下一次跨会话衰减用）。"""
    memory.set_state(_MOOD_KEY, f"{clamp(mood):.2f}")
    memory.set_state(_MOOD_TS_KEY, (now or datetime.now()).isoformat(timespec="seconds"))


def start_of_session(memory: Memory, now: datetime | None = None) -> float:
    """会话开始时的实际心情 —— 三步，只跑一次：

      ① 读库里的值（没有 → 基线）
      ② 按「上次更新到现在」的空档向基线衰减（decay_gap）
      ③ 「你很久没来」→ 一次性压低（absent，★ 走规则不走自评）

    结果会**写回库** —— 否则下次开会话会把第 ③ 步重复应用一遍。
    """
    now = now or datetime.now()
    mood = load(memory)

    ts = memory.get_state(_MOOD_TS_KEY)
    if ts:
        try:
            hours = (now - datetime.fromisoformat(ts)).total_seconds() / 3600.0
            mood = decay_gap(mood, hours)
        except ValueError:
            pass  # 时间戳坏了就当没存过，不影响聊天

    # ③ 你很久没来（走规则，不走自评）
    # ⚠️ 去重：同一次「缺席」只结算一次。否则"开了应用没说话又关掉"会重复扣分。
    last_seen = memory.last_spoke_at()
    if last_seen is not None and (now - last_seen) >= timedelta(hours=config.MOOD_ABSENT_HOURS):
        stamp = last_seen.isoformat(timespec="seconds")
        if memory.get_state(_ABSENT_SEEN_KEY) != stamp:
            mood = clamp(mood + config.MOOD_ABSENT_DELTA)
            memory.set_state(_ABSENT_SEEN_KEY, stamp)

    save(memory, mood, now=now)
    return mood
