# -*- coding: utf-8 -*-
"""
DIT 拷卡校验工具 - 多卡并行校验 GUI。
与 04-Video-Remux 保持统一的 macOS 原生界面风格与原生拖放体验。
"""
from __future__ import annotations

import os
import sys

# 在 macOS 下强制英文环境创建 Tk，避免旧版 Tk 用系统语言生成菜单栏时触发 NSMenuItem 断言崩溃
if sys.platform == "darwin":
    for _k in ("LC_ALL", "LANG", "LC_MESSAGES", "LC_CTYPE"):
        os.environ.setdefault(_k, "en_US.UTF-8")

import collections
import datetime
import queue
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from config_store import load_config, save_config
from version import VERSION

APP_NAME = "DIT 拷卡校验工具"
LOG_DIR = os.path.expanduser("~/Library/Logs/DITCardVerify")


def _fmt_size(b: int) -> str:
    if b < 1024:
        return f"{b} B"
    if b < 1024 ** 2:
        return f"{b / 1024:.1f} KB"
    if b < 1024 ** 3:
        return f"{b / 1024 ** 2:.1f} MB"
    return f"{b / 1024 ** 3:.2f} GB"


def _fmt_speed(bps: float) -> str:
    if bps <= 0:
        return ""
    if bps < 1024 ** 2:
        return f"{bps / 1024:.0f} KB/s"
    if bps < 1024 ** 3:
        return f"{bps / 1024 ** 2:.1f} MB/s"
    return f"{bps / 1024 ** 3:.2f} GB/s"


def _fmt_eta(seconds: float) -> str:
    if seconds < 0 or seconds > 86400 * 7:
        return ""
    secs = int(round(seconds))
    if secs < 60:
        return f"剩余 {secs}s"
    mins, rem_s = divmod(secs, 60)
    if mins < 60:
        return f"剩余 {mins:02d}:{rem_s:02d}"
    hours, rem_m = divmod(mins, 60)
    return f"剩余 {hours:d}:{rem_m:02d}:{rem_s:02d}"


def _post_action_text(post_action: tuple[bool, str] | None) -> str:
    if post_action is None:
        return "未启用"
    ok, detail = post_action
    prefix = "成功" if ok else "失败"
    return f"{prefix} - {detail}" if detail else prefix


def _normalize_dropped_path(path: str) -> str:
    """拖入项若是文件则取其所在目录；规范化路径。"""
    p = os.path.abspath(os.path.expanduser(path.strip()))
    if os.path.isfile(p):
        p = os.path.dirname(p)
    return p


def _open_in_file_manager(path: str, reveal: bool = False) -> bool:
    """在系统文件管理器（macOS Finder）中打开目录或定位文件。"""
    if not path:
        return False
    target = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(target):
        return False
    try:
        if sys.platform == "darwin":
            if reveal and os.path.isfile(target):
                subprocess.Popen(["open", "-R", target])
            else:
                open_dir = target if os.path.isdir(target) else os.path.dirname(target)
                subprocess.Popen(["open", open_dir])
        elif sys.platform == "win32":
            open_dir = target if os.path.isdir(target) else os.path.dirname(target)
            os.startfile(open_dir)  # type: ignore[attr-defined]
        else:
            open_dir = target if os.path.isdir(target) else os.path.dirname(target)
            subprocess.Popen(["xdg-open", open_dir])
        return True
    except OSError:
        return False


