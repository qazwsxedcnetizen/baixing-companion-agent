"""人物图 → `static/portraits/*.webp`

★ 为什么要有这个脚本（2026-10-14）：上一版生成脚本丢在 `.tmp-claude/` **没进仓库**，
  临时目录一清，就只能靠"文件名的 sorted 顺序"倒推哪张是哪个 slug —— 已经吃过一次亏。
  现在改成 **`static/index.html` 的 `PORTRAITS` 表是唯一登记处**，本脚本读它来对表，
  所以"表里写的"和"实际转出来的"不可能对不上。

跑法（Git Bash，在 companion/ 下）：

    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 python -u gen_portraits.py
    ... gen_portraits.py --force     # 全部重转（默认只转"缺的 / 原图更新过的"）
    ... gen_portraits.py --check     # 只看差什么，一个字节都不写

原图放 `source-assets/人物图/<中文名>.png`；`<中文名>` 必须和 index.html 里
`PORTRAITS` 的 `cn` **一字不差**（连全角逗号「，」都算），否则这里会报"找不到原图"。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
HTML = HERE / "static" / "index.html"
SRC_DIR = Path(os.environ.get("DIALOG_ASSETS", HERE / "source-assets")) / "人物图"
DST_DIR = HERE / "static" / "portraits"
SIZE = (480, 640)          # 3:4 —— 原图也正好是 3:4，所以直接缩放，不补边
QUALITY = 82


def read_portraits() -> list[tuple[str, str]]:
    """从 index.html 的 PORTRAITS 表读出 (slug, 中文原名)。**唯一登记处就是它。**"""
    html = HTML.read_text(encoding="utf-8")
    pairs = re.findall(r'\{\s*slug:\s*"([\w-]+)"\s*,\s*cn:\s*"([^"]+)"\s*\}', html)
    if not pairs:
        sys.exit("✗ index.html 里读不到 PORTRAITS 表 —— 格式变了？")
    slugs = [s for s, _ in pairs]
    dup = {s for s in slugs if slugs.count(s) > 1}
    if dup:
        sys.exit(f"✗ PORTRAITS 里有重复的 slug: {sorted(dup)}")
    return pairs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="全部重转，不看时间戳")
    ap.add_argument("--check", action="store_true", help="只报告差异，不写文件")
    args = ap.parse_args()

    DST_DIR.mkdir(parents=True, exist_ok=True)
    portraits = read_portraits()
    print(f"index.html 登记了 {len(portraits)} 张\n")

    made, skipped, missing = [], [], []
    for slug, cn in portraits:
        src, dst = SRC_DIR / f"{cn}.png", DST_DIR / f"{slug}.webp"
        if not src.exists():
            missing.append((slug, cn))
            continue
        if not args.force and dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
            skipped.append(slug)
            continue
        if args.check:
            made.append((slug, cn, "待转"))
            continue
        with Image.open(src) as im:
            done = im.convert("RGB").resize(SIZE, Image.LANCZOS)
        done.save(dst, "webp", quality=QUALITY, method=6)
        made.append((slug, cn, f"{dst.stat().st_size / 1024:.0f} KB"))

    # 反过来也查一遍：有图文件、但没登记 —— 那种是"白转了"
    known = {s for s, _ in portraits}
    orphans = sorted(p.stem for p in DST_DIR.glob("*.webp") if p.stem not in known)

    for slug, cn, note in made:
        print(f"{'·' if args.check else '✓'} {slug:14} ← {cn}  {note}")
    print(f"\n转了 {len(made)}，跳过（已是最新）{len(skipped)}")
    if missing:
        print(f"\n✗ 找不到原图的 {len(missing)} 张 —— 检查 `人物图\\` 里的文件名：")
        for slug, cn in missing:
            print(f"    {slug:14} 要的是 `{cn}.png`")
    if orphans:
        print(f"\n⚠ static/portraits 里有 {len(orphans)} 张没登记进 PORTRAITS（白转了）：")
        print("   " + " ".join(orphans))
    total = sum(p.stat().st_size for p in DST_DIR.glob("*.webp")) / 1024 / 1024
    print(f"\nportraits 目录共 {total:.2f} MB")
    return 1 if (missing or orphans) else 0


if __name__ == "__main__":
    raise SystemExit(main())
