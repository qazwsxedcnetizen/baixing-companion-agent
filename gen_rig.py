"""Live2D 分层素材 → 运行时图层（`static/live2d/*.webp` + `rig.json`）

★ 源：`source-assets/baixing_live2d/layers/` —— 豆包 2026-10-27 交付的 22 层
  （Reality Fabricator 导出，2048² 画布 + 几张 768² 的低分辨率层，等比 2.667× 正好对齐）。

★ 为什么必须过一遍脚本，不能直接拿来用：
  1. **右眼是坏的**：`09_right_sclera` 只剩 47px 高的一条白缝（左边 87px），
     `11_right_iris` 被压扁成 56px 高还整体下移 —— 那只眼基本等于没有。
     这里把**好的那只眼（画面右侧 / 她的左眼）镜像缩放**补到另一只上。
     320px 显示框里看不出来；全分辨率下外眼角有虹膜自带的小瑕疵（下面第 2 条）。
  2. 虹膜层外眼角有一块**灰色三角**（抠图带出来的），按颜色筛掉。
  3. `06/07_eye_clip` 是**纯白遮罩**，直接叠会糊一脸白 —— 只当裁剪蒙版，不进运行时。
  4. `18_interior_a` 是全透明空层，丢掉。
  5. 统一缩到 1024（面板最高 320px，够 3 倍屏）并转 webp，22 层 → 15 张。

★ 左右命名（**最容易搞混，写死在这里**）：
  源文件的 `left_*` = **她的**左眼 = **画面的右侧**（x > 1024），是好的那只。
  源文件的 `right_*` = 画面的左侧，是坏的，会被镜像出来的那只替代。
  输出用 `eye_l_*` / `eye_r_*` 表示**画面**左右：`eye_l_*` 是镜像补出来的。

跑法（Git Bash，在 companion/ 下）：

    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 python -u gen_rig.py
    ... gen_rig.py --check     # 只报告会写什么，一个字节都不写
"""

from __future__ import annotations

import argparse
import os
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("DIALOG_ASSETS", HERE / "source-assets")) / "baixing_live2d" / "layers"
OUT = HERE / "static" / "live2d"

S = 2048          # 源画布
SZ = 1024         # 输出画布
ALPHA_FLOOR = 6   # 低于这个 alpha 的当噪声清掉（有几层是整画布的低透明雾）

# 眼窝矩形（源坐标）—— 镜像时按它做归一化映射
SOCKET_HER = (1072, 594, 1283, 731)   # 好的那只（画面右）
SOCKET_OTHER = (767, 619, 962, 746)   # 坏的那只（画面左）


# ─────────────────────────── 基础 ───────────────────────────

def load(name: str) -> Image.Image:
    """读源图层并归一到 S×S（低分辨率的 768 层等比放大）。"""
    im = Image.open(SRC / name).convert("RGBA")
    if im.size != (S, S):
        im = im.resize((S, S), Image.LANCZOS)
    return im


def denoise(im: Image.Image) -> Image.Image:
    """把几乎全透明的雾扫掉（`05_nose` 这类层整幅都带 alpha 1~5 的底）。"""
    a = np.asarray(im.getchannel("A")).copy()
    a[a < ALPHA_FLOOR] = 0
    out = im.copy()
    out.putalpha(Image.fromarray(a))
    return out