class CardTask:
    """单张卡的校验任务：拥有独立工作线程和 UI 行。"""

    _counter = 0

    def __init__(
        self,
        card_path: str,
        target_path: str,
        auto_unmount_on_success: bool,
        allow_target_fallback: bool,
        source_mode: str,
        parent_frame: ttk.Frame,
        root: tk.Tk,
        on_log: callable | None = None,
    ):
        CardTask._counter += 1
        self.task_id = CardTask._counter
        self.card_path = os.path.abspath(card_path)
        self.card_name = os.path.basename(self.card_path.rstrip(os.sep))
        self.target_path = target_path
        self.auto_unmount_on_success = auto_unmount_on_success
        self.allow_target_fallback = allow_target_fallback
        self.source_mode = source_mode
        self.root = root
        self._on_log = on_log

        self._lock = threading.Lock()
        self.stop_flag = False
        self.stage = "扫描卡内文件"
        self.bytes_done = 0
        self.bytes_total = 0
        self.current_file = ""
        self._stage_start = time.monotonic()
        self._speed_samples: collections.deque[tuple[float, int]] = collections.deque()

        self.finished = False
        self.cancelled = False
        self.result_ok: bool | None = None
        self.result_detail = ""
        self.result_data: tuple[dict, object | None, list[str], list[str]] | None = None
        self.error_msg = ""
        self.report_path: str | None = None
        self.post_action: tuple[bool, str] | None = None
        self._ui_finalized = False
        self._worker_thread: threading.Thread | None = None

        self._build_ui(parent_frame)
        self._start_worker()

    # ── UI ────────────────────────────────────────────────────

    def _build_ui(self, parent: ttk.Frame) -> None:
        self.outer = ttk.Frame(parent)
        self.outer.pack(fill=tk.X, pady=(0, 1))
        inner = ttk.Frame(self.outer, padding=(10, 7))
        inner.pack(fill=tk.X)

        row1 = ttk.Frame(inner)
        row1.pack(fill=tk.X)
        self.name_lbl = ttk.Label(row1, text=self.card_name, font=("", 12, "bold"))
        self.name_lbl.pack(side=tk.LEFT)
        mode_tag = "自动监控" if self.source_mode == "auto" else "手动校验"
        ttk.Label(row1, text=f"[{mode_tag}]", foreground="#888").pack(side=tk.LEFT, padx=(6, 0))

        self.cancel_btn = ttk.Button(row1, text="取消", width=6, command=self._cancel)
        self.cancel_btn.pack(side=tk.RIGHT)
        self.detail_btn = ttk.Button(
            row1, text="详情", width=6, command=self._show_detail, state=tk.DISABLED,
        )
        self.detail_btn.pack(side=tk.RIGHT, padx=(0, 4))

        self.pbar = ttk.Progressbar(
            inner, orient=tk.HORIZONTAL, mode="determinate", maximum=100,
        )
        self.pbar.pack(fill=tk.X, pady=(4, 2))

        self.status_var = tk.StringVar(value="扫描卡内文件…")
        self.status_lbl = ttk.Label(inner, textvariable=self.status_var, foreground="#888")
        self.status_lbl.pack(anchor=tk.W)

        self._sep = ttk.Separator(parent, orient=tk.HORIZONTAL)
        self._sep.pack(fill=tk.X)

    def _estimate_speed_bps(
        self,
        bytes_done: int,
        stage_start: float,
        samples: list[tuple[float, int]],
        now: float,
    ) -> float:
        if bytes_done <= 0:
            return 0.0
        if len(samples) >= 2:
            t0, b0 = samples[0]
            t1, b1 = samples[-1]
            dt = t1 - t0
            db = b1 - b0
            if dt >= 0.35 and db > 0:
                return db / dt
        elapsed = now - stage_start
        if elapsed >= 0.35:
            return bytes_done / elapsed
        return 0.0

    def poll_ui(self) -> bool:
        """刷新任务 UI；若本次刚进入终态则返回 True。"""
        if self._ui_finalized:
            return False
        if self.finished:
            self._render_final()
            self._ui_finalized = True
            return True

        with self._lock:
            stage = self.stage
            bytes_done = self.bytes_done
            bytes_total = self.bytes_total
            current_file = self.current_file
            stage_start = self._stage_start
            samples = list(self._speed_samples)

        if stage == "正在安全卸载":
            self.pbar["value"] = 99
            self.status_var.set("校验通过，正在安全卸载…")
            self.status_lbl.configure(foreground="#0078e7")
            return False

        if stage == "比对 MHL 清单":
            self.pbar["value"] = 99
            self.status_var.set("正在比对 MHL 清单…")
            self.status_lbl.configure(foreground="#0078e7")
            return False

        if bytes_total > 0:
            pct = min(99, int(100 * bytes_done / bytes_total))
            self.pbar["value"] = pct
            now = time.monotonic()
            speed = self._estimate_speed_bps(bytes_done, stage_start, samples, now)
            parts = [f"{stage} {pct}%  ({_fmt_size(bytes_done)} / {_fmt_size(bytes_total)})"]
            speed_str = _fmt_speed(speed)
            if speed_str:
                parts.append(speed_str)
                remaining_bytes = max(0, bytes_total - bytes_done)
                eta_str = _fmt_eta(remaining_bytes / speed)
                if eta_str:
                    parts.append(eta_str)
            if current_file:
                parts.append(current_file[:32])
            self.status_var.set("  ·  ".join(parts))
            self.status_lbl.configure(foreground="#0078e7")
        else:
            self.pbar["value"] = 0
            self.status_var.set(f"{stage}…")
            self.status_lbl.configure(foreground="#888")
        return False

    def _emit_log(self, text: str) -> None:
        if self._on_log is not None:
            self._on_log(text)

    def _render_final(self) -> None:
        self.cancel_btn.configure(state=tk.DISABLED)
        if self.error_msg:
            self.pbar["value"] = 0
            self.status_var.set(f"错误: {self.error_msg[:65]}")
            self.status_lbl.configure(foreground="#c0392b")
            self._emit_log(f"  [错误] {self.card_name} — {self.error_msg}")
        elif self.cancelled:
            self.status_var.set("已取消")
            self.status_lbl.configure(foreground="#888")
            self._emit_log(f"  [取消] {self.card_name} — 已取消校验")
        elif self.result_ok is True:
            self.pbar["value"] = 100
            report_info = f" (报告: {os.path.basename(self.report_path)})" if self.report_path else ""
            action_info = ""
            if self.post_action is not None:
                action_info = "，已自动卸载" if self.post_action[0] else "，自动卸载失败"
            self.status_var.set(f"校验通过 ✓{report_info}{action_info}")
            self.status_lbl.configure(foreground="#0a6")
            self.detail_btn.configure(state=tk.NORMAL)
            extra = f" | 自动卸载：{_post_action_text(self.post_action)}" if self.post_action else ""
            self._emit_log(f"  [通过 ✓] {self.card_name} — {self.result_detail}{extra}")
            if self.report_path:
                self._emit_log(f"           报告：{self.report_path}")
        elif self.result_ok is False:
            self.pbar["value"] = 100
            report_info = f" (报告: {os.path.basename(self.report_path)})" if self.report_path else ""
            self.status_var.set(f"未通过 ✗{report_info} — {self.result_detail[:55]}")
            self.status_lbl.configure(foreground="#c0392b")
            self.detail_btn.configure(state=tk.NORMAL)
            self._emit_log(f"  [未通过 ✗] {self.card_name} — {self.result_detail}")
            if self.report_path:
                self._emit_log(f"             报告：{self.report_path}")

    def _show_detail(self) -> None:
        if not self.result_data:
            return
        card_entries, compare_context, missing, mismatched = self.result_data
        reasons = getattr(compare_context, "mismatch_reasons", {}) if compare_context is not None else {}
        if not isinstance(reasons, dict):
            reasons = {}

        win = tk.Toplevel(self.root)
        win.title(f"校验详情 - {self.card_name}")
        win.geometry("780x540")
        win.minsize(640, 420)

        txt = scrolledtext.ScrolledText(win, font=("Menlo", 11), wrap="word")
        txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 6))

        lines: list[str] = []
        lines.append("结果: 校验通过 ✓" if self.result_ok else "结果: 未通过 ✗")
        lines.append(f"卡名: {self.card_name}")
        lines.append(f"卡路径: {self.card_path}")
        lines.append(f"说明: {self.result_detail}")
        if compare_context is not None:
            lines.append(f"比对方式: {getattr(compare_context, 'label', '-')}")
            lines.append(f"比对来源: {getattr(compare_context, 'source_path', '-')}")
        if self.report_path:
            lines.append(f"\n报告文件: {self.report_path}")
        else:
            lines.append("\n报告文件: 未写入（请检查目录权限）")
        lines.append(f"自动卸载: {_post_action_text(self.post_action)}")
        if missing:
            lines.append(f"\n缺失文件 ({len(missing)}): " + ", ".join(missing[:20]))
        if mismatched:
            formatted = [
                f"{m} [{reasons[m]}]" if m in reasons else m
                for m in mismatched[:20]
            ]
            lines.append(f"未通过文件 ({len(mismatched)}): " + ", ".join(formatted))
        if card_entries and compare_context is not None:
            label = getattr(compare_context, "label", "对照")
            compare_entries = getattr(compare_context, "entries", {})
            lines.append(f"\n——— 卡 vs {label} 哈希 (XXH64BE) ———")
            for rel in sorted(card_entries.keys()):
                csize, chash = card_entries[rel]
                ch = chash or "(读卡失败)"
                e = compare_entries.get(rel) if isinstance(compare_entries, dict) else None
                if e is None:
                    exp = "(缺失)"
                elif getattr(e, "xxh64be", None):
                    exp = e.xxh64be
                elif getattr(e, "xxh64le", None):
                    exp = f"(仅小端 xxhash64: {e.xxh64le})"
                else:
                    exp = "(缺少 XXH64BE)"
                ok = bool(e and e.size == csize and e.xxh64be and chash and e.xxh64be == chash)
                mark = "✓" if ok else "✗"
                reason_tag = f"  [{reasons[rel]}]" if (not ok and rel in reasons) else ""
                lines.append(f"{mark}  {rel}{reason_tag}")
                lines.append(f"    卡: {ch}   {label}: {exp}")
        txt.insert("1.0", "\n".join(lines))
        txt.configure(state=tk.DISABLED)

        btn_bar = ttk.Frame(win, padding=(10, 4, 10, 10))
        btn_bar.pack(fill=tk.X)
        open_btn = ttk.Button(
            btn_bar,
            text="打开报告所在目录",
            command=lambda: _open_in_file_manager(self.report_path or "", reveal=True),
            state=tk.NORMAL if self.report_path else tk.DISABLED,
        )
        open_btn.pack(side=tk.LEFT)
        ttk.Button(btn_bar, text="关闭", command=win.destroy).pack(side=tk.RIGHT)

    def destroy_ui(self) -> None:
        self.stop_flag = True
        self.outer.destroy()
        self._sep.destroy()

    def join_worker(self, timeout: float = 0.5) -> None:
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=timeout)

    # ── Worker ────────────────────────────────────────────────

    def _start_worker(self) -> None:
        from verify import run_verify_with_target_root, unmount_volume

        def stage_cb(new_stage: str) -> None:
            now = time.monotonic()
            with self._lock:
                self.stage = new_stage
                self.bytes_done = 0
                self.bytes_total = 0
                self.current_file = ""
                self._stage_start = now
                self._speed_samples.clear()

        def progress_cb(path: str, bytes_done: int, bytes_total: int) -> None:
            now = time.monotonic()
            with self._lock:
                self.bytes_done = bytes_done
                self.bytes_total = bytes_total
                self.current_file = os.path.basename(path)
                self._speed_samples.append((now, bytes_done))
                cutoff = now - 4.0
                while len(self._speed_samples) > 2 and self._speed_samples[0][0] < cutoff:
                    self._speed_samples.popleft()

        def worker() -> None:
            try:
                ok, detail, missing, mismatched, card_entries, compare_context, report_path = (
                    run_verify_with_target_root(
                        self.card_path,
                        self.target_path,
                        media_only=True,
                        progress=progress_cb,
                        send_notification=False,
                        stop_check=lambda: self.stop_flag,
                        allow_target_fallback=self.allow_target_fallback,
                        stage_callback=stage_cb,
                    )
                )
                if self.stop_flag:
                    self.cancelled = True
                    self.result_detail = "已取消"
                else:
                    if ok and self.auto_unmount_on_success:
                        stage_cb("正在安全卸载")
                        action_result = unmount_volume(self.card_path)
                        self.post_action = (action_result.success, action_result.detail)
                    self.result_ok = ok
                    self.result_detail = detail
                    self.result_data = (card_entries, compare_context, missing, mismatched)
                    self.report_path = report_path
            except Exception as e:
                self.error_msg = str(e)
            self.finished = True

        self._worker_thread = threading.Thread(target=worker, daemon=True)
        self._worker_thread.start()

    def _cancel(self) -> None:
        self.stop_flag = True
        self.cancel_btn.configure(state=tk.DISABLED)


