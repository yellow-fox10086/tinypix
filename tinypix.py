#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tinypix — 图片压缩工具（单文件，依赖 Pillow）

用法速查
  双击 / 无参数            -> 打开图形界面
  tinypix.py a.jpg b.png   -> 压缩到 ./compressed
  tinypix.py 图片文件夹 -r  -> 递归压缩整个目录
  tinypix.py a.jpg -q 75 --max-edge 1600 --format webp
  tinypix.py 图片文件夹 -r --target-kb 200    # 自动搜质量，压到 200KB 以内

核心能力
  * 质量可调 / 目标体积自动搜索（二分质量 + 必要时降分辨率）
  * 长边限制缩放（只缩不放）
  * 格式转换 jpeg / webp / png，透明通道自动处理（转 JPEG 铺底色）
  * EXIF 方向自动纠正，默认剥离元数据（更小），--keep-exif 保留
  * 动图（GIF/WebP）逐帧压缩，保留帧数与时长
  * 多线程批量；绝不覆盖源文件；压完结果比原图大就保留原图
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    sys.exit("缺少 Pillow。请执行: python -m pip install pillow")

Image.MAX_IMAGE_PIXELS = None  # 超大图不报警

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp",
    ".bmp", ".tif", ".tiff", ".gif", ".ppm", ".tga",
}

EXT_OF_FMT = {"JPEG": ".jpg", "WEBP": ".webp", "PNG": ".png", "GIF": ".gif",
              "BMP": ".bmp", "TIFF": ".tif"}
FMT_OF_EXT = {".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG",
              ".png": "PNG", ".webp": "WEBP", ".bmp": "BMP", ".tif": "TIFF",
              ".tiff": "TIFF", ".gif": "GIF"}

RESAMPLE = Image.Resampling.LANCZOS

# 按当前 Pillow 实际能力补充格式（avif / heic / jxl 视解码器而定）
try:
    _regs = Image.registered_extensions()
    for _e in (".avif", ".heic", ".heif", ".jxl"):
        if _e in _regs:
            IMAGE_EXTS.add(_e)
            _fmt = _regs[_e]
            FMT_OF_EXT.setdefault(_e, _fmt)
            EXT_OF_FMT.setdefault(_fmt, _e)
except Exception:
    pass

# 同一次运行里，不同子目录的同名文件不要互相覆盖
_USED: set = set()
_LOCK = threading.Lock()


def reset_used():
    with _LOCK:
        _USED.clear()


def claim_dst(dst: Path) -> Path:
    """本次运行内重名时自动加 (2)(3)…，跨次运行则沿用同名（保证幂等）"""
    with _LOCK:
        if dst in _USED:
            i = 2
            while True:
                cand = dst.with_name(f"{dst.stem} ({i}){dst.suffix}")
                if cand not in _USED and not cand.exists():
                    dst = cand
                    break
                i += 1
        _USED.add(dst)
    return dst


