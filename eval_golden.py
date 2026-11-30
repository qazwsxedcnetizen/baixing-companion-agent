# -*- coding: utf-8 -*-
"""黄金集跑批 —— 系统性体检她"像不像"（v0.3）

读 golden_set.yaml，用**当前的** persona.md / life.md / user.md / prompt 逐条跑一遍，
把她的回复与 ideal 并排输出，供你打 1-5 分。这就是"改人设卡 → 跑黄金集 → 打分 → 挑最不像的 3 条"
那个迭代循环里缺的"跑黄金集"那一步。

设计取舍：
  - **单轮**：每条独立跑（空历史）。黄金集里少数条目隐含前置对话（#18 记错猫 / #21 随口说），
    单轮测不准 —— 多轮剧本留待以后。
  - **`last_seen` 覆盖**：几条隐含"隔了多久没来"，不给就测不准（见 LAST_SEEN_DAYS）。
  - 输出同时打到屏幕并存一份到 `.tmp-claude/golden_run.md`（便于多轮对比）。

用法（Git Bash）：
    cd /d/kkkk/PythonProject/companion
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u eval_golden.py

⚠️ 每次运行都是**一次采样**（模型有随机性）。要判断"真变化 vs 随机"，需多跑几轮对比。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import yaml
from langchain.chat_models import init_chat_model

import config
from prompt import build_system_prompt

# 少数条目隐含"隔了多久没来"，不给就测不准（其余默认 None = 不输出这一行）
LAST_SEEN_DAYS: dict[str, int] = {
    "03": 3,   # 「我回来了」—— 隐含三天没来
    "09": 14,  # 「抱歉，这几周太忙了」—— 隐含两周
}


def main() -> None:
    config.assert_ready()

    model = init_chat_model(
        model=config.MODEL_NAME,
        model_provider="openai",
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.DEEPSEEK_BASE_URL,
    )

    items: list[dict] = yaml.safe_load(config.GOLDEN_FILE.read_text(encoding="utf-8"))
    now = datetime.now()  # 全部条目用同一时刻，结果才可比

    blocks: list[str] = []
    for item in items:
        gid = str(item["id"])
        days = LAST_SEEN_DAYS.get(gid)
        last_seen = now - timedelta(days=days) if days is not None else None

        system = build_system_prompt(now=now, last_seen=last_seen)
        reply = model.invoke(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": item["user"]},
            ]
        ).content

        block = (
            f"### {gid}　{item['scene']}\n"
            f"- **你**：{item['user']}\n"
            f"- **她**：{str(reply).strip()}\n"
            f"- **理想**：{item['ideal']}\n"
            f"- **测试点**：{item['tests']}\n"
        )
        print(block)
        blocks.append(block)

    header = f"# 黄金集跑批 —— {now:%Y-%m-%d %H:%M}（{len(items)} 条，单次采样）\n"
    out = Path(__file__).resolve().parent.parent / ".tmp-claude" / "golden_run.md"
    out.write_text(header + "\n" + "\n".join(blocks), encoding="utf-8")
    print(f"\n→ 已存：{out}")


if __name__ == "__main__":
    main()
