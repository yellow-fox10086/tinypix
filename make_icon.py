# -*- coding: utf-8 -*-
"""从原图生成应用图标 tinypix.ico（多尺寸 + 圆角 + 小尺寸锐化）

用法：python make_icon.py [源图路径]
默认依次找 assets/icon_src.jpg、icon_src.jpg
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

ROOT = Path(__file__).resolve().parent
ICO = ROOT / "tinypix.ico"
MASTER = 512
SIZES = [256, 128, 64, 48, 40, 32, 24, 16]
RADIUS = 0.22                      # 圆角比例，接近 Windows 11 应用图标
BOX_1049 = (230, 60, 860, 690)     # 以 1049 宽为基准的裁切框：相机 + 猫耳 + 脸 + 铃铛


def find_src() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    for p in (ROOT / "assets" / "icon_src.jpg", ROOT / "icon_src.jpg"):
        if p.exists():
            return p
    raise SystemExit("找不到源图：把图片放到 assets/icon_src.jpg，或用 python make_icon.py 图片路径")


src = Image.open(find_src()).convert("RGB")
k = src.size[0] / 1049.0
box = tuple(round(v * k) for v in BOX_1049)
master = src.crop(box).resize((MASTER, MASTER), Image.Resampling.LANCZOS)


def rounded_mask(size, ss=4):
    big = Image.new("L", (size * ss, size * ss), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        [0, 0, size * ss - 1, size * ss - 1],
        radius=int(size * ss * RADIUS), fill=255)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def variant(size):
    im = master.resize((size, size), Image.Resampling.LANCZOS)
    if size <= 48:                 # 小尺寸提饱和/对比 + 锐化，否则糊成一片浅色
        im = ImageEnhance.Color(im).enhance(1.18)
        im = ImageEnhance.Contrast(im).enhance(1.10)
        im = im.filter(ImageFilter.UnsharpMask(radius=1.0, percent=140, threshold=2))
    rgba = im.convert("RGBA")
    rgba.putalpha(rounded_mask(size))
    return rgba


frames = [variant(s) for s in SIZES]
frames[0].save(ICO, format="ICO", sizes=[(s, s) for s in SIZES],
               append_images=frames[1:], bitmap_format="png")
frames[0].save(ROOT / "assets" / "icon_preview_256.png")

print("ico 已生成:", ICO)
with Image.open(ICO) as ico:
    print("内含尺寸:", sorted(ico.info.get("sizes", [])))