# ----------------------------------------------------------------------------- 工具函数
def human(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return f"{f:.1f} GB"


def parse_color(s: str):
    s = (s or "").strip().lower()
    if s in ("white", "白", ""):
        return (255, 255, 255)
    if s in ("black", "黑"):
        return (0, 0, 0)
    if s.startswith("#"):
        s = s[1:]
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 6:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    return (255, 255, 255)


def has_alpha(im: Image.Image) -> bool:
    return im.mode in ("RGBA", "LA", "PA") or (
        im.mode == "P" and "transparency" in im.info
    )


def flatten(im: Image.Image, bg=(255, 255, 255)) -> Image.Image:
    """把带透明/调色板的图铺到底色上，得到 RGB；非 RGB 模式统一转 RGB。"""
    if has_alpha(im):
        base = Image.new("RGB", im.size, bg)
        rgba = im.convert("RGBA")
        base.paste(rgba, mask=rgba.split()[-1])
        return base
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def resize_frame(im: Image.Image, max_edge: int) -> Image.Image:
    if not max_edge:
        return im
    w, h = im.size
    long_edge = max(w, h)
    if long_edge <= max_edge:
        return im
    k = max_edge / float(long_edge)
    return im.resize((max(1, round(w * k)), max(1, round(h * k))), RESAMPLE)


# ----------------------------------------------------------------------------- 编码
def encode(im: Image.Image, fmt: str, quality: int, *, png_colors: int = 0,
           keep_exif: bool = False, exif: bytes | None = None,
           icc: bytes | None = None, bg=(255, 255, 255)) -> bytes:
    buf = io.BytesIO()
    kw = {}
    if fmt == "JPEG":
        im = flatten(im, bg) if im.mode not in ("RGB", "L") else im
        kw.update(quality=quality, optimize=True, progressive=True,
                  subsampling=0 if quality >= 90 else 2)
    elif fmt == "WEBP":
        kw.update(quality=quality, method=6)
    elif fmt == "PNG":
        kw.update(optimize=True, compress_level=9)
        if png_colors and im.mode in ("RGB", "RGBA"):
            method = (Image.Quantize.FASTOCTREE if im.mode == "RGBA"
                      else Image.Quantize.MEDIANCUT)
            try:
                im = im.quantize(colors=max(2, min(256, png_colors)), method=method)
            except Exception:
                pass
    elif fmt == "AVIF":
        kw.update(quality=quality, speed=8)
    elif fmt == "GIF":
        if im.mode not in ("P", "L"):
            im = im.convert("P", palette=Image.Palette.ADAPTIVE,
                            colors=max(2, min(256, png_colors or 256)))
    else:  # BMP / TIFF
        pass

    if keep_exif:
        if exif:
            kw["exif"] = exif
        if icc and fmt in ("JPEG", "WEBP", "PNG"):
            kw["icc_profile"] = icc
    elif fmt in ("JPEG", "WEBP") and icc:
        kw["icc_profile"] = icc  # ICC 不删，避免偏色

    im.save(buf, fmt, **kw)
    return buf.getvalue()


def encode_animated(im: Image.Image, fmt: str, quality: int, max_edge: int,
                    keep_exif: bool) -> bytes:
    frames, durations = [], []
    n = getattr(im, "n_frames", 1)
    for i in range(n):
        im.seek(i)
        fr = im.convert("RGBA") if has_alpha(im) else im.convert("RGB")
        fr = resize_frame(fr, max_edge)
        frames.append(fr)
        durations.append(im.info.get("duration", 100))
    buf = io.BytesIO()
    kw = dict(save_all=True, append_images=frames[1:], duration=durations,
              loop=im.info.get("loop", 0))
    if fmt == "WEBP":
        kw.update(quality=quality, method=6)
    else:
        kw.update(optimize=True)
    frames[0].save(buf, fmt, **kw)
    return buf.getvalue()


# ----------------------------------------------------------------------------- 单文件压缩
class Cfg:
    def __init__(self, **kw):
        self.quality = 82
        self.max_edge = 0
        self.fmt = "keep"
        self.target_kb = 0
        self.png_colors = 0
        self.keep_exif = False
        self.bg = (255, 255, 255)
        self.suffix = ""
        self.overwrite = False
        self.min_quality = 30
        self.__dict__.update(kw)


def compress_file(src: Path, out_dir: Path, cfg: Cfg) -> dict:
    rec = {"src": str(src), "ok": False, "in": 0, "out": 0, "path": "",
           "msg": ""}
    try:
        rec["in"] = src.stat().st_size
        out_fmt_arg = cfg.fmt.upper()
        if out_fmt_arg == "KEEP":
            out_fmt_arg = FMT_OF_EXT.get(src.suffix.lower(), "JPEG")

        with Image.open(src) as im:
            exif = im.info.get("exif")
            icc = im.info.get("icc_profile")
            n_frames = getattr(im, "n_frames", 1)
            animated = n_frames > 1

            fmt = out_fmt_arg
            if animated and fmt not in ("WEBP", "GIF"):
                fmt = "WEBP" if out_fmt_arg in ("WEBP", "KEEP") else "GIF"
                rec["msg"] = "动图已转 " + fmt

            if animated:
                data = encode_animated(im, fmt, cfg.quality, cfg.max_edge,
                                       cfg.keep_exif)
            else:
                # EXIF 方向纠正
                work = ImageOps.exif_transpose(im) if exif else im
                work = work.copy()
                work = resize_frame(work, cfg.max_edge)

                if cfg.target_kb:
                    # 目标体积也不该超过原图——否则"压缩"反而变大
                    cap = min(cfg.target_kb * 1024, max(4096, rec["in"]))
                    data = hit_target(work, fmt, cfg, exif, icc, cap)
                else:
                    data = encode(work, fmt, cfg.quality,
                                  png_colors=cfg.png_colors,
                                  keep_exif=cfg.keep_exif, exif=exif, icc=icc,
                                  bg=cfg.bg)

        ext = EXT_OF_FMT.get(fmt, src.suffix.lower())
        name = src.stem + cfg.suffix + ext
        dst = out_dir / name
        if dst.resolve() == src.resolve() and not cfg.overwrite:
            dst = out_dir / (src.stem + cfg.suffix + "_compressed" + ext)
        dst = claim_dst(dst)

        # 压完反而更大 -> 保留原图
        if len(data) >= rec["in"] and fmt == FMT_OF_EXT.get(src.suffix.lower()):
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            rec.update(ok=True, out=rec["in"], path=str(dst),
                       msg=(rec["msg"] + "；结果未变小，已原样复制").lstrip("；"))
            return rec

        out_dir.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        rec.update(ok=True, out=len(data), path=str(dst))
        return rec
    except Exception as e:
        rec["msg"] = f"{type(e).__name__}: {e}"
        return rec


def _search_target(im, fmt: str, cfg: "Cfg", exif, icc, limit: int):
    """在当前尺寸下找能满足体积的最高画质；找不到返回 None。"""

    def enc(q, colors):
        return encode(im, fmt, q, png_colors=colors, keep_exif=cfg.keep_exif,
                      exif=exif, icc=icc, bg=cfg.bg)

    if fmt == "PNG":
        # PNG 无损：质量参数无效，只能降颜色数
        work = im
        if work.mode not in ("RGB", "RGBA", "L"):
            work = work.convert("RGBA" if has_alpha(work) else "RGB")
        full = encode(work, fmt, 100, png_colors=0, keep_exif=cfg.keep_exif,
                      exif=exif, icc=icc, bg=cfg.bg)
        if len(full) <= limit:
            return full
        best = None
        lo, hi = 2, 256
        while lo <= hi:
            mid = (lo + hi) // 2
            d = encode(work, fmt, 100, png_colors=mid, keep_exif=cfg.keep_exif,
                       exif=exif, icc=icc, bg=cfg.bg)
            if len(d) <= limit:
                best, lo = d, mid + 1
            else:
                hi = mid - 1
        return best

    # JPEG / WEBP / AVIF：二分质量
    best = None
    lo, hi = 1, 100
    while lo <= hi:
        mid = (lo + hi) // 2
        d = enc(mid, cfg.png_colors)
        if len(d) <= limit:
            best, lo = d, mid + 1
        else:
            hi = mid - 1
    return best


def hit_target(im: Image.Image, fmt: str, cfg: Cfg, exif, icc,
               limit: int | None = None) -> bytes:
    """压到 target_kb 以内：先在这一尺寸下找最高画质，实在不行再逐步降分辨率。"""
    limit = int(limit if limit else cfg.target_kb * 1024)
    cur = im
    fallback = None
    for _ in range(7):
        data = _search_target(cur, fmt, cfg, exif, icc, limit)
        if data is not None:
            return data
        if fallback is None:
            fallback = encode(cur, fmt, max(1, cfg.min_quality),
                              png_colors=cfg.png_colors or 32,
                              keep_exif=cfg.keep_exif, exif=exif, icc=icc,
                              bg=cfg.bg)
        w, h = cur.size
        if max(w, h) <= 64:
            break
        cur = cur.resize((max(1, int(w * 0.85)), max(1, int(h * 0.85))), RESAMPLE)
    return fallback if fallback is not None else encode(
        cur, fmt, max(1, cfg.min_quality), png_colors=cfg.png_colors or 32,
        keep_exif=cfg.keep_exif, exif=exif, icc=icc, bg=cfg.bg)


# ----------------------------------------------------------------------------- 收集输入
def gather(inputs, recursive: bool):
    files, dirs = [], []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            dirs.append(p)
        elif p.is_file():
            files.append(p)
        else:
            print(f"  ! 跳过（不存在）: {raw}")
    for d in dirs:
        it = d.rglob("*") if recursive else d.glob("*")
        for f in it:
            if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                files.append(f)
    seen, uniq = set(), []
    for f in files:
        r = str(f.resolve())
        if r not in seen:
            seen.add(r)
            uniq.append(f)
    return uniq


def default_out_dir(files) -> Path:
    if len(files) == 1:
        return files[0].parent / "compressed"
    if files:
        base = files[0].parent
        return base / "compressed"
    return Path.cwd() / "compressed"


# ----------------------------------------------------------------------------- CLI
def build_parser():
    p = argparse.ArgumentParser(
        prog="tinypix", description="图片批量压缩工具（不覆盖源文件）",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("inputs", nargs="*", help="图片文件或目录")
    p.add_argument("-o", "--output", help="输出目录（默认 源目录/compressed）")
    p.add_argument("-q", "--quality", type=int, default=82, help="质量 1-100，默认 82")
    p.add_argument("--max-edge", type=int, default=0,
                   help="长边最大像素，只缩不放；0 表示不缩放")
    p.add_argument("-f", "--format", default="keep",
                   choices=["keep", "jpeg", "webp", "png", "gif", "bmp", "tiff"],
                   help="输出格式，默认 keep（沿用原格式）")
    p.add_argument("--target-kb", type=int, default=0,
                   help="目标体积（KB），自动搜索质量与尺寸")
    p.add_argument("--png-colors", type=int, default=0,
                   help="PNG/GIF 调色板颜色数，如 256 可显著减小体积（有损）")
    p.add_argument("-r", "--recursive", action="store_true", help="递归子目录")
    p.add_argument("--keep-exif", action="store_true", help="保留 EXIF（默认剥离更小）")
    p.add_argument("--keep-orientation", action="store_true",
                   help="保留 EXIF 且保留时间戳（等价 --keep-exif）")
    p.add_argument("--bg", default="white", help="转 JPEG 时透明区域填色，如 #ffffff")
    p.add_argument("--suffix", default="", help="输出文件名后缀，如 _min")
    p.add_argument("--overwrite", action="store_true", help="允许覆盖同名输出")
    p.add_argument("-j", "--jobs", type=int, default=0, help="线程数，默认 CPU 数")
    p.add_argument("--gui", action="store_true", help="打开图形界面")
    p.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    return p


def run_cli(argv) -> int:
    args = build_parser().parse_args(argv)
    files = gather(args.inputs, args.recursive)
    if not files:
        print("没有找到可压缩的图片。支持: " + ", ".join(sorted(IMAGE_EXTS)))
        return 2

    out_dir = Path(args.output) if args.output else default_out_dir(files)
    reset_used()
    cfg = Cfg(quality=max(1, min(100, args.quality)), max_edge=args.max_edge,
              fmt=args.format.lower(), target_kb=args.target_kb,
              png_colors=args.png_colors,
              keep_exif=args.keep_exif or args.keep_orientation,
              bg=parse_color(args.bg), suffix=args.suffix,
              overwrite=args.overwrite)

    jobs = args.jobs or min(8, (os.cpu_count() or 4))
    total_in = sum(f.stat().st_size for f in files)
    print(f"共 {len(files)} 个文件，{human(total_in)} -> {out_dir}")
    print("-" * 72)

    results = []
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        futs = {ex.submit(compress_file, f, out_dir, cfg): f for f in files}
        for fut in as_completed(futs):
            rec = fut.result()
            results.append(rec)
            if args.json:
                continue
            tag = "OK " if rec["ok"] else "ERR"
            if rec["ok"]:
                ratio = rec["out"] / rec["in"] if rec["in"] else 0
                arrow = "↑" if rec["out"] > rec["in"] else " "
                extra = f"  ({rec['msg']})" if rec["msg"] else ""
                if rec["out"] > rec["in"]:
                    extra = ("  (原图已是高压缩格式，此设置下更大)"
                             + ("；" + rec["msg"] if rec["msg"] else ""))
                print(f"  [{tag}]{arrow}{Path(rec['src']).name:<33} "
                      f"{human(rec['in']):>9} -> {human(rec['out']):>9}  "
                      f"{ratio * 100:5.1f}%{extra}")
            else:
                print(f"  [{tag}] {Path(rec['src']).name:<34} {rec['msg']}")

    ok = [r for r in results if r["ok"]]
    sum_in = sum(r["in"] for r in ok)
    sum_out = sum(r["out"] for r in ok)
    if args.json:
        import json
        print(json.dumps({"results": results, "total_in": sum_in,
                          "total_out": sum_out}, ensure_ascii=False, indent=2))
        return 0

    print("-" * 72)
    if ok:
        saved = sum_in - sum_out
        pct = (saved / sum_in * 100) if sum_in else 0
        print(f"完成 {len(ok)}/{len(results)} 个：{human(sum_in)} -> {human(sum_out)}"
              f"  节省 {human(saved)} ({pct:.1f}%)")
        if pct < 5 and args.format.lower() == "keep":
            print("提示：几乎没变小。PNG 是无损格式，-q 对 PNG 无效。")
            print("      PNG 想显著变小请用  -f webp  （常见到原体积 4%~6%）"
                  "  或  --png-colors 256")
    else:
        print("全部失败。")
    print(f"输出目录: {out_dir.resolve()}")
    return 0 if len(ok) == len(results) else 1


# ----------------------------------------------------------------------------- GUI
def run_gui():  # pragma: no cover
    """界面在 gui.py；这里只做入口，任何异常都弹窗 + 落日志，绝不静默。"""
    try:
        import gui
        return gui.main()
    except Exception as e:
        detail = traceback.format_exc()
        logp = None
        try:
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "tinypix"
            base.mkdir(parents=True, exist_ok=True)
            logp = base / "crash.log"
            logp.write_text(detail, encoding="utf-8")
        except Exception:
            pass
        try:
            import tkinter.messagebox as mb
            mb.showerror("tinypix 启动失败", f"{e}\n\n日志: {logp}")
        except Exception:
            print(detail)
        return 1


def _fix_stdout():
    """Windows 控制台中文不乱码。"""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass


def main(argv=None):
    _fix_stdout()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return run_gui()
    if "--gui" in argv:
        return run_gui()
    return run_cli(argv)


if __name__ == "__main__":
    sys.exit(main())
