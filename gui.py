# -*- coding: utf-8 -*-
"""tinypix 图形界面 —— 每一步都有可见反馈，任何异常都不再静默。"""
from __future__ import annotations

import os
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import tinypix
from tinypix import Cfg, compress_file, default_out_dir, human


class UserError(Exception):
    """参数错误，需要提示给用户"""


def log_file_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    d = base / "tinypix"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = Path.cwd()
    return d / "last_run.log"


def readable_exts() -> set:
    """Pillow 能读的扩展名 ∪ 内置表"""
    exts = set(tinypix.IMAGE_EXTS)
    try:
        from PIL import Image
        for e, fmt in Image.registered_extensions().items():
            if fmt:
                exts.add(e.lower())
    except Exception:
        pass
    return exts


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.files: list[Path] = []
        self.skipped: dict[str, int] = {}
        self.busy = False
        self.stop_flag = False
        self.done_n = 0
        self.sum_in = 0
        self.sum_out = 0
        self.ok_n = 0
        self.bad_n = 0
        self.out_dir: Path | None = None
        self.logpath = log_file_path()
        self.exts = readable_exts()

        root.title("tinypix 图片压缩")
        root.geometry("980x760")
        root.minsize(820, 640)
        root.report_callback_exception = self._crash

        self._truncate_log()
        self._build()
        self.diag()

    # ---------------------------------------------------------------- 日志 / 异常
    def _truncate_log(self):
        try:
            self.logpath.write_text(
                f"=== tinypix {datetime_now()} ===\n", encoding="utf-8")
        except OSError:
            pass

    def _file_log(self, text: str):
        try:
            with open(self.logpath, "a", encoding="utf-8") as f:
                f.write(text.rstrip() + "\n")
        except OSError:
            pass

    def log(self, msg: str):
        self.txt.configure(state="normal")
        self.txt.insert("end", msg + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")
        self._file_log(msg)

    def _crash(self, exc, val, tb):
        detail = "".join(traceback.format_exception(exc, val, tb))
        self._file_log("!! 异常:\n" + detail)
        try:
            self.log("!! 出错: " + str(val))
        except Exception:
            pass
        messagebox.showerror(
            "tinypix 出错了",
            f"{val}\n\n详细信息已写入日志：\n{self.logpath}")
        self._set_busy(False)

    # ---------------------------------------------------------------- 布局
    def _build(self):
        pad = {"padx": 8, "pady": 4}

        bar = ttk.Frame(self.root)
        bar.pack(side="top", fill="x", **pad)
        ttk.Button(bar, text="添加图片", command=self.add_files).pack(side="left", padx=3)
        ttk.Button(bar, text="添加文件夹", command=self.add_dir).pack(side="left", padx=3)
        ttk.Button(bar, text="移除选中", command=self.remove_sel).pack(side="left", padx=3)
        ttk.Button(bar, text="清空", command=self.clear_all).pack(side="left", padx=3)
        self.recurse = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="含子目录", variable=self.recurse).pack(side="left", padx=8)

        # 状态行：任何时候都显示现在有几个文件 / 在干什么
        self.status = tk.StringVar(value="就绪：还没有添加文件")
        lbl = tk.Label(self.root, textvariable=self.status, anchor="w",
                       bg="#e8eefc", fg="#123", padx=8, pady=5,
                       font=("Microsoft YaHei UI", 10))
        lbl.pack(side="top", fill="x", padx=8)

        opt = ttk.LabelFrame(self.root, text="参数")
        opt.pack(side="top", fill="x", **pad)

        pre = ttk.Frame(opt)
        pre.pack(fill="x", padx=6, pady=(5, 2))
        ttk.Label(pre, text="一键预设：").pack(side="left")
        ttk.Button(pre, text="原格式·质量90（画质优先）",
                   command=lambda: self.preset("light")).pack(side="left", padx=3)
        ttk.Button(pre, text="转 WebP·质量80（推荐）",
                   command=lambda: self.preset("web")).pack(side="left", padx=3)
        ttk.Button(pre, text="压到 250 KB（微信/网页）",
                   command=lambda: self.preset("kb250")).pack(side="left", padx=3)

        r1 = ttk.Frame(opt)
        r1.pack(fill="x", padx=6, pady=3)
        ttk.Label(r1, text="质量").pack(side="left")
        self.q = tk.IntVar(value=82)
        ttk.Scale(r1, from_=1, to=100, variable=self.q, length=180,
                  command=lambda v: self.q.set(int(float(v)))).pack(side="left", padx=6)
        ttk.Label(r1, textvariable=self.q, width=4).pack(side="left")
        ttk.Label(r1, text="   长边上限").pack(side="left")
        self.edge = tk.StringVar(value="0")
        ttk.Entry(r1, textvariable=self.edge, width=7).pack(side="left", padx=4)
        ttk.Label(r1, text="0=不缩放").pack(side="left")
        self.keep_exif = tk.BooleanVar(value=False)
        ttk.Checkbutton(r1, text="保留 EXIF", variable=self.keep_exif).pack(side="left", padx=10)

        r2 = ttk.Frame(opt)
        r2.pack(fill="x", padx=6, pady=3)
        ttk.Label(r2, text="格式").pack(side="left")
        self.fmt = tk.StringVar(value="keep")
        ttk.Combobox(r2, textvariable=self.fmt, width=8, state="readonly",
                     values=["keep", "jpeg", "webp", "png", "avif"]).pack(side="left", padx=4)
        ttk.Label(r2, text="   目标 KB").pack(side="left")
        self.kb = tk.StringVar(value="")
        ttk.Entry(r2, textvariable=self.kb, width=7).pack(side="left", padx=4)
        ttk.Label(r2, text="(留空=按质量)").pack(side="left")
        ttk.Label(r2, text="   PNG 颜色数").pack(side="left")
        self.pngc = tk.StringVar(value="")
        ttk.Entry(r2, textvariable=self.pngc, width=6).pack(side="left", padx=4)
        ttk.Label(r2, text="(如 256，留空=不量化)").pack(side="left")

        r3 = ttk.Frame(opt)
        r3.pack(fill="x", padx=6, pady=3)
        ttk.Label(r3, text="输出目录").pack(side="left")
        self.out = tk.StringVar(value="")
        ttk.Entry(r3, textvariable=self.out).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(r3, text="选择", command=self.choose_out).pack(side="left")

        run = ttk.Frame(self.root)
        run.pack(side="top", fill="x", **pad)
        self.btn_go = ttk.Button(run, text="开始压缩", command=self.start)
        self.btn_go.pack(side="left", padx=3)
        self.btn_stop = ttk.Button(run, text="停止", command=self.stop,
                                   state="disabled")
        self.btn_stop.pack(side="left", padx=3)
        self.btn_open = ttk.Button(run, text="打开输出目录",
                                   command=self.open_out, state="disabled")
        self.btn_open.pack(side="left", padx=3)
        self.prog = ttk.Progressbar(run, mode="determinate", maximum=100)
        self.prog.pack(side="left", fill="x", expand=True, padx=8)

        # 日志区固定在底部，不会因为窗口变矮而消失
        logf = ttk.LabelFrame(self.root, text="日志")
        logf.pack(side="bottom", fill="x", padx=8, pady=(0, 8))
        self.txt = tk.Text(logf, height=9, wrap="none",
                           font=("Consolas", 9), state="disabled")
        vs = ttk.Scrollbar(logf, orient="vertical", command=self.txt.yview)
        self.txt.configure(yscrollcommand=vs.set)
        self.txt.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")

        listf = ttk.LabelFrame(self.root, text="待压缩文件")
        listf.pack(side="top", fill="both", expand=True, padx=8, pady=4)
        self.lb = tk.Listbox(listf, height=8, activestyle="none",
                             selectmode="extended",
                             font=("Microsoft YaHei UI", 9))
        sb = ttk.Scrollbar(listf, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.lb.bind("<Delete>", lambda e: self.remove_sel())

    # ---------------------------------------------------------------- 诊断
    def diag(self):
        try:
            from PIL import Image
            import PIL
            self.log(f"Pillow {PIL.__version__} / Python {sys.version.split()[0]}")
            self.log(f"可识别格式 {len(self.exts)} 种（含 avif/heic 若有解码器）")
        except Exception as e:
            self.log(f"Pillow 状态异常: {e}")
        self.log(f"日志文件: {self.logpath}")

    # ---------------------------------------------------------------- 状态
    def _set_busy(self, busy: bool):
        self.busy = busy
        self.btn_go.configure(state="disabled" if busy else "normal")
        self.btn_stop.configure(state="normal" if busy else "disabled")

    def _update_status(self):
        if not self.files:
            self.status.set("就绪：还没有添加文件（点「添加图片」或「添加文件夹」）")
            self.prog.configure(value=0)
            return
        size = 0
        for f in self.files:
            try:
                size += f.stat().st_size
            except OSError:
                pass
        where = self.out_dir or self.out.get() or default_out_dir(self.files)
        if self.busy:
            self.status.set(f"正在压缩 {self.done_n}/{len(self.files)}  "
                            f"成功 {self.ok_n}  失败 {self.bad_n}  ->  {where}")
        else:
            self.status.set(f"已选 {len(self.files)} 个文件（{human(size)}）  ->  输出到 {where}")

    def refresh(self):
        self.lb.delete(0, "end")
        for f in self.files:
            try:
                sz = human(f.stat().st_size)
            except OSError:
                sz = "?"
            self.lb.insert("end", f"{f.name}   [{sz}]   {f.parent}")
        self._update_status()

    # ---------------------------------------------------------------- 加文件
    def _add_paths(self, paths, base_dir: Path | None = None):
        added = 0
        for p in paths:
            fp = Path(p)
            if fp.is_dir():
                before = len(self.files)
                self._scan_dir(fp)
                added += len(self.files) - before
                continue
            if not fp.is_file():
                continue
            if fp.suffix.lower() not in self.exts:
                self.skipped[fp.suffix.lower() or "(无后缀)"] = \
                    self.skipped.get(fp.suffix.lower() or "(无后缀)", 0) + 1
                continue
            if fp not in self.files:
                self.files.append(fp)
                added += 1
        self.refresh()
        if self.skipped:
            detail = "，".join(f"{k} ×{v}" for k, v in
                              sorted(self.skipped.items(), key=lambda kv: -kv[1]))
            self.log(f"跳过不支持的格式: {detail}")
        return added

    def _scan_dir(self, root_dir: Path, quiet: bool = False) -> int:
        it = root_dir.rglob("*") if self.recurse.get() else root_dir.glob("*")
        n = 0
        for f in it:
            if not f.is_file():
                continue
            if "compressed" in f.parts and f.parent.name == "compressed":
                continue  # 之前压缩的输出，避免反复压
            ext = f.suffix.lower()
            if ext not in self.exts:
                self.skipped[ext or "(无后缀)"] = self.skipped.get(ext or "(无后缀)", 0) + 1
                continue
            if f not in self.files:
                self.files.append(f)
                n += 1
        if not quiet:
            self.log(f"扫描 {root_dir} -> 新增 {n} 个图片")
        return n

    def add_files(self):
        try:
            pats = " ".join(f"*{e}" for e in sorted(self.exts))
            sel = filedialog.askopenfilenames(
                title="选择图片",
                filetypes=[("图片", pats), ("全部文件", "*.*")])
            if not sel:
                return
            n = self._add_paths(sel)
            self.log(f"添加 {n} 个文件，共 {len(self.files)} 个待压缩")
            if n == 0:
                messagebox.showwarning(
                    "没有加进来",
                    "选中的文件不是支持的图片格式。\n"
                    f"支持：jpg / png / webp / gif / bmp / tif / avif 等 {len(self.exts)} 种")
        except Exception:
            self._crash(*sys.exc_info())

    def add_dir(self):
        try:
            d = filedialog.askdirectory(title="选择图片文件夹")
            if not d:
                self.log("取消了文件夹选择")
                return
            before = len(self.files)
            self.skipped.clear()
            self._scan_dir(Path(d))
            got = len(self.files) - before
            if got == 0:
                msg = (f"「{d}」里没有找到可压缩的图片。\n\n"
                       "常见原因：\n"
                       "· 图片在更深的子目录里 —— 勾上「含子目录」再选一次\n"
                       "· 目录里是 heic/mov/raw 等不支持的格式\n"
                       "· 选中的是空文件夹或只有快捷方式")
                if self.skipped:
                    top = "，".join(f"{k}×{v}" for k, v in
                                   sorted(self.skipped.items(), key=lambda kv: -kv[1])[:5])
                    msg += f"\n\n已跳过的类型：{top}"
                self.log("!! " + msg.replace("\n", " "))
                messagebox.showwarning("没找到图片", msg)
            else:
                self.log(f"添加文件夹成功：{got} 个图片，共 {len(self.files)} 个")
        except Exception:
            self._crash(*sys.exc_info())

    def remove_sel(self):
        if self.busy:
            return
        for i in reversed(self.lb.curselection()):
            del self.files[i]
        self.refresh()

    def clear_all(self):
        if self.busy:
            return
        self.files.clear()
        self.skipped.clear()
        self.refresh()
        self.log("已清空列表")

    def choose_out(self):
        try:
            d = filedialog.askdirectory(title="选择输出目录")
            if d:
                self.out.set(d)
                self._update_status()
                self.log(f"输出目录设为: {d}")
        except Exception:
            self._crash(*sys.exc_info())

    # ---------------------------------------------------------------- 预设
    def preset(self, kind: str):
        if kind == "light":
            self.fmt.set("keep"); self.q.set(90); self.kb.set("")
            self.pngc.set(""); self.edge.set("0")
            note = "原格式 / 质量 90 —— 只适合本来就是 JPEG 的图，PNG 基本不会变小"
        elif kind == "web":
            self.fmt.set("webp"); self.q.set(80); self.kb.set("")
            self.pngc.set(""); self.edge.set("0")
            note = "转 WebP / 质量 80 —— PNG 插画 2MB 通常能到 100KB 上下"
        else:
            self.fmt.set("webp"); self.kb.set("250"); self.q.set(82)
            self.pngc.set(""); self.edge.set("0")
            note = "转 WebP / 不超过 250KB —— 自动搜最高画质，正好卡在 250KB 以内"
        self.log("预设：" + note)
        self._update_status()

    # ---------------------------------------------------------------- 参数解析
    def _int(self, var, name, default=0, lo=0, hi=10 ** 9):
        s = str(var.get()).strip()
        if not s:
            return default
        try:
            v = int(float(s))
        except (TypeError, ValueError):
            raise UserError(f"「{name}」只能填数字，现在填的是「{s}」")
        if v < lo:
            raise UserError(f"「{name}」不能小于 {lo}（现在 {v}）")
        return min(v, hi)

    def build_cfg(self) -> Cfg:
        return Cfg(
            quality=max(1, min(100, int(self.q.get()))),
            max_edge=self._int(self.edge, "长边上限", 0, 0, 100000),
            fmt=self.fmt.get().lower(),
            target_kb=self._int(self.kb, "目标 KB", 0, 0, 10 ** 6),
            png_colors=self._int(self.pngc, "PNG 颜色数", 0, 0, 256),
            keep_exif=bool(self.keep_exif.get()),
        )

    # ---------------------------------------------------------------- 压缩
    def start(self):
        if self.busy:
            return
        try:
            if not self.files:
                messagebox.showinfo(
                    "还没有文件",
                    "先点「添加图片」或「添加文件夹」。\n"
                    "如果刚才选了文件夹却没反应，多半是里面没有可识别的图片。")
                return
            cfg = self.build_cfg()
            out = Path(self.out.get().strip()) if self.out.get().strip() \
                else default_out_dir(self.files)
        except UserError as e:
            messagebox.showerror("参数不对", str(e))
            return
        except Exception:
            self._crash(*sys.exc_info())
            return

        self.out_dir = out
        tinypix.reset_used()
        self.done_n = self.sum_in = self.sum_out = self.ok_n = self.bad_n = 0
        self.stop_flag = False
        self.prog.configure(maximum=len(self.files), value=0)
        self._set_busy(True)
        self._update_status()

        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")
        self.log(f"开始压缩 {len(self.files)} 个文件 -> {out}")
        self.log(f"参数: 质量={cfg.quality} 长边={cfg.max_edge or '不限'} "
                 f"格式={cfg.fmt} 目标={cfg.target_kb or '无'} KB")

        threading.Thread(target=self._work, args=(cfg, out), daemon=True).start()

    def stop(self):
        self.stop_flag = True
        self.log("已请求停止，正在结束当前文件…")

    def _work(self, cfg: Cfg, out: Path):
        try:
            jobs = min(8, os.cpu_count() or 4)
            with ThreadPoolExecutor(max_workers=jobs) as ex:
                futs = {ex.submit(compress_file, f, out, cfg): f for f in self.files}
                for fut in as_completed(futs):
                    if self.stop_flag:
                        for f2 in futs:
                            f2.cancel()
                        break
                    try:
                        r = fut.result()
                    except Exception as e:
                        r = {"ok": False, "src": str(futs[fut]), "in": 0, "out": 0,
                             "path": "", "msg": f"{type(e).__name__}: {e}"}
                    self.done_n += 1
                    if r["ok"]:
                        self.ok_n += 1
                        self.sum_in += r["in"]
                        self.sum_out += r["out"]
                        line = (f"  OK  {Path(r['src']).name}  "
                                f"{human(r['in'])} -> {human(r['out'])}"
                                + (f"  ({r['msg']})" if r["msg"] else ""))
                    else:
                        self.bad_n += 1
                        line = f"  ERR {Path(r['src']).name}  {r['msg']}"
                    self.root.after(0, self._tick, line)
        except Exception:
            self.root.after(0, lambda: self._crash(*sys.exc_info()))
        finally:
            self.root.after(0, self._finish)

    def _tick(self, line: str):
        self.log(line)
        self.prog.configure(value=self.done_n)
        self._update_status()

    def _finish(self):
        self._set_busy(False)
        self.prog.configure(value=self.done_n)
        self._update_status()
        saved = self.sum_in - self.sum_out
        pct = (saved / self.sum_in * 100) if self.sum_in else 0
        self.log("-" * 60)
        self.log(f"完成：成功 {self.ok_n}，失败 {self.bad_n}，"
                 f"{human(self.sum_in)} -> {human(self.sum_out)}，"
                 f"节省 {human(saved)} ({pct:.1f}%)")
        self.log(f"输出目录：{Path(self.out_dir).resolve() if self.out_dir else '-'}")
        if self.ok_n:
            self.btn_open.configure(state="normal")
            self.open_out()
            # PNG 无损到头了：主动给一条真正能瘦下来的路
            if pct < 5 and self.fmt.get() == "keep" and \
                    any(f.suffix.lower() == ".png" for f in self.files):
                if messagebox.askyesno(
                        "这批图几乎没变小",
                        "PNG 是无损格式，质量 82 对它不起作用，只省了元数据。\n\n"
                        "改用 WebP 再压一次？同名文件已存在的会自动加 (2)，"
                        "原图不动。\n（实测这类图通常能到原来的 4%~6%）"):
                    self.fmt.set("webp")
                    self.start()
        elif self.bad_n:
            messagebox.showerror("全部失败",
                                 f"{self.bad_n} 个文件都没压成功。\n"
                                 f"详情见日志：{self.logpath}")

    def open_out(self):
        if not self.out_dir:
            return
        p = Path(self.out_dir)
        if not p.exists():
            messagebox.showinfo("目录还不存在", f"{p}\n还没有产生输出。")
            return
        try:
            os.startfile(str(p))  # noqa: S606
        except Exception:
            self._crash(*sys.exc_info())


def datetime_now() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main() -> int:
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
