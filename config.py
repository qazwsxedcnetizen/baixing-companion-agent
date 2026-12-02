"""统一配置 —— 整个 companion 项目只有这一处负责找 .env 和读环境变量。

设计意图：路径问题只在一个文件里解决，不散落到每个脚本。
以后要独立，就在 companion/ 下建个 .env，代码一行都不用改。
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

_COMPANION_DIR: Path = Path(__file__).resolve().parent
_PROJECT_ROOT: Path = _COMPANION_DIR.parent

# 按顺序找 .env：先找 companion 自己的，找不到再往上找 chapter1 的
ENV_CANDIDATES: tuple[Path, ...] = (
    _COMPANION_DIR / ".env",  # companion/.env（以后想独立时用）
    _PROJECT_ROOT / "chapter1" / ".env",  # 复用 chapter1 那把 key
)


def _load_env() -> Path | None:
    """加载所有存在的 .env，返回最后加载的那个；一个都没有则返回 None。

    ★ 为什么不是「找到第一个就停」：用户可能把某个新 key 单独放进
      `companion/.env`，而 `DEEPSEEK_API_KEY` 还留在 `chapter1/.env`。
      从远到近加载（chapter1 → companion），后加载的覆盖前面的，
      这样 companion 可以只写自己新增的 key，不必复制整份。
    """
    loaded: Path | None = None
    for candidate in reversed(ENV_CANDIDATES):
        if candidate.is_file():
            load_dotenv(candidate, override=True)
            loaded = candidate
    return loaded


ENV_FILE: Path | None = _load_env()

# ── 模型 ──────────────────────────────────────────────
DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
MODEL_NAME: str = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")

# ── 人设文件（每轮都注入 context）─────────────────────
PERSONA_FILE: Path = _COMPANION_DIR / "persona.md"  # 她是谁
LIFE_FILE: Path = _COMPANION_DIR / "life.md"  # 她自己的生活
USER_FILE: Path = _COMPANION_DIR / "user.md"  # 她知道的关于你的事

# ── 评估集（**不注入**，只给 eval_golden.py 跑批用）────
GOLDEN_FILE: Path = _COMPANION_DIR / "golden_set.yaml"  # 黄金对话集

# ── 记忆库（不入库，见 .gitignore）─────────────────────
MEMORY_DB: Path = Path(os.getenv("BAIXING_MEMORY_DB", str(_COMPANION_DIR / "memory.db")))

# ── 关系轴（慢变量）──────────────────────────────────
# 她「能」露出多少的**上限**。四档：初识 / 熟悉 / 暧昧 / 确定。规则见 persona.md 第 3.1 节。
# ⚠️ v0.3 固定「暧昧」；真正推进（→确定）留到 v0.5（有长期记忆当燃料之后）。
RELATION: str = "暧昧"

# ── 心情轴（快变量）──────────────────────────────────
# 她「今天」露出多少的**底色**。数值 ∈ [MOOD_MIN, MOOD_MAX]，基线 50。
# 由**对话产物**驱动（规则 + 模型自评），有惯性、会衰减 —— 规则见 persona.md 第 3.2 节。
# ★ 铁律：绝不随机数；绝不改变「话长」（只改停顿密度 / 收回快慢 / 分享意愿 / 试探怯度）。
MOOD_BASELINE: float = 50.0
MOOD_MIN: float = 0.0
MOOD_MAX: float = 100.0
MOOD_REGRESSION: float = 0.15  # 每轮向基线回归的比例（惯性 + 衰减）

# 心情 → 表现描述的分界（见 persona.md 3.2「表现映射」）
MOOD_HIGH: float = 65.0  # ≥ 此值 → 「暖」
MOOD_LOW: float = 35.0   # ≤ 此值 → 「低」

# 跨会话的时间衰减（见 mood.py.decay_gap）——
# 离开越久，心情越回归基线；半衰期 4h（8h → 只剩 25%，一天后基本归零）。
# 没有它，「上次心情很糟 → 一周后回来还很糟」——违反「会衰减」这条铁律。
MOOD_GAP_HALFLIFE_HOURS: float = 4.0

# 「你多久没来」→ 一次性压低。★ **走规则，不走自评**（复用已有的 last_seen）。
# ★ 是「空落」，**不是「生气」**（见 persona.md 3.2）——所以它会随聊天被回归慢慢拉回来。
MOOD_ABSENT_HOURS: float = 24.0  # 空档超过这个时长才算「你很久没来」
MOOD_ABSENT_DELTA: float = -8.0

# 事件 → 心情增减。★ **分数写死在这里**（模型只做分类，不做打分）—— 可版本化 / 可 A/B。
# 「你多久没来」(`absent`) 走规则、不进本表（见 mood.py）。
MOOD_EVENT_DELTA: dict[str, float] = {
    "user_low": -3.0,          # ★ 你状态不好（**关心信号**）：她心里也沉一下，但很轻
                               #    —— 设计上主要效果不是数值，是「收住自己、看着你」（见 persona.md 3.2 ★）
                               #    ⚠️ 2026-10-12 发现：**这条"主要效果"目前传不到模型** ——
                               #       −3 之后心情还在「平」档，prompt 只输出「心情：平 —— 正常」。
                               #       根因是「滞后一轮 + 慢衰减」——待接线时给 prompt 传一次性"本轮事件"。
    "brushed_off": -4.0,       # 你敷衍 —— ★ **已降权**（原 -12）：只在明确、反复敷衍时才触发
    "mentioned_other": -10.0,  # 你提到别人 → 安静一下（「……哦。」）
    "warmth_received": 8.0,    # 你认真待她 → 收得慢一点
    "nothing": 0.0,            # 无事发生 → 回归基线
}
# ★ 数值为 v0.3 初版，待实测调。
# ★★ 第一原则：**默认善意解读 =「拿不准就不读」** ——
#    短句 / 含糊的，先问「**有没有**他状态不好的**证据**」：
#      有（累 / 烦 / 泄气的「还行吧」）→ `user_low`；没有（「嗯」「哦」「不知道」）→ `nothing`。
#    ❌ **不要默认判 `user_low`** —— 那也是"猜"，且会跟寡言用户形成低气压死循环。
#    ❌ 更**不要判 `brushed_off`**（「他在针对我」）—— 正是 v0.1「莫名其妙生气」的病根
#       （见 persona.md 第 5 节第二组：「不把对方的话当把柄」）。
#    （2026-10-12 修正：原文是「短句优先当 user_low」，实测「嗯 / 哦 / 不知道」三个**同类**输入
#      给了**三种**答案、跨两轮还不稳定 —— 规则与例子自相矛盾，故改成"要有证据"。）

# ── 联网搜索（DeepSeek 自带的 Search API）───────────────
# ★ **不需要另办一家 key**：走 `{DEEPSEEK_BASE_URL}/tools/search`，
#   用同一把 DEEPSEEK_API_KEY，Bearer 鉴权（官方文档 /zh-cn/guides/search）。
# ★ 按「成功请求」计费：每 1000 次 5 元；无结果 / 失败 / 超时不计费。
#   因此 count 调大不涨价 —— 但喂给模型的字数是实打实的，别贪多。
# ★ 没有 key 也不影响聊天：工具会回一句「查不了」，她照常说话。
SEARCH_COUNT: int = 5             # 每次最多喂给模型几条结果（1~50）
SEARCH_TIMEOUT: float = 8.0       # 搜索请求本身的超时
TOOL_TIMEOUT: float = 12.0        # 一个工具调用的总超时（含网络 + 解析）
TOOL_MAX_ROUNDS: int = 3          # 最多「查 → 答」几轮，防止模型来回查个不停

# ── 说话（TTS，edge-tts）────────────────────────────────
# ★ 为什么是 edge-tts：**免费、不吃显卡、能流式**（第一块 0.7KB 就出声，不用等整句合成完）。
#   本机虽然有 RTX 3050，但只有 4GB 显存 —— GPT-SoVITS 那类克隆音色跑推理勉强、微调别想，
#   等她真的"声音不对"再上，见 LONG_TERM「白星的技术定论」。
# ★ 音色只改这里一行；`edge-tts --list-voices` 能列出所有中文女声。
#   ★★ 2026-10-26 用户逐档试听后**定的就是这两个值**，别再自己改：
#   晓伊（XiaoyiNeural）+ 语速 -12%。他的原话：「这个 12 的刚好」。
#   为什么不选晓晓：听感偏播报腔；晓伊更年轻、更轻。
#   为什么是 -12%：0%→-10% 之间人耳几乎分不出（差 4%），-12% 才听得出"换了节奏"，
#   再往 -20% 就迟钝了。★ 语速参数**真的生效**，但要用 mp3 帧数算时长验证，别靠耳朵。
TTS_VOICE: str = "zh-CN-XiaoyiNeural"
TTS_RATE: str = "-12%"            # 语速：慢一档（她不是播报员）—— 这是试听后定的，别改
TTS_MAX_CHARS: int = 200          # 单次合成的字数上限（前端按句切，正常只有几十字）
TTS_TIMEOUT: float = 10.0         # 一次合成最多等多久
# 缓存的句子上限：像「……嗯。」这种短句会反复出现，合成一次就够了。
# ★ 只缓存**很短的**句子 —— 长句几乎不重复，存着纯占内存。
TTS_CACHE_MAX: int = 120

# ── 语音输入（ASR，faster-whisper + sounddevice）─────────
# ★ 为什么是本地：不用另办 key、不联网、录音不出这台机器（用户明确反对多办账号）。
# ★ 模型放 D 盘：C 盘只剩约 8GB，small 模型约 480MB，不能塞进系统盘。
# ★ 两个依赖都是**懒加载**（见 asr.py）—— 没装也能启动，只是麦克风按钮置灰。
ASR_MODEL: str = os.getenv("ASR_MODEL", "small")  # 中文准确率明显好于 base；嫌慢可改 base
ASR_MODEL_DIR: Path = Path(os.getenv("ASR_MODEL_DIR", str(_COMPANION_DIR / "models" / "whisper")))
ASR_SAMPLE_RATE: int = 16000   # whisper 要 16k 单声道
ASR_MAX_SECONDS: float = 30.0  # 按住不放的保护：超过这个长度只转前 30 秒
ASR_LANGUAGE: str = "zh"

# ── 对话参数 ───────────────────────────────────────────
MAX_PAIRS_HISTORY: int = 25  # 每次发给模型的最近轮数（2026-10-10：10 → 25，陪聊场景 10 太少）
EXIT_WORD: str = "quit"

# 开发用：设 MOOD_DEBUG=1 时，每轮在她的话后面多打一行「事件 / 心情」——
# 用来肉眼验证状态机在转。平时关着，不打扰聊天。
DEBUG_STATE: bool = os.getenv("MOOD_DEBUG", "") == "1"

# ── 前端（v0.3：聊天页 + 氛围条 + 一句话状态）──────────
STATIC_DIR: Path = _COMPANION_DIR / "static"
SERVER_HOST: str = "127.0.0.1"
SERVER_PORT: int = 8001  # 避开 AsyncQuest 的 8000
# 「（停）」/「（停久）」→ 秒数。★ **时长写在后端**，前端只管执行 ——
# 这就是把停顿枚举化（而不是让它自由发挥）换来的东西：它变成了可调的参数。
PAUSE_SECONDS: dict[str, float] = {"short": 0.8, "long": 2.2}

# ★★ 「她回复」这条流的**空闲超时**（秒）：这么久没有任何新内容，就放弃这一轮。
#   —— 2026-10-15 付了一次学费才加上：那位偶尔会**既不报错、也不断开**，把请求晾在那儿
#      （裸 httpx 直连也一样，连 HTTP 状态码都等不到；密集打几次 chat 就会触发，
#        `GET /models` 却永远正常 —— 间隔够久又能用，所以是服务端频控/占位）。
#   主流程当时**一个超时都没有** → 她就永远干等：界面上一个字都不说、也不报错。
#   （讽刺的是次要的自评那条一直有 8 秒超时 —— 见 appraise.APPRAISE_TIMEOUT。）
# ★ 为什么用「空闲」而不是「总时长」：她慢慢写多久都行，只是不许**长时间不出声**。
STREAM_IDLE_TIMEOUT: float = 12.0


def assert_ready() -> None:
    """启动自检：缺 key 就立刻报错，别等到第一次调用模型才发现。"""
    if not DEEPSEEK_API_KEY:
        searched = "\n".join(f"  - {p}" for p in ENV_CANDIDATES)
        raise RuntimeError(f"没找到 DEEPSEEK_API_KEY，找过这些位置：\n{searched}")
