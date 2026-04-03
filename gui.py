# -*- coding: utf-8 -*-
"""
DIT 卡校验 - 多卡并行校验 GUI（类 Hedge 风格）。
每张卡独立线程、独立进度条与取消按钮，主线程定时器刷新 UI。
"""
from __future__ import annotations

import os
import sys

# 在 macOS 下强制英文环境创建 Tk，避免 Tk 用系统语言生成菜单栏时触发 NSMenuItem 断言崩溃
if sys.platform == "darwin":
    for _k in ("LC_ALL", "LANG", "LC_MESSAGES", "LC_CTYPE"):
        os.environ.setdefault(_k, "en_US.UTF-8")

import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk


def _fmt_size(b: int) -> str:
    if b < 1024:
        return f"{b} B"
    if b < 1024 ** 2:
        return f"{b / 1024:.1f} KB"
    if b < 1024 ** 3:
        return f"{b / 1024 ** 2:.1f} MB"
    return f"{b / 1024 ** 3:.2f} GB"


def _post_action_text(post_action: tuple[bool, str] | None) -> str:
    if post_action is None:
        return "未启用"
    ok, detail = post_action
    prefix = "成功" if ok else "失败"
    return f"{prefix} - {detail}" if detail else prefix


class CardTask:
    """单张卡的校验任务：拥有独立工作线程和 UI 行。"""

    _counter = 0

    def __init__(
        self,
        card_path: str,
        target_path: str,
        auto_unmount_on_success: bool,
        allow_target_fallback: bool,
        parent_frame: ttk.Frame,
        root: tk.Tk,
    ):
        CardTask._counter += 1
        self.task_id = CardTask._counter
        self.card_path = os.path.abspath(card_path)
        self.card_name = os.path.basename(self.card_path.rstrip(os.sep))
        self.target_path = target_path
        self.auto_unmount_on_success = auto_unmount_on_success
        self.allow_target_fallback = allow_target_fallback
        self.root = root

        self.stop_flag = False
        self.bytes_done = 0
        self.bytes_total = 0
        self.current_file = ""
        self.finished = False
        self.cancelled = False
        self.result_ok: bool | None = None
        self.result_detail = ""
        self.result_data: tuple[dict, object | None, list[str], list[str]] | None = None
        self.error_msg = ""
        self.report_path: str | None = None
        self.post_action: tuple[bool, str] | None = None
        self._ui_finalized = False

        self._build_ui(parent_frame)
        self._start_worker()

    # ── UI ────────────────────────────────────────────────────

    def _build_ui(self, parent: ttk.Frame) -> None:
        self.outer = ttk.Frame(parent)
        self.outer.pack(fill=tk.X, pady=(0, 1))
        inner = ttk.Frame(self.outer, padding=(10, 8))
        inner.pack(fill=tk.X)

        row1 = ttk.Frame(inner)
        row1.pack(fill=tk.X)
        self.name_lbl = ttk.Label(row1, text=self.card_name, font=("", 13, "bold"))
        self.name_lbl.pack(side=tk.LEFT)
        self.cancel_btn = ttk.Button(row1, text="取消", width=5, command=self._cancel)
        self.cancel_btn.pack(side=tk.RIGHT)
        self.detail_btn = ttk.Button(
            row1, text="详情", width=5, command=self._show_detail, state=tk.DISABLED,
        )
        self.detail_btn.pack(side=tk.RIGHT, padx=(0, 4))

        self.pbar = ttk.Progressbar(
            inner, orient=tk.HORIZONTAL, mode="determinate", maximum=100,
        )
        self.pbar.pack(fill=tk.X, pady=(4, 2))

        self.status_var = tk.StringVar(value="扫描文件列表…")
        self.status_lbl = ttk.Label(inner, textvariable=self.status_var, foreground="gray")
        self.status_lbl.pack(anchor=tk.W)

        self._sep = ttk.Separator(parent, orient=tk.HORIZONTAL)
        self._sep.pack(fill=tk.X)

    def poll_ui(self) -> None:
        if self._ui_finalized:
            return
        if self.finished:
            self._render_final()
            self._ui_finalized = True
            return
        if self.bytes_total > 0:
            pct = min(99, int(100 * self.bytes_done / self.bytes_total))
            self.pbar["value"] = pct
            self.status_var.set(
                f"{pct}%  ({_fmt_size(self.bytes_done)} / {_fmt_size(self.bytes_total)})  "
                f"{self.current_file[:35]}"
            )
            self.status_lbl.configure(foreground="#0078e7")

    def _render_final(self) -> None:
        self.cancel_btn.configure(state=tk.DISABLED)
        if self.error_msg:
            self.pbar["value"] = 0
            self.status_var.set(f"错误: {self.error_msg[:60]}")
            self.status_lbl.configure(foreground="red")
        elif self.cancelled:
            self.status_var.set("已取消")
            self.status_lbl.configure(foreground="gray")
        elif self.result_ok is True:
            self.pbar["value"] = 100
            report_info = f" (报告: {os.path.basename(self.report_path)})" if self.report_path else ""
            action_info = ""
            if self.post_action is not None:
                action_info = "，已自动卸载" if self.post_action[0] else "，自动卸载失败"
            self.status_var.set(f"校验通过 ✓{report_info}{action_info}")
            self.status_lbl.configure(foreground="green")
            self.detail_btn.configure(state=tk.NORMAL)
        elif self.result_ok is False:
            self.pbar["value"] = 100
            report_info = f" (报告: {os.path.basename(self.report_path)})" if self.report_path else ""
            self.status_var.set(f"未通过 ✗{report_info} — {self.result_detail[:40]}")
            self.status_lbl.configure(foreground="red")
            self.detail_btn.configure(state=tk.NORMAL)

    def _show_detail(self) -> None:
        if not self.result_data:
            return
        card_entries, compare_context, missing, mismatched = self.result_data
        win = tk.Toplevel(self.root)
        win.title(f"Detail - {self.card_name}")
        win.geometry("750x500")
        txt = scrolledtext.ScrolledText(win, font=("Menlo", 11))
        txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        lines: list[str] = []
        if self.result_ok:
            lines.append("结果: 校验通过 ✓")
        else:
            lines.append("结果: 未通过 ✗")
        lines.append(f"说明: {self.result_detail}")
        if compare_context is not None:
            lines.append(f"比对方式: {getattr(compare_context, 'label', '-')}")
            lines.append(f"比对来源: {getattr(compare_context, 'source_path', '-')}")
        if self.report_path:
            lines.append(f"\n报告文件: {self.report_path}")
        lines.append(f"自动卸载: {_post_action_text(self.post_action)}")
        if missing:
            lines.append(f"\n缺失/不一致 ({len(missing)}): " + ", ".join(missing[:20]))
        if mismatched:
            lines.append(
                f"哈希/大小不一致 ({len(mismatched)}): " + ", ".join(mismatched[:20])
            )
        if card_entries and compare_context is not None:
            label = getattr(compare_context, "label", "对照")
            compare_entries = getattr(compare_context, "entries", {})
            lines.append(f"\n——— 卡 vs {label} 哈希 (XXH64BE) ———")
            for rel in sorted(card_entries.keys()):
                csize, chash = card_entries[rel]
                ch = chash or "-"
                e = compare_entries.get(rel) if isinstance(compare_entries, dict) else None
                exp = (e.xxh64be or "-") if e else "-"
                ok = e and e.size == csize and e.xxh64be and chash and e.xxh64be == chash
                mark = "✓" if ok else "✗"
                lines.append(f"{mark}  {rel}")
                lines.append(f"    卡: {ch}   {label}: {exp}")
        txt.insert("1.0", "\n".join(lines))
        txt.configure(state=tk.DISABLED)

    def destroy_ui(self) -> None:
        self.stop_flag = True
        self.outer.destroy()
        self._sep.destroy()

    # ── Worker ────────────────────────────────────────────────

    def _start_worker(self) -> None:
        from verify import run_verify_with_target_root, unmount_volume

        def worker() -> None:
            def progress_cb(path: str, bytes_done: int, bytes_total: int) -> None:
                self.bytes_done = bytes_done
                self.bytes_total = bytes_total
                self.current_file = os.path.basename(path)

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
                    )
                )
                if self.stop_flag:
                    self.cancelled = True
                    self.result_detail = "已取消"
                else:
                    if ok and self.auto_unmount_on_success:
                        action_result = unmount_volume(self.card_path)
                        self.post_action = (action_result.success, action_result.detail)
                    self.result_ok = ok
                    self.result_detail = detail
                    self.result_data = (card_entries, compare_context, missing, mismatched)
                    self.report_path = report_path
            except Exception as e:
                self.error_msg = str(e)
            self.finished = True

        threading.Thread(target=worker, daemon=True).start()

    def _cancel(self) -> None:
        self.stop_flag = True
        self.cancel_btn.configure(state=tk.DISABLED)


