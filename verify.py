# -*- coding: utf-8 -*-
"""
扫描卡内素材、计算 XXH64BE、与日志目录中的 MHL/清单比对并生成校验报告。
支持：指定目标路径，按卡名找同名文件夹下的 MHL；检测新卡插入时自动校验。
"""
from __future__ import annotations

import os
import sys
import time
from typing import Callable

from hash_utils import normalize_relpath, xxh64be_file
from log_parser import (
    FileEntry,
    find_matching_manifest,
    load_log_directory,
)


# 常见素材扩展名，不限制则扫所有文件（可配置）
DEFAULT_MEDIA_EXTENSIONS = frozenset({".mov", ".mp4", ".mxf", ".wav", ".mp3"})


def scan_volume(
    volume_path: str,
    extensions: frozenset[str] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    stop_check: Callable[[], bool] | None = None,
) -> dict[str, tuple[int, str | None]]:
    """
    扫描卷下所有文件（可按扩展名过滤），返回 norm_rel_path -> (size, xxh64be)。
    progress(current_file, bytes_done, bytes_total) 在读取过程中实时回调。
    stop_check: 若可调用且返回 True 则中止扫描；读文件时每块也会检查。
    """
    volume_path = os.path.abspath(os.path.normpath(volume_path))
    if not os.path.isdir(volume_path):
        return {}
    use_ext = extensions if extensions is not None else None
    files_with_size: list[tuple[str, int]] = []
    for root, _dirs, names in os.walk(volume_path):
        for name in names:
            if name.startswith("."):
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
        rel = os.path.relpath(full, volume_path)
        norm = normalize_relpath(rel)
        
        # 定义文件内进度回调，实时更新进度
        def file_progress(chunk_bytes: int) -> None:
            nonlocal bytes_done
            bytes_done += chunk_bytes
            if progress and total_size > 0:
                progress(full, bytes_done, total_size)
        
        xx = xxh64be_file(full, stop_check=stop_check, progress=file_progress if progress else None)
        result[norm] = (size, xx)
    return result


