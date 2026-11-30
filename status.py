"""「一句话状态」—— 显示在页面上的中性字幕（v0.3）

★ 它**不是她的口吻**，是给你的**旁白**（2026-10-12 用户选定）。这样它能把
"心情可追溯"这条设计直接显示出来：

    氛围条 = **程度**（墨浓墨淡）｜字幕 = **起因**（这次心情是为哪句话动的）

数值仍然只在内部算、**不告诉模型**（见 prompt.mood_word 的注释）—— 但**该让你看见**。
这里也**不显示数字**：程度由氛围条表达，一个数字会毁掉水墨感。

表里写的是"**你说的话**"，不是"她的反应" —— 因为起因在你那边。
"""

from __future__ import annotations

import config
from prompt import mood_word

# 事件 → 起因。★ 描述的是**你说了什么**，不是她怎么想
_CAUSE: dict[str, str] = {
    "warmth_received": "刚被你记起",
    "user_low": "你说了句累",
    "mentioned_other": "你提到了别人",
    "brushed_off": "你有点敷衍",
    "nothing": "没什么事",
}

# 同 appraise.py / prompt.py 的做法：事件表必须和分数表**同步**。
# 谁加了新事件却忘了这里，import 就炸 —— 免得出现"分了类但没字幕"的静默缺口。
assert set(_CAUSE) == set(config.MOOD_EVENT_DELTA), (
    f"status._CAUSE 和 config.MOOD_EVENT_DELTA 不同步：{set(_CAUSE) ^ set(config.MOOD_EVENT_DELTA)}"
)


def status_line(mood_value: float, event: str | None = None) -> str:
    """`心情：{暖|平|低}` —— 有事件时再缀上起因。

    还没有过事件（开页面第一眼）就只说档位；未知事件也退化成只说档位。
    """
    band = mood_word(mood_value)
    cause = _CAUSE.get(event or "")
    return f"心情：{band} · {cause}" if cause else f"心情：{band}"