def mask_by(img: Image.Image, mask: Image.Image) -> Image.Image:
    """用 mask 的 alpha 裁剪 img 的 alpha。"""
    out = img.copy()
    a = np.asarray(out.getchannel("A")).copy()
    m = np.asarray(mask.getchannel("A"))
    a = (a.astype(np.uint16) * m.astype(np.uint16) // 255).astype(np.uint8)
    out.putalpha(Image.fromarray(a))
    return out


def mirror_to(img: Image.Image, src_box: tuple[int, int, int, int],
              dst_box: tuple[int, int, int, int]) -> Image.Image:
    """把一只眼的一组图层，按"相对眼窝的归一化位置"镜像 + 缩放摆到另一只眼窝。"""
    b = img.getchannel("A").getbbox()
    if b is None:
        return Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sw, sh = src_box[2] - src_box[0], src_box[3] - src_box[1]
    u0 = (b[0] - src_box[0]) / sw
    u1 = (b[2] - src_box[0]) / sw
    v0 = (b[1] - src_box[1]) / sh
    v1 = (b[3] - src_box[1]) / sh

    piece = img.crop(b).transpose(Image.FLIP_LEFT_RIGHT)
    dw, dh = dst_box[2] - dst_box[0], dst_box[3] - dst_box[1]
    x0 = dst_box[0] + (1 - u1) * dw
    x1 = dst_box[0] + (1 - u0) * dw
    y0 = dst_box[1] + v0 * dh
    y1 = dst_box[1] + v1 * dh
    piece = piece.resize((max(1, round(x1 - x0)), max(1, round(y1 - y0))), Image.LANCZOS)

    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.alpha_composite(piece, (round(x0), round(y0)))
    return out


def key_background(im: Image.Image) -> Image.Image:
    """把 `02_head` 自带的背景抠掉（原图是一块米白底 + 一个更白的大圆）。

    ★ 为什么只能糙着抠：皮肤和背景色只差十几级（底 247,246,242 / 脸 250,226,220），
      按亮度阈值抠会把脸一起吃掉。所以**从四个角灌水**、只在"和角落颜色接近"的地方蔓延 ——
      背景是连到画布边的一整块，脸被头发和轮廓包在中间，灌不进去。
    """
    rgb = im.convert("RGB").copy()
    mag = (255, 0, 255)
    for seed in ((0, 0), (S - 1, 0), (0, S - 1), (S - 1, S - 1)):
        ImageDraw.floodfill(rgb, seed, mag, thresh=9)
    arr = np.asarray(rgb)
    bg = (arr[..., 0] == 255) & (arr[..., 1] == 0) & (arr[..., 2] == 255)
    alpha = np.asarray(im.getchannel("A")).copy()
    alpha[bg] = 0
    out = im.copy()
    out.putalpha(Image.fromarray(alpha))
    return out


def clean_iris(im: Image.Image) -> Image.Image:
    """去掉虹膜外缘那块灰三角（抠图带出来的），保留虹膜本体和里面的白色高光。

    ★ 量过的阈值（2048 源，`10_left_iris.png`，8854 个不透明像素）：
        棕色虹膜  sat > 0.20        约 7700 像素
        白高光    sat < 0.10 且 亮度 > 0.88
        灰三角    sat < 0.12 且 亮度 0.30~0.85（右缘 22% 那条带里 645 个像素）
    ★ 第一版试过"只留棕色 → 闭运算 → 填内部空洞"，**把白眼珠也填进去了**
      （虹膜的暗边和上睫毛连成环，白眼珠成了"洞"），整只眼变成一颗大棕球。
      所以这里只做**逐像素颜色筛选**，不做任何形态学。
    """
    arr = np.asarray(im.convert("RGBA"))
    rgb = arr[..., :3].astype(np.float32) / 255.0
    mx = rgb.max(axis=2)
    mn = rgb.min(axis=2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)

    wedge = (sat < 0.12) & (mx > 0.28) & (mx < 0.88)
    out = im.copy()
    out.putalpha(Image.fromarray(np.where(wedge, 0, arr[..., 3]).astype(np.uint8)))
    return out


def save(im: Image.Image, name: str, written: list[str], dry: bool) -> None:
    path = OUT / name
    written.append(f"{name:17} {im.width}×{im.height}")
    if dry:
        return
    im.resize((SZ, SZ), Image.LANCZOS).save(path, "WEBP", quality=88, method=6)


def bbox1024(im: Image.Image) -> list[int]:
    b = im.getchannel("A").getbbox() or (0, 0, S, S)
    k = SZ / S
    return [round(v * k) for v in b]


# ─────────────────────────── 主流程 ───────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只报告会写什么，不落盘")
    args = ap.parse_args()

    if not SRC.exists():
        print(f"✗ 找不到源目录：{SRC}")
        return 1
    if not args.check:
        OUT.mkdir(parents=True, exist_ok=True)

    written: list[str] = []

    # —— 直接把源层转出去的（身体/头发/五官）——
    plain = {
        "body.webp":       "01_body+neck_stub.png",
        "head.webp":       "02_head.png",      # ← 要额外抠底，见下面
        "hair_back.webp":  "00_back_hair.png",
        "hair_front.webp": "21_front_hair.png",
        "ear_l.webp":      "03_left_ear.png",
        "ear_r.webp":      "04_right_ear.png",
        "nose.webp":       "05_nose.png",
        "brow_l.webp":     "16_left_eyebrow.png",
        "brow_r.webp":     "17_right_eyebrow.png",
        "mouth_open.webp": "19_mouth_a.png",
        "mouth_closed.webp": "20_mouth_closed.png",
    }
    raw: dict[str, Image.Image] = {}
    for dst, src in plain.items():
        im = denoise(load(src))
        if dst == "head.webp":
            im = key_background(im)
        raw[dst] = im
        save(im, dst, written, args.check)

    # —— 眼睛：好的那只（画面右）直接拆；坏的那只镜像补 ——
    socket_her = denoise(load("12_left_eye_socket.png"))
    sclera_her = denoise(load("08_left_sclera.png"))
    iris_her = clean_iris(denoise(load("10_left_iris.png")))
    clip_her = load("06_left_eye_clip.png")

    socket_other = mirror_to(socket_her, SOCKET_HER, SOCKET_OTHER)
    sclera_other = mirror_to(sclera_her, SOCKET_HER, SOCKET_OTHER)
    iris_other = mirror_to(iris_her, SOCKET_HER, SOCKET_OTHER)
    clip_other = mirror_to(clip_her, SOCKET_HER, SOCKET_OTHER)

    def eye_pack(socket, sclera, iris, clip, lid_name, tag):
        """一套运行时眼睛：底(socket+sclera) / 虹膜(裁剪) / 遮罩 / 眼皮。"""
        base = socket.copy()
        base.alpha_composite(mask_by(sclera, clip))
        iris_c = mask_by(iris, clip)
        save(base, f"{tag}_base.webp", written, args.check)
        save(iris_c, f"{tag}_iris.webp", written, args.check)
        save(clip, f"{tag}_mask.webp", written, args.check)
        lid = denoise(load(lid_name))
        save(lid, f"{tag}_lid.webp", written, args.check)
        return {
            "base": f"{tag}_base.webp",
            "iris": f"{tag}_iris.webp",
            "mask": f"{tag}_mask.webp",
            "lid": f"{tag}_lid.webp",
            "bbox": bbox1024(base),
            "iris_bbox": bbox1024(iris_c),
        }

    eyes = {
        # eye_l = 画面左 = 镜像补出来的那只；eye_r = 画面右 = 原来就好的那只
        "l": eye_pack(socket_other, sclera_other, iris_other, clip_other, "15_r_eyelid.png", "eye_l"),
        "r": eye_pack(socket_her, sclera_her, iris_her, clip_her, "14_l_eyelid.png", "eye_r"),
    }

    mouth_open = raw["mouth_open.webp"]
    mouth_closed = raw["mouth_closed.webp"]
    rig = {
        "version": 1,
        "canvas": SZ,
        "source": "source-assets/baixing_live2d (2026-10-27, 豆包交付)",
        "note": "eye_l 是镜像补的；源里那只眼的 sclera/iris 被抠坏了，详见 gen_rig.py 头注释",
        # 整头绕脖根转；1024 坐标
        "pivot_head": [510, 500],
        # 画序：数字小的先画（对应源 zOrder，前发永远压住一切）
        "layers": [
            {"id": "hair_back", "file": "hair_back.webp", "bind": "body", "z": -4},
            {"id": "body", "file": "body.webp", "bind": "body", "z": -2},
            {"id": "head", "file": "head.webp", "bind": "head", "z": 1},
            {"id": "ear_l", "file": "ear_l.webp", "bind": "head", "z": 3},
            {"id": "ear_r", "file": "ear_r.webp", "bind": "head", "z": 3},
            {"id": "nose", "file": "nose.webp", "bind": "head", "z": 4},
        ],
        "eyes": eyes,
        "brows": {
            "l": {"file": "brow_l.webp", "bbox": bbox1024(raw["brow_l.webp"])},
            "r": {"file": "brow_r.webp", "bbox": bbox1024(raw["brow_r.webp"])},
        },
        "mouth": {
            "open": "mouth_open.webp",
            "closed": "mouth_closed.webp",
            "bbox": bbox1024(mouth_closed),
            "open_bbox": bbox1024(mouth_open),
        },
        "hair_front": {"file": "hair_front.webp", "pivot": [510, 210]},
    }

    print(f"{'（dry-run）' if args.check else '✓ 写好了'} → {OUT}")
    for line in written:
        print("  " + line)
    if not args.check:
        (OUT / "rig.json").write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding="utf-8")
        total = sum(p.stat().st_size for p in OUT.iterdir() if p.is_file()) / 1024 / 1024
        print(f"\nstatic/live2d 共 {total:.2f} MB（{len(list(OUT.iterdir()))} 个文件）")
        print(f"眼睛 bbox: 左 {eyes['l']['bbox']}  右 {eyes['r']['bbox']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
