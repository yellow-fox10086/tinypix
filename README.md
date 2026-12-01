# tinypix · 图片批量压缩

一个单文件、离线、不覆盖原图的图片压缩工具。图形界面 + 命令行，Windows 双击即用。

- **PNG 插画 2.7 MB → 247 KB**，分辨率不变
- **4 张图一批 8.3 MB → 926 KB**（省 89%）
- 不联网、不上传、不依赖任何云服务，图片只在本机处理

![界面](assets/gui_window.png)

## 为什么值得用

| 常见做法 | 问题 |
|---|---|
| 在 PS 里一张张导出 | 几十张就是一下午 |
| 在线压缩网站 | 要上传，隐私风险，还有单张体积限制 |
| 拿 `-q 82` 压 PNG | **完全没效果** —— PNG 是无损格式，质量参数对它无效 |

tinypix 直接把这件事一次做完：PNG → WebP 有损压缩，或者「压到指定体积以内」自动搜参数。

### 画质对比（1:1 像素）

左边原图 2.7 MB PNG，右边 247 KB WebP，线条和色块基本看不出差别：

![画质对比](assets/compare_250kb.png)

## 快速开始

需要 Python 3.9+ 和 Pillow：

```bash
pip install pillow
```

```bash
# 图形界面
python tinypix.py

# 压一个文件夹（递归），转 WebP
python tinypix.py D:\照片 -r -f webp -q 80

# 不管原图画质，只要不超过 250 KB
python tinypix.py D:\照片 -r -f webp --target-kb 250
```

Windows 上有两个双击就能用的入口：`打开界面.bat`（开界面）、`压缩图片.bat`（把文件或文件夹拖上去）。

## 图形界面

顶部三个一键预设，覆盖 95% 的场景：

| 预设 | 设置 | 典型效果 |
|---|---|---|
| 原格式 · 质量 90 | `-q 90` | 只对本来就是 JPEG 的图有效 |
| **转 WebP · 质量 80** | `-f webp -q 80` | PNG 插画 2.7 MB → 130~250 KB |
| **压到 250 KB** | `-f webp --target-kb 250` | 自动取 250KB 内的最高画质，分辨率不降 |

界面里每一步都有反馈：状态行显示「已选 N 个 / 正在压 x/N / 成功 a 失败 b」，日志区写清每个文件的结果，异常会弹窗并写入 `%LOCALAPPDATA%\tinypix\last_run.log`。

## 命令行参数

```
python tinypix.py 图片或目录 [选项]

  -o, --output DIR      输出目录（默认 源目录/compressed）
  -q, --quality 1-100   质量，默认 82（JPEG/WebP/AVIF 有效，PNG 无效）
      --max-edge N      长边上限，只缩不放；0 = 不缩放
  -f, --format FMT      keep / jpeg / webp / png / gif / bmp / tiff / avif
      --target-kb N     目标体积，自动搜最高画质；连原图大小一起卡上限
      --png-colors N    PNG/GIF 调色板颜色数（有损量化）
  -r, --recursive       递归子目录
      --keep-exif       保留 EXIF（默认剥离，更小）
      --bg COLOR        转 JPEG 时透明区域填色，如 #ffffff
      --suffix STR      输出名后缀，如 _min
      --overwrite       允许覆盖同名输出
  -j, --jobs N          线程数，默认 CPU 数（上限 8）
```

## 行为约定

- **绝不覆盖源文件**；同名时自动加 `_compressed`，同批重名自动加 `(2)`
- 压完比原图还大且格式未变 → **复制原图**，保证结果不劣化
- 手机照片先按 EXIF 纠正方向再压，不会躺着
- 动图（GIF/WebP）逐帧压缩，帧数、时长、循环次数都保留
- 透明通道：PNG→PNG/WebP 保留 alpha，转 JPEG 才铺底色
- 默认剥离 EXIF（每张省 10~60 KB），ICC 色彩配置保留，避免偏色

## 内置算法

1. **目标体积**：在质量 1–100 上二分，取「不超过目标」的最高质量；PNG 改成在颜色数 2–256 上二分；都压不进去才按 0.85 逐级降分辨率。
2. **体积上限**：`--target-kb` 同时以原图大小为上限，避免「转格式后反而变大」。
3. **EXIF 处理**：`exif_transpose` 先摆正，再决定是否写回元数据。
4. **动图**：逐帧 resize 后交给 `save_all`，帧延迟数组原样传递。

## 目录

```
tinypix.py            引擎 + 命令行
gui.py                tkinter 图形界面
make_icon.py          由图片生成多尺寸 .ico
create_shortcut.ps1   在桌面创建带自定义图标的快捷方式
打开界面.bat           双击开界面
压缩图片.bat           把文件/文件夹拖上去直接压
tests/smoke_test.py   冒烟测试（造图 → 压 → 校验产物）
assets/               截图与图标源图
```

跑测试：

```bash
python tests/smoke_test.py
```

## 已知限制

- HEIC 需要额外装 `pillow-heif`，否则目录里会被跳过（日志里有统计）
- WebP 在极老的看图软件上不支持；微信、浏览器、Win10+ 都正常
- GUI 依赖 tkinter（Windows/macOS 官方 Python 自带）

## License

代码 MIT。`assets/` 里的插画为作者自用素材，不在 MIT 范围内。
