"""白星的事件自评（v0.3）—— 把「你上一轮说的话」归类成一个事件。

★ 分工（这条决定了整个文件怎么写）：
    **模型只做「分类」，不做「打分」。** 它从固定枚举里选**一个**；
    分数（delta）写死在 `config.MOOD_EVENT_DELTA` 里 —— 可版本化、可 A/B、可回滚。

★★ 第一原则：**默认善意解读**。
    你的短句优先当「他今天不好」(`user_low`)，**不要**当「他在针对我」(`brushed_off`)。
    后者正是 v0.1「莫名其妙生气」的病根（见 persona.md 第 5 节第二组）。
    这条在下面既写进了 prompt，也写进了测试（唯一一条硬断言）。

⚠️ 兜底（**比准确率更重要**）：自评失败 / 超时 / 返回不合法 → **一律 `nothing`**。
    心情最多"没变化"，**绝不能让自评拖垮聊天**。

⭐ 为什么"反复敷衍"不用模型判：
    delta 是**逐轮累加**的 —— 一次敷衍 −4，三次就是 −12。
    **「反复」由状态机（mood.py）负责，不由分类器负责。** 所以这里只看单轮。
"""

from __future__ import annotations

import asyncio
from typing import Any

from langchain.chat_models import init_chat_model

import config

# 自评等多久算超时（单位：秒）。它和你"读她回复"是并行的，所以这个数不用太小。
APPRAISE_TIMEOUT: float = 8.0

# ── 事件表（描述给人/模型看，分数不在这里 —— 分数在 config）──────
_EVENTS: dict[str, str] = {
    "user_low": "他状态不好 —— 累、烦、低落、没睡好，或泄气的「还行吧」（★ 要**有证据**，见规则 1）",
    "brushed_off": "他**明显在打发你**（★ 门槛极高，见规则 2）",
    "mentioned_other": "他提到别的女生，或别的让他分心、比你重要的人",
    "warmth_received": "他**主动为你做 / 记得你** —— 提起你说过的话、替你着想、夸得具体",
    "nothing": "以上都不是（闲聊、问事、平平常常的话）",
}

# ★ 单一事实来源守卫：事件名必须和 config 的分数表**完全一致**。
#   谁改了 config.MOOD_EVENT_DELTA 却忘了这里（或反过来），下面这行会当场炸掉。
#   —— 不然就会出现"分了类但没分数"或"有分数但没人分"的静默错位。
assert set(_EVENTS) == set(config.MOOD_EVENT_DELTA), (
    "appraise._EVENTS 和 config.MOOD_EVENT_DELTA 不同步："
    f"{set(_EVENTS) ^ set(config.MOOD_EVENT_DELTA)}"
)

_SYSTEM_TEMPLATE: str = """\
你在读一段对话里**用户刚说的那句话**，把它归到下面**唯一一个**类别。

{events}

规则（★ 按顺序，第一条最重要）：

1. **默认善意解读 =「拿不准就不读」，不是「读成他不好」。**
   遇到短句 / 含糊的话，先问一句：**这句话里有没有"他不好"的 证据？**
   - **有**（累、烦、低落、没睡好、泄气的「还行吧」）→ `user_low`
   - **没有**（「嗯」「哦」「不知道」这类**不带信息的应答**）→ `nothing`
   ★ 无论如何**绝不**判 `brushed_off`（他在针对你）—— 那才是要防的那个错。
2. `brushed_off` 门槛极高：只有**明显在赶你走**才算（例如你问了好几句，他回「别问了」）。
   **拿不准就不要选它。**
3. **他问你**（哪怕是问你的事、你的画）→ 一般算 `nothing`。
   `warmth_received` 要的是他**记得 / 主动给**，不是他发问。
4. 只输出**类别名本身**：一个词，不要标点、不要解释、不要引号、不要换行。

例子（★ 看前四条：「还行吧」**有证据** → user_low；
        「嗯」「哦」「不知道」只是**不带信息的应答** → nothing）：
用户：「还行吧」→ user_low
用户：「嗯」→ nothing
用户：「哦」→ nothing
用户：「不知道」→ nothing
用户：「有点累」→ user_low
用户：「我认识了个新同事，挺聊得来」→ mentioned_other
用户：「我还记得你说过那幅荷花」→ warmth_received
用户：「你今天画的什么」→ nothing
用户：「明天要下雨吗」→ nothing
"""

_SYSTEM: str = _SYSTEM_TEMPLATE.format(
    events="\n".join(f"- `{name}`：{desc}" for name, desc in _EVENTS.items())
)


def build_appraiser(temperature: float = 0.0) -> Any:
    """建一个「只做分类」的模型实例。

    ⚠️ 和 chat.py 那个是**两个独立实例**（那边要流式、有温度；这边 temperature=0 少抽风）。
       4 行重复，换"自评的全部配置只在本文件里" —— 值的。
    """
    return init_chat_model(
        model=config.MODEL_NAME,
        model_provider="openai",
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.DEEPSEEK_BASE_URL,
        temperature=temperature,
    )


def parse_event(text: str) -> str:
    """把模型返回的自由文本抠成一个合法事件名。**抠不出 → `nothing`**。

    模型大概率会老老实实只回一个词；但也可能回「类别：user_low。」这种。
    这里做两层容错：先精确匹配，再在文本里找子串。
    """
    cleaned = (text or "").strip().lower().strip("。.，,「」\"'` \n")
    if cleaned in _EVENTS:
        return cleaned
    for name in _EVENTS:  # 兜底：模型多说了一句话，也把它捞出来
        if name in cleaned:
            return name
    return "nothing"


def _user_block(user_msg: str, her_reply: str | None) -> str:
    """要说清「分类对象是他那句」，别让模型跑去评她自己的回复。"""
    block = f"要分类的是【用户】说的这句话：\n「{user_msg}」"
    if her_reply:
        block += f"\n\n（背景：她上一轮回的是「{her_reply}」—— 只作参考，不要分类它）"
    return block


async def appraise(
    model: Any,
    user_msg: str,
    her_reply: str | None = None,
    timeout: float = APPRAISE_TIMEOUT,
) -> str:
    """给「你说的那句话」分类，返回事件名。

    ★ **这个函数永不抛异常** —— 失败 / 超时 / 返回不合法，一律返回 `"nothing"`。
      调用方（chat.py）可以当它一定成功：心情最多不变化，聊天绝不会因为它挂掉。
    """
    try:
        resp = await asyncio.wait_for(
            model.ainvoke(
                [
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user", "content": _user_block(user_msg, her_reply)},
                ]
            ),
            timeout=timeout,
        )
    except Exception:  # noqa: BLE001 —— ★ 兜底就是要吃掉**所有**异常（含超时）
        return "nothing"
    return parse_event(str(resp.content))
