"""窗外景 → `static/backdrop/{day,night}.webp`

她窗外那幅画是**两张**：白天版 + 夜晚版（构图一模一样，只有光变）。
前端按时段交叉淡入，跟原来的"天光跟真实时间走"是同一件事 —— 只是现在是真画面。

★ 跟 `gen_portraits.py` 同一个道理：**生成逻辑要进仓库**，
  别再丢在 `.tmp-claude/` 里，清一次临时目录就得靠倒推。

跑法（Git Bash，在 companion/ 下）：

    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 python -u gen_backdrop.py
    ... gen_backdrop.py --force      # 忽略时间戳，全部重转

换一幅景：改下面 `PICK` 那个数字（1 民居 / 2 塔 / 3 石拱桥 / 4 茅草屋 / 5 长河村落），再跑一次。
⚠️ 3 / 4 的名字先前写反过 —— 已按原图核对：3 是**石拱桥**、4 是**茅草屋**。
原图放 `source-assets/背景图/背景<PICK>.png` 和 `背景<PICK>夜晚.png`。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
SRC_DIR = Path(os.environ.get("DIALOG_ASSETS", HERE / "source-assets")) / "背景图"
DST_DIR = HERE / "static" / "backdrop"

PICK = 5                   # ← 她要哪一幅（1 民居 / 2 塔 / 3 石拱桥 / 4 茅草屋 / 5 长河村落）
WIDTH = 2048               # 窗口最宽也就 2K 上下，再大是浪费；原图 2730 宽
QUALITY = 80


def find(n: int, night: bool) -> Path | None:
    """找 `背景N.png` / `背景N夜晚.png`。

    ⚠️ **文件名里可能有空格**（实测过 `背景4 .png` —— 豆包下载时会带），
    所以这里先 glob 再比"去掉所有空格后的名字"，别直接拼字符串。"""
    want = f"背景{n}{'夜晚' if night else ''}"
    hits = [p for p in SRC_DIR.glob(f"背景{n}*.png") if p.stem.replace(" ", "") == want]
    return hits[0] if hits else None


def convert(src: Path, dst: Path, force: bool) -> str | None:
    if not src.exists():
        return None
    if not force and dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return "跳过（已是最新）"
    with Image.open(src) as im:
        h = round(im.height * WIDTH / im.width)
        done = im.convert("RGB").resize((WIDTH, h), Image.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    done.save(dst, "webp", quality=QUALITY, method=6)
    return f"{done.width}x{done.height}  {dst.stat().st_size / 1024:.0f} KB"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    pairs = [("day", find(PICK, False)), ("night", find(PICK, True))]
    missing = [name for name, p in pairs if p is None]
    if missing:
        print(f"✗ 找不到 {missing} 的原图（PICK={PICK}）—— 看看 `背景图\\` 里的文件名")
        return 1

    print(f"窗外景 = 背景{PICK}\n")
    for name, src in pairs:
        note = convert(src, DST_DIR / f"{name}.webp", args.force)
        print(f"✓ {name:6} ← {src.name}   {note}")
    total = sum(p.stat().st_size for p in DST_DIR.glob("*.webp")) / 1024
    print(f"\nbackdrop 目录共 {total:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