# ══════════════════════════════════════════════════════════════
#  主界面
# ══════════════════════════════════════════════════════════════

def run_gui() -> None:
    root = tk.Tk()
    # 主窗口标题必须为 ASCII，否则 macOS 下 Tk 创建菜单栏时会崩溃 (NSMenuItem)
    root.title("DIT Card Verify")
    root.minsize(620, 500)
    root.geometry("720x620")

    target_var = tk.StringVar(value="")
    mode_var = tk.StringVar(value="auto")
    auto_unmount_var = tk.BooleanVar(value=True)
    allow_target_fallback_var = tk.BooleanVar(value=False)
    watch_stop_flag = [False]
    watching = [False]
    tasks: list[CardTask] = []

    # ═══ 顶部区域 ═══
    top = ttk.Frame(root, padding=(12, 8, 12, 0))
    top.pack(fill=tk.X)

    tf = ttk.Frame(top)
    tf.pack(fill=tk.X)
    ttk.Label(tf, text="目标路径:").pack(side=tk.LEFT)
    target_entry = ttk.Entry(tf, textvariable=target_var)
    target_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

    def choose_target() -> None:
        p = filedialog.askdirectory(title="选择目标根路径（其下应有与卡同名的文件夹）")
        if p:
            target_var.set(p)

    ttk.Button(tf, text="选择…", command=choose_target).pack(side=tk.LEFT)

    bf = ttk.Frame(top)
    bf.pack(fill=tk.X, pady=(6, 4))
    ttk.Radiobutton(
        bf, text="手动", variable=mode_var, value="manual",
        command=lambda: on_mode_change(),
    ).pack(side=tk.LEFT, padx=(0, 8))
    add_btn = ttk.Button(bf, text="添加卡…")
    add_btn.pack(side=tk.LEFT, padx=(0, 30))
    ttk.Radiobutton(
        bf, text="自动", variable=mode_var, value="auto",
        command=lambda: on_mode_change(),
    ).pack(side=tk.LEFT, padx=(0, 8))
    watch_btn = ttk.Button(bf, text="开始监控")
    watch_btn.pack(side=tk.LEFT, padx=(0, 8))
    clear_btn = ttk.Button(bf, text="清除已完成")
    clear_btn.pack(side=tk.LEFT, padx=(24, 8))
    settings_btn = ttk.Button(bf, text="设置")
    settings_btn.pack(side=tk.RIGHT)

    ttk.Separator(root, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=2)

    # ═══ 可滚动卡列表 ═══
    list_outer = ttk.Frame(root)
    list_outer.pack(fill=tk.BOTH, expand=True)

    canvas = tk.Canvas(list_outer, highlightthickness=0, borderwidth=0)
    vsb = ttk.Scrollbar(list_outer, orient=tk.VERTICAL, command=canvas.yview)
    card_frame = ttk.Frame(canvas)
    card_frame.bind(
        "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
    )
    _cw = canvas.create_window((0, 0), window=card_frame, anchor=tk.NW, tags="cf")
    canvas.bind("<Configure>", lambda e: canvas.itemconfig(_cw, width=e.width))
    canvas.configure(yscrollcommand=vsb.set)
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    vsb.pack(side=tk.RIGHT, fill=tk.Y)

    canvas.bind_all(
        "<MouseWheel>",
        lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"),
    )

    placeholder = ttk.Label(
        card_frame,
        text=(
            "\n暂无校验任务\n\n"
            "手动模式: 点击「添加卡」选择卡路径\n"
            "自动模式: 点击「开始监控」后插入新卡\n"
        ),
        foreground="gray",
        justify=tk.CENTER,
        font=("", 13),
    )
    placeholder.pack(pady=60)

    def _hide_placeholder() -> None:
        try:
            placeholder.pack_forget()
        except tk.TclError:
            pass

    # ═══ 业务逻辑 ═══

    def open_settings() -> None:
        win = tk.Toplevel(root)
        win.title("设置")
        win.resizable(False, False)
        win.transient(root)
        win.grab_set()

        body = ttk.Frame(win, padding=12)
        body.pack(fill=tk.BOTH, expand=True)

        ttk.Label(body, text="自动模式设置", font=("", 12, "bold")).pack(anchor=tk.W, pady=(0, 8))
        ttk.Checkbutton(
            body,
            text="校验通过后自动退卡",
            variable=auto_unmount_var,
        ).pack(anchor=tk.W, pady=(0, 8))
        ttk.Checkbutton(
            body,
            text="无 MHL 文件时检查目标目录对应文件",
            variable=allow_target_fallback_var,
        ).pack(anchor=tk.W)

        hint = (
            "关闭“无 MHL 文件时检查目标目录对应文件”后，\n"
            "如果目标路径/卡名下没有任何 MHL 或清单，任务会直接判定未通过。"
        )
        ttk.Label(body, text=hint, foreground="gray", justify=tk.LEFT).pack(anchor=tk.W, pady=(10, 12))

        btn_row = ttk.Frame(body)
        btn_row.pack(fill=tk.X)
        ttk.Button(btn_row, text="关闭", command=win.destroy).pack(side=tk.RIGHT)

    def add_card(
        card_path: str | None = None,
        auto_unmount_on_success: bool = False,
        allow_target_fallback: bool = True,
    ) -> None:
        target = target_var.get().strip()
        if not target or not os.path.isdir(target):
            messagebox.showwarning("提示", "请先选择有效的目标路径")
            return
        if card_path is None:
            card_path = filedialog.askdirectory(title="选择卡（卷）路径")
        if not card_path or not os.path.isdir(card_path):
            return
        abs_path = os.path.abspath(card_path)
        for t in tasks:
            if t.card_path == abs_path and not t.finished:
                messagebox.showinfo("提示", f"{t.card_name} 正在校验中")
                return
        _hide_placeholder()
        task = CardTask(
            abs_path,
            target,
            auto_unmount_on_success,
            allow_target_fallback,
            card_frame,
            root,
        )
        tasks.append(task)

    def clear_done() -> None:
        removed = [t for t in tasks if t.finished]
        for t in removed:
            t.destroy_ui()
            tasks.remove(t)
        if not tasks:
            placeholder.pack(pady=60)

    def on_mode_change() -> None:
        is_auto = mode_var.get() == "auto"
        if is_auto:
            add_btn.configure(state=tk.DISABLED)
            watch_btn.configure(state=tk.NORMAL)
        else:
            add_btn.configure(state=tk.NORMAL)
            watch_btn.configure(state=tk.DISABLED)
            if watching[0]:
                _stop_watch()

    def do_watch() -> None:
        target = target_var.get().strip()
        if not target or not os.path.isdir(target):
            messagebox.showwarning("提示", "请先选择有效的目标路径")
            return
        if watching[0]:
            _stop_watch()
            return
        watch_stop_flag[0] = False
        watching[0] = True
        watch_btn.configure(text="停止监控", command=_stop_watch)

        def watcher() -> None:
            from verify import list_volumes
            seen = set(list_volumes())
            while not watch_stop_flag[0]:
                time.sleep(2.0)
                current = set(list_volumes())
                for v in current - seen:
                    root.after(
                        0,
                        lambda vol=v: add_card(
                            vol,
                            auto_unmount_on_success=bool(auto_unmount_var.get()),
                            allow_target_fallback=bool(allow_target_fallback_var.get()),
                        ),
                    )
                seen = current
            root.after(0, _watch_ended)

        threading.Thread(target=watcher, daemon=True).start()

    def _stop_watch() -> None:
        watch_stop_flag[0] = True

    def _watch_ended() -> None:
        watching[0] = False
        watch_btn.configure(text="开始监控", command=do_watch)

    def tick() -> None:
        for t in tasks:
            t.poll_ui()
        root.after(200, tick)

    add_btn.configure(command=lambda: add_card())
    watch_btn.configure(command=do_watch)
    clear_btn.configure(command=clear_done)
    settings_btn.configure(command=open_settings)
    on_mode_change()
    tick()

    root.mainloop()


if __name__ == "__main__":
    run_gui()
    sys.exit(0)
