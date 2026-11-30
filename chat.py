"""白星 —— 命令行版（CLI）

  v0.1：能跟她说上话（读人设卡 + 流式输出）
  v0.2：对话存进 SQLite，重启不丢；她知道你多久没来了
  v0.3：心情状态（mood）+ 事件自评（appraise）—— 她今天露出多少，由你们的对话决定

★ **一个回合的逻辑全在 `turn.py`** —— 网页版（`server.py`）和这里跑的是**同一份**，
  差别只在谁来消费：这里打印，网页把它包成 SSE 帧。改回合逻辑只改 `turn.py` 一处。
  （"滞后一轮"是什么意思，见 `turn.py` 的模块文档。）

启动（PowerShell）：
    cd D:\\kkkk\\PythonProject\\companion
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    D:\\conda-envs\\langchain1.2\\python.exe -u chat.py

启动（Git Bash）：
    cd /d/kkkk/PythonProject/companion
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u chat.py

想看状态机在转：加环境变量 MOOD_DEBUG=1（每轮多打一行「事件 / 心情」）。
网页版：`python -u run.py` → <http://127.0.0.1:8001>

退出：输入 quit
"""

from __future__ import annotations

import asyncio

from langchain.chat_models import init_chat_model

import appraise
import config
import mood
import pause
import tools as companion_tools
import turn
from memory import Memory
from prompt import mood_word


async def main() -> None:
    config.assert_ready()

    model = companion_tools.bind_tools(
        init_chat_model(
            model=config.MODEL_NAME,
            model_provider="openai",
            api_key=config.DEEPSEEK_API_KEY,
            base_url=config.DEEPSEEK_BASE_URL,
        )
    )
    # 自评用它自己的模型（temperature=0，只做分类）—— 见 appraise.build_appraiser
    appraiser = appraise.build_appraiser()

    memory = Memory()
    # 会话开始时取一次「上次说话」然后冻结 —— 它表示"这次会话之前你多久没来"
    last_seen = memory.last_spoke_at()
    loaded = len(memory.recent(config.MAX_PAIRS_HISTORY))
    # 会话开始的心情：读库 → 按空档衰减 → 「你很久没来」压一下（见 mood.start_of_session）
    mood_value = mood.start_of_session(memory)

    print(f"🌙 白星 —— 输入 {config.EXIT_WORD} 退出")
    print(f"   key  : {config.ENV_FILE}")
    print(f"   记忆 : {config.MEMORY_DB.name}（库中 {memory.count()} 条，本次载入 {loaded} 条）")
    print(f"   心情 : {mood_value:.0f}（{mood_word(mood_value)}）")
    print()

    try:
        while True:
            try:
                # ⚠️ input() 是阻塞的，原则上会卡住事件循环 —— 但这里没有关系：
                #    等你的这段时间，循环里**没有别的事**要干。真要并发读输入才需要 to_thread。
                user_input = input("你：").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n🌙 已退出。")
                break

            if not user_input:
                continue
            if user_input.lower() == config.EXIT_WORD:
                print("🌙 已退出。")
                break

            # 一个回合全在 turn.run_turn 里；这里只负责把它**打印成人看的字**
            print("白星：", end="", flush=True)
            event = "nothing"
            async for kind, data in turn.run_turn(
                model, appraiser, memory, last_seen, user_input
            ):
                if kind == "delta":
                    print(data["text"], end="", flush=True)
                elif kind == "pause":
                    # CLI 里把标记**原样**打出来（网页才会把它渲染成真停顿）
                    print(pause.mark_of(data["kind"]), end="", flush=True)
                elif kind == "mood":
                    mood_value = data["value"]
                    event = data["event"]
            print()

            if config.DEBUG_STATE:
                print(f"   · 事件={event}  心情={mood_value:.0f}（{mood_word(mood_value)}）")
    finally:
        memory.close()


if __name__ == "__main__":
    asyncio.run(main())
