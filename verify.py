# -*- coding: utf-8 -*-
"""
扫描卡内素材、计算 XXH64BE、与日志目录中的 MHL/清单比对并生成校验报告。
支持：指定目标路径，按卡名找同名文件夹下的 MHL；检测新卡插入时自动校验。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

from hash_utils import normalize_relpath, xxh64be_file
from log_parser import (
    FileEntry,
    evaluate_manifests,
    find_matching_manifest,
    load_log_directory,
    should_skip_hidden_name,
)


# 常见素材扩展名，不限制则扫所有文件（可配置）
DEFAULT_MEDIA_EXTENSIONS = frozenset({".mov", ".mp4", ".mxf", ".wav", ".mp3"})


@dataclass
class CompareContext:
    """当前校验所使用的对照来源。"""

    mode: str
    label: str
    source_path: str
    entries: dict[str, FileEntry]
    mismatch_reasons: dict[str, str] = field(default_factory=dict)


@dataclass
class PostActionResult:
    """校验完成后的附加动作结果，例如自动卸载。"""

    attempted: bool
    success: bool
    detail: str


def scan_directory(
    base_path: str,
    extensions: frozenset[str] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    stop_check: Callable[[], bool] | None = None,
) -> dict[str, tuple[int, str | None]]:
    """
    扫描目录下所有文件（可按扩展名过滤），返回 norm_rel_path -> (size, xxh64be)。
    progress(current_file, bytes_done, bytes_total) 在读取过程中实时回调。
    stop_check: 若可调用且返回 True 则中止扫描；读文件时每块也会检查。
    """
    base_path = os.path.abspath(os.path.normpath(base_path))
    if not os.path.isdir(base_path):
        return {}
    use_ext = extensions if extensions is not None else None
    files_with_size: list[tuple[str, int]] = []
    for root, dirs, names in os.walk(base_path):
        dirs[:] = [d for d in dirs if not should_skip_hidden_name(d)]
        for name in names:
            if should_skip_hidden_name(name):
                continue
            full = os.path.join(root, name)
            try:
                if not os.path.isfile(full):
                    continue
                size = os.path.getsize(full)
            except OSError:
                continue
            if use_ext is not None:
                if os.path.splitext(name)[1].lower() not in use_ext:
                    continue
            files_with_size.append((full, size))
    total_size = sum(s for _, s in files_with_size)
    result: dict[str, tuple[int, str | None]] = {}
    bytes_done = 0
    for full, size in files_with_size:
        if stop_check and stop_check():
            break
        rel = os.path.relpath(full, base_path)
        norm = normalize_relpath(rel)

        def file_progress(chunk_bytes: int) -> None:
            nonlocal bytes_done
            bytes_done += chunk_bytes
            if progress and total_size > 0:
                progress(full, bytes_done, total_size)

        xx = xxh64be_file(full, stop_check=stop_check, progress=file_progress if progress else None)
        result[norm] = (size, xx)
    return result


def scan_volume(
    volume_path: str,
    extensions: frozenset[str] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    stop_check: Callable[[], bool] | None = None,
) -> dict[str, tuple[int, str | None]]:
    """扫描卷下文件，保持原有公开函数。"""
    return scan_directory(volume_path, extensions=extensions, progress=progress, stop_check=stop_check)


def _entries_to_compare_context(
    mode: str,
    label: str,
    source_path: str,
    entries: dict[str, tuple[int, str | None]],
) -> CompareContext:
    compare_entries = {
        rel: FileEntry(rel_path=rel, size=size, xxh64be=xx)
        for rel, (size, xx) in entries.items()
    }
    return CompareContext(mode=mode, label=label, source_path=source_path, entries=compare_entries)


def _compare_card_to_entries_detailed(
    card_entries: dict[str, tuple[int, str | None]],
    compare_entries: dict[str, FileEntry],
    require_hash: bool = True,
    target_label: str = "目标目录",
) -> tuple[list[str], list[str], dict[str, str]]:
    missing: list[str] = []
    mismatched: list[str] = []
    reasons: dict[str, str] = {}
    for rel, (size, xx) in card_entries.items():
        e = compare_entries.get(rel)
        if e is None:
            missing.append(rel)
            continue
        if require_hash and xx is None:
            mismatched.append(rel)
            reasons[rel] = "读卡失败"
            continue
        if e.size != size:
            mismatched.append(rel)
            reasons[rel] = f"大小不一致 (卡: {size}, {target_label}: {e.size})"
            continue
        if require_hash and e.xxh64be is None:
            mismatched.append(rel)
            reasons[rel] = f"{target_label}缺少 XXH64BE" if target_label == "MHL" else f"{target_label}读取失败"
            continue
        if xx is not None and e.xxh64be is not None and xx != e.xxh64be:
            mismatched.append(rel)
            reasons[rel] = "哈希不一致"
    return missing, mismatched, reasons


def _compare_card_to_entries(
    card_entries: dict[str, tuple[int, str | None]],
    compare_entries: dict[str, FileEntry],
    require_hash: bool = True,
) -> tuple[list[str], list[str]]:
    missing, mismatched, _ = _compare_card_to_entries_detailed(
        card_entries,
        compare_entries,
        require_hash=require_hash,
    )
    return missing, mismatched


def _build_failure_message(
    missing: list[str],
    mismatched: list[str],
    default: str,
    mismatch_reasons: dict[str, str] | None = None,
) -> str:
    detail: list[str] = []
    if missing:
        detail.append(f"缺失文件: {len(missing)} 个")
    if mismatched:
        reasons = mismatch_reasons or {}
        read_fail = sum(1 for r in mismatched if reasons.get(r) == "读卡失败")
        no_xxh = sum(1 for r in mismatched if "缺少 XXH64BE" in reasons.get(r, ""))
        target_fail = sum(1 for r in mismatched if reasons.get(r, "").endswith("读取失败"))
        other = len(mismatched) - read_fail - no_xxh - target_fail
        if read_fail:
            detail.append(f"读卡失败: {read_fail} 个")
        if no_xxh:
            detail.append(f"MHL 缺少 XXH64BE: {no_xxh} 个")
        if target_fail:
            detail.append(f"目标目录读取失败: {target_fail} 个")
        if other:
            detail.append(f"哈希或大小不一致: {other} 个")
    return "；".join(detail) if detail else default


def send_macos_notification(title: str, message: str, subtitle: str = "") -> bool:
    """在 macOS 下通过 osascript 发送系统通知。失败时静默返回 False。"""
    if sys.platform != "darwin":
        return False
    try:
        proc = subprocess.run(
            [
                "osascript",
                "-e",
                "on run argv",
                "-e",
                "display notification (item 1 of argv) with title (item 2 of argv) subtitle (item 3 of argv)",
                "-e",
                "end run",
                "--",
                message,
                title,
                subtitle,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _maybe_notify(send_notification: bool, volume_name: str, ok: bool, detail: str) -> None:
    if not send_notification:
        return
    subtitle = f"{volume_name} — {'校验通过 ✓' if ok else '校验未通过 ✗'}"
    send_macos_notification("DIT 卡校验", detail, subtitle=subtitle)


DEFAULT_REPORT_FALLBACK_ROOT = os.path.expanduser("~/Library/Logs/DITCardVerify/reports")


def save_verification_report(
    card_name: str,
    result_ok: bool,
    detail: str,
    missing: list[str],
    mismatched: list[str],
    card_entries: dict[str, tuple[int, str | None]],
    compare_context: CompareContext | None,
    primary_root: str | None = None,
    fallback_root: str | None = None,
) -> str | None:
    """
    将校验结果保存为 txt 报告，优先存放在桌面/日期 目录；
    若桌面写入失败（如 macOS 权限限制），自动回退到 ~/Library/Logs/DITCardVerify/reports/日期，
    绝不因报告写入失败推翻已完成（尤其是已通过）的校验结果。
    """
    from datetime import datetime

    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    timestamp = now.strftime("%H%M%S")
    safe_card_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in card_name) or "card"
    filename = f"{safe_card_name}_{timestamp}.txt"

    reasons = compare_context.mismatch_reasons if compare_context is not None else {}

    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("DIT 卡校验报告")
    lines.append("=" * 60)
    lines.append(f"时间: {now.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"卡名: {card_name}")
    lines.append(f"结果: {'通过 ✓' if result_ok else '未通过 ✗'}")
    lines.append(f"说明: {detail}")
    if compare_context is not None:
        lines.append(f"比对方式: {compare_context.label}")
        lines.append(f"比对来源: {compare_context.source_path}")
    lines.append("")

    if missing:
        lines.append(f"缺失文件 ({len(missing)} 个):")
        for m in missing[:50]:
            lines.append(f"  - {m}")
        if len(missing) > 50:
            lines.append(f"  ... 共 {len(missing)} 个")
        lines.append("")

    if mismatched:
        lines.append(f"未通过文件 ({len(mismatched)} 个):")
        for m in mismatched[:50]:
            reason = reasons.get(m)
            suffix = f"  [{reason}]" if reason else ""
            lines.append(f"  - {m}{suffix}")
        if len(mismatched) > 50:
            lines.append(f"  ... 共 {len(mismatched)} 个")
        lines.append("")

    if card_entries and compare_context is not None:
        lines.append("-" * 60)
        lines.append(f"卡 vs {compare_context.label} 哈希比对 (XXH64BE):")
        lines.append("-" * 60)
        for rel in sorted(card_entries.keys()):
            csize, chash = card_entries[rel]
            ch = chash or "(读卡失败)"
            e = compare_context.entries.get(rel)
            if e is None:
                exp = "(缺失)"
            elif e.xxh64be:
                exp = e.xxh64be
            elif e.xxh64le:
                exp = f"(仅小端 xxhash64: {e.xxh64le})"
            else:
                exp = "(缺少 XXH64BE)"
            ok = bool(e and e.size == csize and e.xxh64be and chash and e.xxh64be == chash)
            mark = "✓" if ok else "✗"
            reason = reasons.get(rel)
            reason_tag = f"  [{reason}]" if (not ok and reason) else ""
            lines.append(f"{mark} {rel}{reason_tag}")
            lines.append(f"    卡: {ch}   {compare_context.label}: {exp}")

    lines.append("")
    lines.append("=" * 60)
    content = "\n".join(lines)

    candidate_roots = [
        primary_root if primary_root is not None else os.path.expanduser("~/Desktop"),
        fallback_root if fallback_root is not None else DEFAULT_REPORT_FALLBACK_ROOT,
    ]
    for root_dir in candidate_roots:
        try:
            report_dir = os.path.join(root_dir, date_str)
            os.makedirs(report_dir, exist_ok=True)
            report_file = os.path.join(report_dir, filename)
            with open(report_file, "w", encoding="utf-8") as f:
                f.write(content)
            return report_file
        except OSError:
            continue
    return None


def run_verify(
    volume_path: str,
    log_dir: str,
    media_only: bool = True,
    progress: Callable[[str, int, int], None] | None = None,
    send_notification: bool = True,
    stop_check: Callable[[], bool] | None = None,
    fallback_target_dir: str | None = None,
    allow_target_fallback: bool = True,
    stage_callback: Callable[[str], None] | None = None,
) -> tuple[bool, str, list[str], list[str], dict[str, tuple[int, str | None]], CompareContext | None, str | None]:
    """
    执行一次校验：扫描 volume_path，与 log_dir 内日志比对。
    返回 (是否通过, 匹配到的日志路径或说明, missing, mismatched, card_entries, compare_context, report_path)。
    compare_context: 当前实际使用的比对来源（MHL 或目标目录扫描）。
    report_path: 生成的报告文件路径（若桌面与回退目录均不可写则为 None）。
    """
    if stage_callback:
        stage_callback("扫描卡内文件")
    extensions = DEFAULT_MEDIA_EXTENSIONS if media_only else None
    card_entries = scan_volume(
        volume_path, extensions=extensions, progress=progress, stop_check=stop_check
    )
    volume_name = os.path.basename(volume_path.rstrip(os.sep))

    if stop_check and stop_check():
        return (False, "已取消", [], [], card_entries, None, None)
    if not card_entries:
        msg = "卡上未发现可校验的素材文件"
        report_path = save_verification_report(volume_name, False, msg, [], [], card_entries, None)
        _maybe_notify(send_notification, volume_name, False, msg)
        return (False, msg, [], [], card_entries, None, report_path)

    if stage_callback:
        stage_callback("比对 MHL 清单")
    log_manifests = load_log_directory(log_dir)
    if log_manifests:
        match_res = evaluate_manifests(card_entries, log_manifests)
        if match_res.matched_log is not None and match_res.best_manifest is not None:
            compare_context = CompareContext(
                mode="manifest",
                label="MHL",
                source_path=match_res.matched_log,
                entries=match_res.best_manifest,
                mismatch_reasons={},
            )
            msg = f"校验通过，匹配日志: {os.path.basename(match_res.matched_log)}"
            report_path = save_verification_report(volume_name, True, msg, [], [], card_entries, compare_context)
            _maybe_notify(send_notification, volume_name, True, msg)
            return (True, msg, [], [], card_entries, compare_context, report_path)

        best_log = match_res.best_log or log_manifests[0][0]
        best_manifest = match_res.best_manifest if match_res.best_manifest is not None else log_manifests[0][1]
        compare_context = CompareContext(
            mode="manifest",
            label="MHL",
            source_path=best_log,
            entries=best_manifest,
            mismatch_reasons=match_res.mismatch_reasons,
        )
        msg = _build_failure_message(
            match_res.missing,
            match_res.mismatched,
            "未找到匹配的拷贝日志",
            mismatch_reasons=match_res.mismatch_reasons,
        )
        report_path = save_verification_report(
            volume_name,
            False,
            msg,
            match_res.missing,
            match_res.mismatched,
            card_entries,
            compare_context,
        )
        _maybe_notify(send_notification, volume_name, False, msg)
        return (False, msg, match_res.missing, match_res.mismatched, card_entries, compare_context, report_path)

    if fallback_target_dir and allow_target_fallback:
        if stage_callback:
            stage_callback("校验目标目录")
        target_entries = scan_directory(
            fallback_target_dir,
            extensions=extensions,
            progress=progress,
            stop_check=stop_check,
        )
        if stop_check and stop_check():
            return (False, "已取消", [], [], card_entries, None, None)
        if not target_entries:
            msg = "未找到任何 MHL/清单文件，且目标目录中没有可校验的对应文件"
            report_path = save_verification_report(volume_name, False, msg, [], [], card_entries, None)
            _maybe_notify(send_notification, volume_name, False, msg)
            return (False, msg, [], [], card_entries, None, report_path)

        compare_context = _entries_to_compare_context(
            mode="target_scan",
            label="目标目录",
            source_path=os.path.abspath(os.path.normpath(fallback_target_dir)),
            entries=target_entries,
        )
        missing, mismatched, reasons = _compare_card_to_entries_detailed(
            card_entries,
            compare_context.entries,
            require_hash=True,
            target_label="目标目录",
        )
        compare_context.mismatch_reasons = reasons
        if not missing and not mismatched:
            msg = "未找到 MHL，已改为对目标目录现算哈希比对并通过"
            report_path = save_verification_report(volume_name, True, msg, [], [], card_entries, compare_context)
            _maybe_notify(send_notification, volume_name, True, msg)
            return (True, msg, [], [], card_entries, compare_context, report_path)

        msg = _build_failure_message(
            missing,
            mismatched,
            "未找到 MHL，且目标目录现算哈希比对未通过",
            mismatch_reasons=reasons,
        )
        report_path = save_verification_report(volume_name, False, msg, missing, mismatched, card_entries, compare_context)
        _maybe_notify(send_notification, volume_name, False, msg)
        return (False, msg, missing, mismatched, card_entries, compare_context, report_path)

    msg = "未在日志目录中找到任何 MHL/清单文件"
    report_path = save_verification_report(volume_name, False, msg, [], [], card_entries, None)
    _maybe_notify(send_notification, volume_name, False, msg)
    return (False, msg, [], [], card_entries, None, report_path)


def run_verify_with_target_root(
    volume_path: str,
    target_root_path: str,
    media_only: bool = True,
    progress: Callable[[str, int, int], None] | None = None,
    send_notification: bool = True,
    stop_check: Callable[[], bool] | None = None,
    allow_target_fallback: bool = True,
    stage_callback: Callable[[str], None] | None = None,
) -> tuple[bool, str, list[str], list[str], dict[str, tuple[int, str | None]], CompareContext | None, str | None]:
    """
    按「目标路径/卷名」找同名文件夹内的 MHL；若没有清单则回退到目标目录现算哈希比对。
    """
    volume_path = os.path.abspath(os.path.normpath(volume_path))
    volume_name = os.path.basename(volume_path.rstrip(os.sep))
    target_dir = os.path.join(os.path.abspath(os.path.expanduser(target_root_path)), volume_name)
    return run_verify(
        volume_path,
        target_dir,
        media_only=media_only,
        progress=progress,
        send_notification=send_notification,
        stop_check=stop_check,
        fallback_target_dir=target_dir,
        allow_target_fallback=allow_target_fallback,
        stage_callback=stage_callback,
    )


def unmount_volume(volume_path: str) -> PostActionResult:
    """在 macOS 下安全卸载卷。"""
    normalized = os.path.abspath(os.path.normpath(volume_path))
    if sys.platform != "darwin":
        return PostActionResult(True, False, "自动卸载仅支持 macOS")
    proc = subprocess.run(
        ["diskutil", "unmount", normalized],
        capture_output=True,
        text=True,
        check=False,
    )
    detail = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode == 0:
        return PostActionResult(True, True, detail or f"已安全卸载 {os.path.basename(normalized)}")
    if not detail:
        detail = f"diskutil 返回退出码 {proc.returncode}"
    return PostActionResult(True, False, detail)


# 监控 /Volumes 时忽略的卷名（系统盘、APFS 系统卷等）
VOLUMES_IGNORE = frozenset({
    "Macintosh HD",
    "Macintosh HD - Data",
    "Recovery",
    "Preboot",
    "Update",
    "VM",
    "com.apple.TimeMachine.localsnapshots",
})


def _volume_root_under(path: str, volumes_dir: str) -> str | None:
    """若 path 位于 volumes_dir/<vol>/... 下，返回对应的卷根路径。"""
    base = os.path.abspath(os.path.normpath(volumes_dir))
    prefix = base.rstrip(os.sep) + os.sep
    for candidate in (
        os.path.abspath(os.path.expanduser(path)),
        os.path.realpath(os.path.expanduser(path)),
    ):
        norm = os.path.normpath(candidate)
        if norm.startswith(prefix):
            rest = norm[len(prefix):]
            vol_name = rest.split(os.sep, 1)[0]
            if vol_name:
                return os.path.join(base, vol_name)
    return None


def list_volumes(
    exclude_paths: Iterable[str] | None = None,
    volumes_dir: str = "/Volumes",
) -> list[str]:
    """
    返回当前 /Volumes 下可用的卷路径，自动排除：
    - 隐藏卷与 macOS 系统卷（Macintosh HD、Recovery、Preboot、Update、VM、TimeMachine 等）
    - 包含 exclude_paths 中任意路径的目标盘卷（防止 Xsan/NAS 重连被误判为新卡）
    """
    if not os.path.isdir(volumes_dir):
        return []

    excluded_roots: set[str] = set()
    excluded_devs: set[int] = set()
    if exclude_paths:
        for ep in exclude_paths:
            if not ep:
                continue
            vroot = _volume_root_under(ep, volumes_dir)
            if vroot:
                excluded_roots.add(os.path.normpath(vroot))
                excluded_roots.add(os.path.realpath(vroot))
            try:
                expanded = os.path.expanduser(ep)
                if os.path.exists(expanded):
                    excluded_devs.add(os.stat(expanded).st_dev)
            except OSError:
                pass

    volumes_dir_dev: int | None = None
    try:
        volumes_dir_dev = os.stat(volumes_dir).st_dev
    except OSError:
        volumes_dir_dev = None

    result: list[str] = []
    try:
        entries = os.listdir(volumes_dir)
    except OSError:
        return []
    for name in entries:
        if name.startswith(".") or name in VOLUMES_IGNORE or name.startswith("com.apple.TimeMachine"):
            continue
        path = os.path.join(volumes_dir, name)
        if not os.path.isdir(path) or os.path.islink(path):
            continue
        norm_path = os.path.normpath(path)
        if norm_path in excluded_roots or os.path.realpath(path) in excluded_roots:
            continue
        if excluded_devs:
            try:
                path_dev = os.stat(path).st_dev
                if volumes_dir_dev is None or path_dev != volumes_dir_dev:
                    if path_dev in excluded_devs:
                        continue
            except OSError:
                continue
        result.append(path)
    return result


def _sleep_interruptible(seconds: float, stop_flag: Callable[[], bool] | None) -> bool:
    """可中断等待；若在等待期间触发 stop_flag 返回 True，否则返回 False。"""
    if seconds <= 0:
        return bool(stop_flag and stop_flag())
    deadline = time.monotonic() + seconds
    while True:
        if stop_flag and stop_flag():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.2, remaining))


def watch_and_verify_on_new_card(
    target_root_path: str,
    poll_interval: float = 2.0,
    media_only: bool = True,
    send_notification: bool = True,
    auto_unmount_on_success: bool = False,
    stop_flag: Callable[[], bool] | None = None,
    on_verify: Callable[
        [
            str,
            bool,
            str,
            list[str],
            list[str],
            dict[str, tuple[int, str | None]],
            CompareContext | None,
            str | None,
            PostActionResult | None,
        ],
        None,
    ] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    allow_target_fallback: bool = True,
    mount_settle_seconds: float = 1.2,
    stage_callback: Callable[[str], None] | None = None,
) -> None:
    """
    后台轮询 /Volumes，检测到新插入的卡时自动校验。
    - 自动排除包含 target_root_path 的目标盘卷及系统卷；
    - 新卷挂载后等待短暂防抖时间，避免文件系统尚未就绪；
    - 将 stop_flag 透传到校验流程，支持随时中止。
    """
    exclude = [target_root_path] if target_root_path else None
    seen: set[str] = set(list_volumes(exclude_paths=exclude))
    while True:
        if _sleep_interruptible(poll_interval, stop_flag):
            break
        current = set(list_volumes(exclude_paths=exclude))
        new_volumes = sorted(current - seen)
        seen = current
        for vol in new_volumes:
            if stop_flag and stop_flag():
                return
            if _sleep_interruptible(mount_settle_seconds, stop_flag):
                return
            if not os.path.isdir(vol):
                continue
            ok, detail, missing, mismatched, card_entries, compare_context, report_path = run_verify_with_target_root(
                vol,
                target_root_path,
                media_only=media_only,
                progress=progress,
                send_notification=send_notification,
                stop_check=stop_flag,
                allow_target_fallback=allow_target_fallback,
                stage_callback=stage_callback,
            )
            if stop_flag and stop_flag():
                return
            post_action: PostActionResult | None = None
            if ok and auto_unmount_on_success:
                if stage_callback:
                    stage_callback("正在安全卸载")
                post_action = unmount_volume(vol)
            if on_verify:
                on_verify(vol, ok, detail, missing, mismatched, card_entries, compare_context, report_path, post_action)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(
        description="DIT 卡校验：优先使用目标路径下同名文件夹内的 MHL，比对缺失时自动回退到目标目录现算哈希"
    )
    parser.add_argument("volume", nargs="?", help="卡挂载路径，例如 /Volumes/R02（不填则仅监控模式需 --watch）")
    parser.add_argument(
        "-t", "--target",
        default="",
        help="目标根路径：在此路径下按卡名找同名文件夹，优先用其中 MHL 比对，无 MHL 时改扫目标文件",
    )
    parser.add_argument(
        "-l", "--log-dir",
        default="",
        help="直接指定 MHL 所在目录（与 -t 二选一；该模式不启用目标目录兜底）",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="监控 /Volumes，检测到新卡插入时自动校验",
    )
    parser.add_argument("--all-files", action="store_true", help="校验所有文件，不限于常见素材扩展名")
    parser.add_argument("--no-notify", action="store_true", help="不发送 macOS 通知")
    parser.add_argument(
        "--auto-unmount",
        action="store_true",
        help="仅监控模式生效：校验通过后自动安全卸载卷",
    )
    args = parser.parse_args()

    if args.watch:
        if not args.target:
            print("监控模式需指定目标路径: -t /path/to/root", file=sys.stderr)
            sys.exit(2)
        print("监控中：插入新卡后将自动校验，Ctrl+C 退出")

        def on_watch_verify(
            volume_path: str,
            ok: bool,
            detail: str,
            missing: list[str],
            mismatched: list[str],
            card_entries: dict[str, tuple[int, str | None]],
            compare_context: CompareContext | None,
            report_path: str | None,
            post_action: PostActionResult | None,
        ) -> None:
            volume_name = os.path.basename(volume_path.rstrip(os.sep))
            print()
            print(f"[{volume_name}] {'通过' if ok else '未通过'} - {detail}")
            if compare_context is not None:
                print(f"比对方式: {compare_context.label}")
                print(f"比对来源: {compare_context.source_path}")
            if missing:
                print("缺失/不一致文件:", missing[:10])
            if mismatched:
                print("哈希/大小不一致:", mismatched[:10])
            if report_path:
                print(f"报告已保存: {report_path}")
            if post_action is not None:
                prefix = "自动卸载成功" if post_action.success else "自动卸载失败"
                print(f"{prefix}: {post_action.detail}")

        try:
            watch_and_verify_on_new_card(
                args.target,
                poll_interval=2.0,
                media_only=not args.all_files,
                send_notification=not args.no_notify,
                auto_unmount_on_success=args.auto_unmount,
                on_verify=on_watch_verify,
            )
        except KeyboardInterrupt:
            print("\n已停止监控")
        sys.exit(0)

    if args.auto_unmount:
        print("提示: --auto-unmount 仅在 --watch 监控模式下生效，手动单次校验不会自动卸载。", file=sys.stderr)

    volume = args.volume
    if not volume or not os.path.isdir(volume):
        print("请指定有效的卡挂载路径，例如: /Volumes/你的卡名", file=sys.stderr)
        sys.exit(2)

    if args.log_dir:
        log_dir = args.log_dir
    elif args.target:
        volume_name = os.path.basename(volume.rstrip(os.sep))
        log_dir = os.path.join(os.path.abspath(os.path.expanduser(args.target)), volume_name)
    else:
        log_dir = os.path.expanduser("~/Library/Application Support/Hedge/Transfer Logs")

    current_stage = ["扫描卡内文件"]

    def on_stage(stage: str) -> None:
        if stage != current_stage[0]:
            print()
            current_stage[0] = stage
            print(f"[{stage}]", flush=True)

    def prog(path: str, bytes_done: int, bytes_total: int) -> None:
        pct = int(100 * bytes_done / bytes_total) if bytes_total > 0 else 0
        print(f"\r{current_stage[0]}: {pct}% - {os.path.basename(path)[:50]}", end="", flush=True)

    fallback_target_dir = None
    if args.target and not args.log_dir:
        volume_name = os.path.basename(volume.rstrip(os.sep))
        fallback_target_dir = os.path.join(os.path.abspath(os.path.expanduser(args.target)), volume_name)

    ok, detail, missing, mismatched, card_entries, compare_context, report_path = run_verify(
        volume,
        log_dir,
        media_only=not args.all_files,
        progress=prog,
        send_notification=not args.no_notify,
        fallback_target_dir=fallback_target_dir,
        stage_callback=on_stage,
    )
    print()
    if report_path:
        print(f"报告已保存: {report_path}")
    if compare_context is not None:
        print(f"比对方式: {compare_context.label}")
        print(f"比对来源: {compare_context.source_path}")
    if ok:
        print("结果: 通过")
        print("说明: ", detail)
    else:
        print("结果: 未通过")
        print("说明: ", detail)
        if missing:
            print("缺失/不一致文件:", missing[:20])
            if len(missing) > 20:
                print("  ... 共", len(missing), "个")
        if mismatched:
            print("哈希/大小不一致:", mismatched[:20])
            if len(mismatched) > 20:
                print("  ... 共", len(mismatched), "个")
    if card_entries:
        print("\n素材哈希 (XXH64BE):")
        for rel in sorted(card_entries.keys()):
            size, xx = card_entries[rel]
            h = xx or "(读取失败)"
            print(f"  {rel}\t{size}\t{h}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