def save_verification_report(
    card_name: str,
    result_ok: bool,
    detail: str,
    missing: list[str],
    mismatched: list[str],
    card_entries: dict[str, tuple[int, str | None]],
    manifest_used: dict[str, "FileEntry"] | None,
) -> str:
    """将校验结果保存为 txt 报告，存放在桌面/日期 目录。返回报告文件路径。"""
    from datetime import datetime
    
    # 创建报告目录：桌面/日期
    desktop = os.path.expanduser("~/Desktop")
    date_str = datetime.now().strftime("%Y-%m-%d")
    report_dir = os.path.join(desktop, date_str)
    os.makedirs(report_dir, exist_ok=True)
    
    # 生成报告文件名
    timestamp = datetime.now().strftime("%H%M%S")
    safe_card_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in card_name)
    report_file = os.path.join(report_dir, f"{safe_card_name}_{timestamp}.txt")
    
    # 生成报告内容
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append(f"DIT 卡校验报告")
    lines.append("=" * 60)
    lines.append(f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"卡名: {card_name}")
    lines.append(f"结果: {'通过 ✓' if result_ok else '未通过 ✗'}")
    lines.append(f"说明: {detail}")
    lines.append("")
    
    if missing:
        lines.append(f"缺失/不一致文件 ({len(missing)} 个):")
        for m in missing[:50]:
            lines.append(f"  - {m}")
        if len(missing) > 50:
            lines.append(f"  ... 共 {len(missing)} 个")
        lines.append("")
    
    if mismatched:
        lines.append(f"哈希/大小不一致 ({len(mismatched)} 个):")
        for m in mismatched[:50]:
            lines.append(f"  - {m}")
        if len(mismatched) > 50:
            lines.append(f"  ... 共 {len(mismatched)} 个")
        lines.append("")
    
    if card_entries and manifest_used is not None:
        lines.append("-" * 60)
        lines.append("卡 vs MHL 哈希比对 (XXH64BE):")
        lines.append("-" * 60)
        for rel in sorted(card_entries.keys()):
            csize, chash = card_entries[rel]
            ch = chash or "-"
            e = manifest_used.get(rel) or manifest_used.get(os.path.basename(rel))
            exp = (e.xxh64be or "-") if e else "-"
            ok = e and e.size == csize and e.xxh64be and chash and e.xxh64be == chash
            mark = "✓" if ok else "✗"
            lines.append(f"{mark} {rel}")
            lines.append(f"    卡: {ch}   MHL: {exp}")
    
    lines.append("")
    lines.append("=" * 60)
    
    # 写入文件
    with open(report_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    
    return report_file


def run_verify(
    volume_path: str,
    log_dir: str,
    media_only: bool = True,
    progress: Callable[[str, int, int], None] | None = None,
    send_notification: bool = True,
    stop_check: Callable[[], bool] | None = None,
) -> tuple[bool, str, list[str], list[str], dict[str, tuple[int, str | None]], dict[str, FileEntry] | None, str | None]:
    """
    执行一次校验：扫描 volume_path，与 log_dir 内日志比对。
    返回 (是否通过, 匹配到的日志路径或说明, missing, mismatched, card_entries, manifest_used, report_path)。
    manifest_used: 用于比对的清单（路径 -> FileEntry），便于显示 MHL 侧哈希与结论。
    report_path: 生成的报告文件路径。
    """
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
        return (False, msg, [], [], card_entries, None, report_path)

    log_manifests = load_log_directory(log_dir)
    if not log_manifests:
        msg = "未在日志目录中找到任何 MHL/清单文件"
        report_path = save_verification_report(volume_name, False, msg, [], [], card_entries, None)
        return (False, msg, [], [], card_entries, None, report_path)

    matched_log, missing, mismatched = find_matching_manifest(card_entries, log_manifests)
    manifest_used: dict[str, FileEntry] | None = None
    if matched_log is not None:
        manifest_used = next((m for p, m in log_manifests if p == matched_log), log_manifests[0][1])
        msg = f"校验通过，匹配日志: {os.path.basename(matched_log)}"
        report_path = save_verification_report(volume_name, True, matched_log, [], [], card_entries, manifest_used)
        return (True, matched_log, [], [], card_entries, manifest_used, report_path)
    # 未完全匹配，用第一个清单做报告
    manifest_used = log_manifests[0][1]
    detail = []
    if missing:
        detail.append(f"缺失/不一致: {len(missing)} 个文件")
    if mismatched:
        detail.append(f"哈希或大小不一致: {len(mismatched)} 个文件")
    msg = "；".join(detail) if detail else "未找到匹配的拷贝日志"
    report_path = save_verification_report(volume_name, False, msg, missing, mismatched, card_entries, manifest_used)
    return (False, msg, missing, mismatched, card_entries, manifest_used, report_path)


def run_verify_with_target_root(
    volume_path: str,
    target_root_path: str,
    media_only: bool = True,
    progress: Callable[[str, int, int], None] | None = None,
    send_notification: bool = True,
    stop_check: Callable[[], bool] | None = None,
) -> tuple[bool, str, list[str], list[str], dict[str, tuple[int, str | None]], dict[str, FileEntry] | None, str | None]:
    """
    按「目标路径/卷名」找同名文件夹内的 MHL，与卡内素材比对。
    """
    volume_path = os.path.abspath(os.path.normpath(volume_path))
    volume_name = os.path.basename(volume_path.rstrip(os.sep))
    log_dir = os.path.join(os.path.abspath(os.path.expanduser(target_root_path)), volume_name)
    return run_verify(
        volume_path,
        log_dir,
        media_only=media_only,
        progress=progress,
        send_notification=send_notification,
        stop_check=stop_check,
    )


# 监控 /Volumes 时忽略的卷名（系统盘等）
VOLUMES_IGNORE = frozenset({"Macintosh HD", "com.apple.TimeMachine.localsnapshots", "VM"})


def list_volumes() -> list[str]:
    """返回当前 /Volumes 下可用的卷路径（排除忽略项）。"""
    volumes_dir = "/Volumes"
    if not os.path.isdir(volumes_dir):
        return []
    result = []
    for name in os.listdir(volumes_dir):
        if name.startswith("."):
            continue
        if name in VOLUMES_IGNORE:
            continue
        path = os.path.join(volumes_dir, name)
        if os.path.isdir(path) and not os.path.islink(path):
            result.append(path)
    return result


def watch_and_verify_on_new_card(
    target_root_path: str,
    poll_interval: float = 2.0,
    media_only: bool = True,
    send_notification: bool = True,
    stop_flag: Callable[[], bool] | None = None,
    on_verify: Callable[
        [str, bool, str, list[str], list[str], dict[str, tuple[int, str | None]], dict[str, "FileEntry"] | None],
        None,
    ] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
) -> None:
    """
    后台轮询 /Volumes，检测到新插入的卡时，自动用「目标路径/卷名」下的 MHL 做校验。
    stop_flag: 返回 True 时停止监控。
    on_verify: 每次校验结束后调用。
    progress: 校验过程中回调 (path, current_index, total)，用于显示进度。
    """
    seen: set[str] = set()
    for p in list_volumes():
        seen.add(p)
    while True:
        if stop_flag and stop_flag():
            break
        time.sleep(poll_interval)
        current = set(list_volumes())
        new_volumes = current - seen
        seen = current
        for vol in new_volumes:
            ok, detail, missing, mismatched, card_entries, manifest_used, report_path = run_verify_with_target_root(
                vol,
                target_root_path,
                media_only=media_only,
                progress=progress,
                send_notification=send_notification,
            )
            if on_verify:
                on_verify(vol, ok, detail, missing, mismatched, card_entries, manifest_used)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="DIT 卡校验：扫描卡内素材并与目标路径下「同名文件夹」内 MHL 比对")
    parser.add_argument("volume", nargs="?", help="卡挂载路径，例如 /Volumes/R02（不填则仅监控模式需 --watch）")
    parser.add_argument(
        "-t", "--target",
        default="",
        help="目标根路径：在此路径下按卡名找同名文件夹，用该文件夹内的 MHL 比对",
    )
    parser.add_argument(
        "-l", "--log-dir",
        default="",
        help="直接指定 MHL 所在目录（与 -t 二选一；不指定时用 -t/目标路径/卡名）",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="监控 /Volumes，检测到新卡插入时自动用「目标路径/卡名」下 MHL 校验",
    )
    parser.add_argument("--all-files", action="store_true", help="校验所有文件，不限于常见素材扩展名")
    parser.add_argument("--no-notify", action="store_true", help="不发送 macOS 通知")
    args = parser.parse_args()

    if args.watch:
        if not args.target:
            print("监控模式需指定目标路径: -t /path/to/root", file=sys.stderr)
            sys.exit(2)
        print("监控中：插入新卡将自动用「目标路径/卡名」下 MHL 校验，Ctrl+C 退出")
        try:
            watch_and_verify_on_new_card(
                args.target,
                poll_interval=2.0,
                media_only=not args.all_files,
                send_notification=not args.no_notify,
            )
        except KeyboardInterrupt:
            print("\n已停止监控")
        sys.exit(0)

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

    def prog(path: str, bytes_done: int, bytes_total: int) -> None:
        pct = int(100 * bytes_done / bytes_total) if bytes_total > 0 else 0
        print(f"\r校验进度: {pct}% - {os.path.basename(path)[:50]}", end="", flush=True)

    ok, detail, missing, mismatched, card_entries, _, report_path = run_verify(
        volume,
        log_dir,
        media_only=not args.all_files,
        progress=prog,
        send_notification=not args.no_notify,
    )
    print()
    if report_path:
        print(f"报告已保存: {report_path}")
    if ok:
        print("结果: 通过")
        print("匹配: ", detail)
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
