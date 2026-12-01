# -*- coding: utf-8 -*-
"""冒烟测试：造几张图，跑压缩，检查产物与体积规则。

    python tests/smoke_test.py

全程在临时目录里，不碰你的图片。
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tinypix  # noqa: E402
from PIL import Image  # noqa: E402

tinypix._fix_stdout()


def make_fixtures(d: Path):
    img = Image.new("RGB", (2400, 1600), (235, 240, 250))
    px = img.load()
    for x in range(0, 2400, 40):          # 造点细节，避免纯色压不出差异
        for y in range(1600):
            px[x, y] = ((x * 7) % 255, (y * 3) % 255, 120)
    img.save(d / "big.jpg", quality=96)

    rgba = Image.new("RGBA", (900, 700), (0, 0, 0, 0))
    for x in range(200, 700):
        for y in range(150, 550):
            rgba.putpixel((x, y), (255, 80, 60, 255))
    rgba.save(d / "alpha.png")

    frames = [Image.new("RGB", (300, 200), (i * 30 % 255, 60, 90)) for i in range(6)]
    frames[0].save(d / "anim.gif", save_all=True, append_images=frames[1:],
                   duration=100, loop=0)

    (d / "broken.jpg").write_bytes(b"not an image")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="tinypix_test_"))
    try:
        src, out = tmp / "in", tmp / "out"
        src.mkdir()
        make_fixtures(src)
        files = sorted(p for p in src.iterdir() if p.is_file())
        print(f"样本 {len(files)} 个 -> {out}")

        cfg = tinypix.Cfg(quality=80, fmt="webp", target_kb=0)
        tinypix.reset_used()
        res = [tinypix.compress_file(f, out, cfg) for f in files]

        ok = [r for r in res if r["ok"]]
        bad = [r for r in res if not r["ok"]]
        for r in res:
            flag = "OK " if r["ok"] else "ERR"
            print(f"  [{flag}] {Path(r['src']).name:16} {r['in']:>9} -> {r['out']:>9} {r['msg']}")

        assert len(ok) == 3, f"应有 3 个成功，实际 {len(ok)}"
        assert len(bad) == 1, "坏文件应被记为失败而不是中断整批"

        webp = out / "big.webp"
        assert webp.exists() and webp.stat().st_size < (src / "big.jpg").stat().st_size
        with Image.open(webp) as im:
            assert im.format == "WEBP"

        with Image.open(out / "alpha.webp") as im:
            assert im.mode in ("RGBA", "LA") or "transparency" in im.info, "透明通道丢了"

        with Image.open(out / "anim.webp") as im:
            assert getattr(im, "n_frames", 1) == 6, "动图帧数丢失"

        # 目标体积 + 不超过原图
        cfg2 = tinypix.Cfg(fmt="webp", target_kb=40)
        tinypix.reset_used()
        r = tinypix.compress_file(src / "big.jpg", tmp / "out2", cfg2)
        assert r["ok"] and r["out"] <= 40 * 1024 + 1024, f"目标体积没达成: {r['out']}"

        print("全部通过 ✅")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