# ══════════════════════════════════════════════════════════════
#  主应用（统一 04-Video-Remux 风格）
# ══════════════════════════════════════════════════════════════

class DITVerifyApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.tasks: list[CardTask] = []
        self.msg_queue: queue.Queue[tuple] = queue.Queue()
        self._watch_state: dict[str, object] = {
            "watching": False,
            "session": 0,
            "stop_event": None,
            "thread": None,
        }
        self._tick_after_id: str | None = None

        if sys.platform == "darwin" and getattr(tk, "TkVersion", 0) < 8.6:
            root.title("DIT Card Verify")
        else:
            root.title(f"{APP_NAME}  v{VERSION}  ·  DIT Card Verify")
        root.geometry("960x720")
        root.minsize(840, 580)

        self._build_app_menu(root)

        self.style = ttk.Style()
        try:
            available = self.style.theme_names()
            for pref in ("aqua", "clam", "vista", "default"):
                if pref in available:
                    self.style.theme_use(pref)
                    break
        except Exception:
            pass

        cfg = load_config()
        self.target_var = tk.StringVar(value=str(cfg.get("target_path", "")))
        self.card_var = tk.StringVar(value="")
        self.mode_var = tk.StringVar(value="auto")
        self.auto_unmount_var = tk.BooleanVar(value=bool(cfg.get("auto_unmount", True)))
        self.allow_target_fallback_var = tk.BooleanVar(value=bool(cfg.get("allow_target_fallback", True)))
        self.status_var = tk.StringVar(value="就绪")
        self.task_summary_var = tk.StringVar(value="任务：0")
        self._status_labels: list[ttk.Label] = []

        self._build_ui()
        self._poll_loop()

        self._log(f"{APP_NAME} v{VERSION} 已就绪（默认自动模式；扫描格式：MOV / MP4 / MXF / WAV / MP3）。")
        if self.target_var.get().strip():
            self._log(f"已恢复上次目标路径：{self.target_var.get().strip()}")
        else:
            self._log("请选择或拖入目标路径，然后开始监控新卡，或切换到「手动校验」分页。")

    # ── 菜单栏 ────────────────────────────────────────────────

    def _build_app_menu(self, root: tk.Tk) -> None:
        try:
            menubar = tk.Menu(root)
            app_menu = tk.Menu(menubar, tearoff=0)
            app_menu.add_command(label=f"关于 {APP_NAME}", command=self._show_about)
            app_menu.add_command(label="打开报告目录", command=self._open_report_dir)
            app_menu.add_command(label="打开日志目录", command=self._open_log_dir)
            app_menu.add_separator()
            app_menu.add_command(label="退出", command=self.on_close)
            menubar.add_cascade(label=APP_NAME, menu=app_menu)

            help_menu = tk.Menu(menubar, tearoff=0)
            help_menu.add_command(label="打开报告目录", command=self._open_report_dir)
            help_menu.add_command(label="打开日志目录", command=self._open_log_dir)
            help_menu.add_separator()
            help_menu.add_command(label=f"关于 {APP_NAME}", command=self._show_about)
            menubar.add_cascade(label="帮助", menu=help_menu)
            root.config(menu=menubar)
        except Exception:
            pass

    def _show_about(self) -> None:
        messagebox.showinfo(
            "关于",
            f"{APP_NAME}\n"
            f"DIT Card Verify\n\n"
            f"版本：v{VERSION}\n"
            f"算法：XXH64BE（兼容 Hedge MHL 1.x / ASC MHL 2.0）\n"
            f"扫描格式：MOV / MP4 / MXF / WAV / MP3\n\n"
            f"日志目录：{LOG_DIR}",
        )

    @staticmethod
    def _open_report_dir() -> None:
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        desktop_today = os.path.join(os.path.expanduser("~/Desktop"), today)
        fallback_today = os.path.join(LOG_DIR, "reports", today)
        for cand in (
            desktop_today,
            fallback_today,
            os.path.join(LOG_DIR, "reports"),
            os.path.expanduser("~/Desktop"),
        ):
            if os.path.isdir(cand):
                _open_in_file_manager(cand)
                return
        messagebox.showinfo("报告目录", f"报告默认保存在：\n{desktop_today}")

    @staticmethod
    def _open_log_dir() -> None:
        os.makedirs(LOG_DIR, exist_ok=True)
        if not _open_in_file_manager(LOG_DIR):
            messagebox.showinfo("日志目录", f"日志目录位于：\n{LOG_DIR}")

    # ── 配置持久化 ────────────────────────────────────────────

    def _persist_config(self) -> None:
        save_config(
            {
                "target_path": self.target_var.get().strip(),
                "mode": self.mode_var.get(),
                "auto_unmount": bool(self.auto_unmount_var.get()),
                "allow_target_fallback": bool(self.allow_target_fallback_var.get()),
            }
        )

    # ── 主界面布局（分页参考 02-mediascan，底色与风格统一 03/04） ──

    def _native_bg(self) -> str:
        """返回与当前系统（浅色/深色模式）完全一致的原生窗口底色。"""
        if sys.platform == "darwin":
            return "systemWindowBackgroundColor"
        return self.style.lookup("TFrame", "background") or "#f0f0f0"

    def _build_ui(self) -> None:
        native_bg = self._native_bg()
        try:
            self.root.configure(background=native_bg)
        except tk.TclError:
            pass

        # 顶层使用 ttk.Frame 包裹，避免 tk.Tk 原始底色在边距处露白/色差（与 02/03 一致）
        main_frame = ttk.Frame(self.root, padding=(10, 8))
        main_frame.pack(fill="both", expand=True)

        # 顶部分页：自动监控（默认）/ 手动校验
        self.notebook = ttk.Notebook(main_frame)
        self.notebook.pack(fill="x", pady=(0, 8))

        self.auto_tab = ttk.Frame(self.notebook, padding=(10, 8))
        self.manual_tab = ttk.Frame(self.notebook, padding=(10, 8))
        self.notebook.add(self.auto_tab, text="自动监控")
        self.notebook.add(self.manual_tab, text="手动校验")
        self.notebook.select(self.auto_tab)

        self._build_auto_tab(self.auto_tab)
        self._build_manual_tab(self.manual_tab)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed, add="+")

        # 启用原生 macOS 拖放（延迟挂载，不阻塞 UI）
        self.root.after(150, self._setup_drop)

        # ③ 校验任务（共享任务区，切换分页时仍可实时查看所有进行中的卡）
        list_frame = ttk.LabelFrame(main_frame, text="③ 校验任务", padding=(8, 6))
        list_frame.pack(fill="both", expand=True, pady=(0, 8))

        bar = ttk.Frame(list_frame)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Label(bar, textvariable=self.task_summary_var).pack(side="left")
        ttk.Label(
            bar,
            text="支持多卡并行校验 · 完成后可点击「详情」查看哈希与报告",
            foreground="#888",
        ).pack(side="right")

        self.list_outer = ttk.Frame(list_frame)
        self.list_outer.pack(fill="both", expand=True)

        canvas_kwargs: dict[str, object] = {
            "highlightthickness": 0,
            "borderwidth": 0,
            "height": 200,
        }
        try:
            self.canvas = tk.Canvas(self.list_outer, bg=native_bg, **canvas_kwargs)
        except tk.TclError:
            self.canvas = tk.Canvas(self.list_outer, **canvas_kwargs)
        vsb = ttk.Scrollbar(self.list_outer, orient="vertical", command=self.canvas.yview)
        self.card_frame = ttk.Frame(self.canvas)
        self.card_frame.bind(
            "<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self._cw = self.canvas.create_window((0, 0), window=self.card_frame, anchor="nw", tags="cf")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(self._cw, width=e.width))
        self.canvas.configure(yscrollcommand=vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.root.bind("<MouseWheel>", self._on_root_mousewheel)

        self.placeholder = ttk.Label(
            self.card_frame,
            text=(
                "\n暂无校验任务\n\n"
                "自动监控：选择或拖入「目标路径」后点击「开始监控」，插入新卡即自动校验\n"
                "手动校验：切换到「手动校验」分页，拖入「素材卡路径」与「目标路径」后点击「开始校验」\n"
            ),
            foreground="#888",
            justify="center",
        )
        self.placeholder.pack(pady=36)

        # 日志
        log_frame = ttk.LabelFrame(main_frame, text="日志", padding=(6, 4))
        log_frame.pack(fill="both", expand=False)
        self.log = scrolledtext.ScrolledText(
            log_frame,
            height=6,
            state="disabled",
            wrap="word",
            font=("Menlo", 11),
            highlightthickness=0,
        )
        self.log.pack(fill="both", expand=True)

    def _build_auto_tab(self, parent: ttk.Frame) -> None:
        path_frame = ttk.LabelFrame(parent, text="① 目标路径", padding=(8, 6))
        path_frame.pack(fill="x", pady=(0, 8))

        ttk.Label(path_frame, text="目标路径：").grid(row=0, column=0, sticky="w", padx=(2, 4), pady=4)
        self.auto_target_entry = ttk.Entry(path_frame, textvariable=self.target_var, width=76)
        self.auto_target_entry.grid(row=0, column=1, sticky="ew", padx=4)
        self.auto_target_entry.bind("<FocusOut>", lambda _e: self._persist_config())
        self.auto_target_entry.bind("<Return>", lambda _e: self._persist_config())
        ttk.Button(path_frame, text="浏览…", command=self._pick_target).grid(row=0, column=2, padx=(4, 2))

        ttk.Label(
            path_frame,
            text="提示：可将目标文件夹直接拖入路径栏；插入新卡后自动按「目标路径/卡名」优先匹配 MHL",
            foreground="#888",
        ).grid(row=1, column=1, sticky="w", padx=4, pady=(2, 2))
        path_frame.columnconfigure(1, weight=1)

        opt_frame = ttk.LabelFrame(parent, text="② 监控选项", padding=(8, 6))
        opt_frame.pack(fill="x", pady=(0, 8))

        ttk.Checkbutton(
            opt_frame,
            text="校验通过后自动退卡",
            variable=self.auto_unmount_var,
            command=self._persist_config,
        ).grid(row=0, column=0, sticky="w", padx=(2, 18), pady=2)
        ttk.Checkbutton(
            opt_frame,
            text="无 MHL 时检查目标目录对应文件",
            variable=self.allow_target_fallback_var,
            command=self._persist_config,
        ).grid(row=0, column=1, sticky="w", padx=(0, 18), pady=2)
        ttk.Label(
            opt_frame,
            text="扫描格式：MOV / MP4 / MXF / WAV / MP3",
            foreground="#888",
        ).grid(row=0, column=2, sticky="w", padx=8, pady=2)

        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill="x")
        self.watch_btn = ttk.Button(btn_frame, text="开始监控", command=self._toggle_watch)
        self.watch_btn.pack(side="left", padx=(0, 6))
        ttk.Button(btn_frame, text="打开目标文件夹", command=self._open_target_dir).pack(side="left", padx=5)
        ttk.Button(btn_frame, text="清除已完成", command=self._clear_done).pack(side="left", padx=5)
        lbl = ttk.Label(btn_frame, textvariable=self.status_var, foreground="#0a6")
        lbl.pack(side="right", padx=6)
        self._status_labels.append(lbl)

    def _build_manual_tab(self, parent: ttk.Frame) -> None:
        path_frame = ttk.LabelFrame(parent, text="① 选择路径", padding=(8, 6))
        path_frame.pack(fill="x", pady=(0, 8))

        ttk.Label(path_frame, text="素材卡路径：").grid(row=0, column=0, sticky="w", padx=(2, 4), pady=4)
        self.manual_card_entry = ttk.Entry(path_frame, textvariable=self.card_var, width=76)
        self.manual_card_entry.grid(row=0, column=1, sticky="ew", padx=4)
        self.manual_card_entry.bind("<Return>", lambda _e: self._start_manual_card())
        ttk.Button(path_frame, text="浏览…", command=self._pick_card).grid(row=0, column=2, padx=(4, 2))

        ttk.Label(path_frame, text="目标路径：").grid(row=1, column=0, sticky="w", padx=(2, 4), pady=4)
        self.manual_target_entry = ttk.Entry(path_frame, textvariable=self.target_var, width=76)
        self.manual_target_entry.grid(row=1, column=1, sticky="ew", padx=4)
        self.manual_target_entry.bind("<FocusOut>", lambda _e: self._persist_config())
        self.manual_target_entry.bind("<Return>", lambda _e: self._persist_config())
        ttk.Button(path_frame, text="浏览…", command=self._pick_target).grid(row=1, column=2, padx=(4, 2))

        ttk.Label(
            path_frame,
            text="提示：可将文件夹直接拖入上方路径栏；校验时按「目标路径/卡名」优先匹配 MHL 清单",
            foreground="#888",
        ).grid(row=2, column=1, sticky="w", padx=4, pady=(2, 2))
        path_frame.columnconfigure(1, weight=1)

        opt_frame = ttk.LabelFrame(parent, text="② 校验选项", padding=(8, 6))
        opt_frame.pack(fill="x", pady=(0, 8))

        ttk.Checkbutton(
            opt_frame,
            text="无 MHL 时检查目标目录对应文件",
            variable=self.allow_target_fallback_var,
            command=self._persist_config,
        ).grid(row=0, column=0, sticky="w", padx=(2, 18), pady=2)
        ttk.Label(
            opt_frame,
            text="扫描格式：MOV / MP4 / MXF / WAV / MP3",
            foreground="#888",
        ).grid(row=0, column=1, sticky="w", padx=8, pady=2)

        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill="x")
        self.start_btn = ttk.Button(btn_frame, text="开始校验", command=self._start_manual_card)
        self.start_btn.pack(side="left", padx=(0, 6))
        ttk.Button(btn_frame, text="打开目标文件夹", command=self._open_target_dir).pack(side="left", padx=5)
        ttk.Button(btn_frame, text="清除已完成", command=self._clear_done).pack(side="left", padx=5)
        lbl = ttk.Label(btn_frame, textvariable=self.status_var, foreground="#0a6")
        lbl.pack(side="right", padx=6)
        self._status_labels.append(lbl)

    def _on_tab_changed(self, _event: tk.Event | None = None) -> None:
        current = self.notebook.select()
        self.mode_var.set("auto" if current == str(self.auto_tab) else "manual")
        self._persist_config()
        try:
            import drop_target
            self.root.after_idle(drop_target.sync_all)
        except Exception:
            pass

    def _on_root_mousewheel(self, event: tk.Event) -> None:
        """仅在鼠标悬停于主窗口任务列表区域且列表可滚动时响应，不污染日志与弹窗。"""
        try:
            lx = self.list_outer.winfo_rootx()
            ly = self.list_outer.winfo_rooty()
            lw = self.list_outer.winfo_width()
            lh = self.list_outer.winfo_height()
        except tk.TclError:
            return
        if not (lx <= event.x_root <= lx + lw and ly <= event.y_root <= ly + lh):
            return
        y0, y1 = self.canvas.yview()
        if y0 <= 0.0 and y1 >= 1.0:
            return
        delta = getattr(event, "delta", 0)
        if delta:
            self.canvas.yview_scroll(-1 if delta > 0 else 1, "units")

    # ── 原生拖放 ──────────────────────────────────────────────

    def _setup_drop(self) -> None:
        """为自动/手动分页中的所有路径栏启用 macOS 原生拖放。"""
        try:
            import drop_target
        except Exception as e:
            self._log(f"（原生拖放不可用：{e}）")
            return

        def make_drop(role: str):
            def cb(path: str) -> None:
                # 原生回调位于 AppKit/ctypes 临时线程状态，绝不直接调用 Tk，仅入队。
                try:
                    p = _normalize_dropped_path(path)
                    self.msg_queue.put((f"{role}_drop", p))
                except Exception:
                    pass
            return cb

        ok1 = drop_target.enable_drop(self.root, self.auto_target_entry, make_drop("target"))
        ok2 = drop_target.enable_drop(self.root, self.manual_card_entry, make_drop("card"))
        ok3 = drop_target.enable_drop(self.root, self.manual_target_entry, make_drop("target"))
        if ok1 or ok2 or ok3:
            self.root.after_idle(drop_target.sync_all)
            self._log("拖放已启用：可直接将文件夹拖入「素材卡路径」或「目标路径」栏。")

    # ── 路径与按钮交互 ────────────────────────────────────────

    def _pick_target(self) -> None:
        initial = self.target_var.get().strip()
        kwargs: dict[str, object] = {"title": "选择目标根路径（其下应有与卡同名的文件夹）"}
        if initial and os.path.isdir(initial):
            kwargs["initialdir"] = initial
        p = filedialog.askdirectory(**kwargs)
        if p:
            self.target_var.set(p)
            self._persist_config()
            self._log(f"已选择目标路径：{p}")

    def _pick_card(self) -> None:
        initial = self.card_var.get().strip()
        kwargs: dict[str, object] = {"title": "选择素材卡路径"}
        if initial and os.path.isdir(initial):
            kwargs["initialdir"] = initial
        elif os.path.isdir("/Volumes"):
            kwargs["initialdir"] = "/Volumes"
        p = filedialog.askdirectory(**kwargs)
        if p:
            self.card_var.set(p)
            self._log(f"已选择素材卡路径：{p}")

    def _open_target_dir(self) -> None:
        dst = os.path.expanduser(self.target_var.get().strip())
        if not dst:
            messagebox.showinfo("提示", "尚未设置目标路径。")
            return
        if not os.path.isdir(dst):
            messagebox.showinfo("提示", f"目标路径不存在：\n{dst}")
            return
        _open_in_file_manager(dst)

    def _hide_placeholder(self) -> None:
        try:
            self.placeholder.pack_forget()
        except tk.TclError:
            pass

    def _start_manual_card(self) -> None:
        target = os.path.expanduser(self.target_var.get().strip())
        if not target or not os.path.isdir(target):
            messagebox.showwarning("提示", "请先选择有效的目标路径。")
            return
        card = os.path.expanduser(self.card_var.get().strip())
        if not card:
            self._pick_card()
            card = os.path.expanduser(self.card_var.get().strip())
        if not card:
            return
        if not os.path.isdir(card):
            messagebox.showwarning("提示", f"素材卡路径不存在或不是文件夹：\n{card}")
            return
        self._add_card(
            card_path=card,
            auto_unmount_on_success=False,
            allow_target_fallback=None,
            source_mode="manual",
            silent_if_running=False,
        )

    def _add_card(
        self,
        card_path: str,
        auto_unmount_on_success: bool = False,
        allow_target_fallback: bool | None = None,
        source_mode: str = "manual",
        silent_if_running: bool = False,
    ) -> None:
        target = os.path.expanduser(self.target_var.get().strip())
        if not target or not os.path.isdir(target):
            if not silent_if_running:
                messagebox.showwarning("提示", "请先选择有效的目标路径。")
            return
        abs_path = os.path.abspath(card_path)
        if not os.path.isdir(abs_path):
            return
        for t in self.tasks:
            if t.card_path == abs_path and not t.finished:
                if not silent_if_running:
                    messagebox.showinfo("提示", f"{t.card_name} 正在校验中。")
                return
        effective_fallback = (
            bool(self.allow_target_fallback_var.get())
            if allow_target_fallback is None
            else bool(allow_target_fallback)
        )
        self._persist_config()
        self._hide_placeholder()
        task = CardTask(
            abs_path,
            target,
            auto_unmount_on_success,
            effective_fallback,
            source_mode,
            self.card_frame,
            self.root,
            on_log=self._log,
        )
        self.tasks.append(task)
        self._log(f"开始校验：{task.card_name}（{abs_path}）")
        self._refresh_summary_and_status()

    def _clear_done(self) -> None:
        removed = [t for t in self.tasks if t.finished]
        for t in removed:
            t.destroy_ui()
            self.tasks.remove(t)
        if not self.tasks:
            self.placeholder.pack(pady=36)
        self._refresh_summary_and_status()

    # ── 自动监控 ──────────────────────────────────────────────

    def _stop_watch(self, log_stop: bool = True) -> None:
        was_watching = bool(self._watch_state["watching"])
        self._watch_state["session"] = int(self._watch_state["session"]) + 1  # type: ignore[arg-type]
        stop_ev = self._watch_state.get("stop_event")
        if isinstance(stop_ev, threading.Event):
            stop_ev.set()
        self._watch_state["stop_event"] = None
        self._watch_state["watching"] = False
        self.watch_btn.configure(text="开始监控")
        if was_watching and log_stop:
            self._log("已停止自动监控。")
        self._refresh_summary_and_status()

    def _toggle_watch(self) -> None:
        if self._watch_state["watching"]:
            self._stop_watch()
            return
        target = os.path.expanduser(self.target_var.get().strip())
        if not target or not os.path.isdir(target):
            messagebox.showwarning("提示", "请先选择有效的目标路径。")
            return
        self._persist_config()

        prev_thread = self._watch_state.get("thread")
        if isinstance(prev_thread, threading.Thread) and prev_thread.is_alive():
            prev_ev = self._watch_state.get("stop_event")
            if isinstance(prev_ev, threading.Event):
                prev_ev.set()
            prev_thread.join(timeout=0.2)

        session_id = int(self._watch_state["session"]) + 1  # type: ignore[arg-type]
        stop_event = threading.Event()
        self._watch_state["session"] = session_id
        self._watch_state["stop_event"] = stop_event
        self._watch_state["watching"] = True
        self.watch_btn.configure(text="停止监控")
        self._log(f"开始监控 /Volumes，插入新卡后将按「{target}/<卡名>」自动校验…")
        self._refresh_summary_and_status()

        target_snapshot = target

        def watcher() -> None:
            from verify import list_volumes

            exclude = [target_snapshot]
            seen = set(list_volumes(exclude_paths=exclude))
            while not stop_event.wait(2.0):
                current = set(list_volumes(exclude_paths=exclude))
                new_vols = sorted(current - seen)
                seen = current
                if not new_vols:
                    continue
                if stop_event.wait(1.2):
                    break
                for v in new_vols:
                    if stop_event.is_set():
                        break
                    if os.path.isdir(v):
                        self.msg_queue.put(("new_card", session_id, v))
            self.msg_queue.put(("watch_ended", session_id, None))

        th = threading.Thread(target=watcher, daemon=True)
        self._watch_state["thread"] = th
        th.start()

    # ── 日志与主线程轮询 ──────────────────────────────────────

    def _log(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.msg_queue.put(("log", f"[{ts}] {msg}"))

    def _refresh_summary_and_status(self) -> None:
        total = len(self.tasks)
        running = sum(1 for t in self.tasks if not t.finished)
        passed = sum(1 for t in self.tasks if t.finished and t.result_ok is True)
        failed = sum(1 for t in self.tasks if t.finished and (t.result_ok is False or bool(t.error_msg)))
        self.task_summary_var.set(f"任务：共 {total}  ·  进行中 {running}  ·  通过 {passed}  ·  未通过 {failed}")

        if running > 0:
            watch_hint = "（监控中）" if self._watch_state["watching"] else ""
            self.status_var.set(f"校验中：{running} 张卡{watch_hint}")
            color = "#0078e7"
        elif self._watch_state["watching"]:
            self.status_var.set("监控中（等待新卡）")
            color = "#0a6"
        else:
            self.status_var.set("就绪")
            color = "#0a6"
        for lbl in self._status_labels:
            lbl.configure(foreground=color)

    def _drain_queue(self) -> None:
        current_session = int(self._watch_state["session"])  # type: ignore[arg-type]
        for _ in range(200):
            try:
                item = self.msg_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "log":
                self.log.configure(state="normal")
                self.log.insert("end", item[1] + "\n")
                self.log.see("end")
                self.log.configure(state="disabled")
            elif kind == "target_drop":
                path = item[1]
                self.target_var.set(path)
                self._persist_config()
                self._log(f"已拖入目标路径：{path}")
            elif kind == "card_drop":
                path = item[1]
                self.card_var.set(path)
                self._log(f"已拖入素材卡路径：{path}（点击「开始校验」即可校验）")
            elif kind == "new_card":
                sess, vol = item[1], item[2]
                if sess != current_session:
                    continue
                self._log(f"检测到新卡插入：{vol}")
                self._add_card(
                    card_path=vol,
                    auto_unmount_on_success=bool(self.auto_unmount_var.get()),
                    allow_target_fallback=bool(self.allow_target_fallback_var.get()),
                    source_mode="auto",
                    silent_if_running=True,
                )
            elif kind == "watch_ended":
                sess = item[1]
                if sess != current_session:
                    continue
                self._watch_state["watching"] = False
                self.watch_btn.configure(text="开始监控")
                self._refresh_summary_and_status()

    def _poll_loop(self) -> None:
        self._drain_queue()
        any_finalized = False
        for t in self.tasks:
            if t.poll_ui():
                any_finalized = True
        if any_finalized:
            self._refresh_summary_and_status()
        self._tick_after_id = self.root.after(150, self._poll_loop)

    # ── 优雅关闭 ──────────────────────────────────────────────

    def on_close(self) -> None:
        running_tasks = [t for t in self.tasks if not t.finished]
        if running_tasks:
            ok = messagebox.askyesno(
                "确认退出",
                f"当前有 {len(running_tasks)} 个校验任务正在运行，确定要停止并退出吗？",
            )
            if not ok:
                return
        self._persist_config()
        self._stop_watch(log_stop=False)
        if self._tick_after_id is not None:
            try:
                self.root.after_cancel(self._tick_after_id)
            except tk.TclError:
                pass
            self._tick_after_id = None
        for t in self.tasks:
            t.stop_flag = True
        watch_thread = self._watch_state.get("thread")
        if isinstance(watch_thread, threading.Thread) and watch_thread.is_alive():
            watch_thread.join(timeout=0.4)
        deadline = time.monotonic() + 0.8
        for t in running_tasks:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            t.join_worker(timeout=min(0.3, rem))
        self.root.destroy()


def run_gui() -> None:
    root = tk.Tk()
    app = DITVerifyApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    run_gui()
    sys.exit(0)
