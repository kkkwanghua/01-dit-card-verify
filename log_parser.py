# -*- coding: utf-8 -*-
"""
从指定目录加载校验清单：支持 MHL（含 xxhash64be）及 Hedge 相关格式。
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass
class FileEntry:
    """单条文件记录：相对路径、大小、XXH64BE。"""
    rel_path: str
    size: int
    xxh64be: str | None

    def norm_path(self) -> str:
        return rel_path_norm(self.rel_path)


def rel_path_norm(p: str) -> str:
    return p.replace("\\", "/").lstrip("/")


def should_skip_hidden_name(name: str) -> bool:
    """统一过滤 macOS 隐藏文件、AppleDouble 及隐藏目录。"""
    return name.startswith(".")


def should_skip_relpath(rel: str) -> bool:
    """相对路径任一段为隐藏名时跳过。"""
    norm = rel_path_norm(rel)
    if not norm:
        return False
    return any(should_skip_hidden_name(part) for part in norm.split("/"))


def _find_xxhash64be_el(hash_el: ET.Element, ns: dict[str, str] | None) -> ET.Element | None:
    """优先返回 xxhash64be 子节点（与 Hedge 一致），无则返回 xxhash64。"""
    cand_be: ET.Element | None = None
    cand_le: ET.Element | None = None
    for c in hash_el:
        t = c.tag if hasattr(c.tag, "lower") else str(c.tag)
        if t.endswith("xxhash64be") or t == "xxhash64be":
            cand_be = c
        elif t.endswith("xxhash64") or t == "xxhash64":
            cand_le = c
    return cand_be if cand_be is not None else cand_le


def _mhl_root_path_prefix(root: ET.Element) -> str:
    """
    从 MHL 根节点解析 <hedge><rootPath>，返回相对卷根的路径前缀（用于与卡上路径一致）。
    
    关键逻辑：MHL 文件中的 <file> 路径是相对于 rootPath 的，而卡扫描的路径是相对于卡根目录的。
    
    场景分析：
    1. rootPath 以 /Volumes/卷名/ 开头，且后面只有卷名（无子路径）：
       例：/Volumes/TF11/ → 说明 MHL 是在卡上生成的，file 路径就是卡内相对路径，前缀为 ""
    2. rootPath 以 /Volumes/卷名/ 开头，但后面有子路径：
       例：/Volumes/R02/项目/Original/ → 说明 MHL 是在目标路径生成的（拷贝后的位置），
       file 路径是相对于这个目标路径的，就是卡上的相对路径，前缀仍为 ""
    3. rootPath 不以 /Volumes/ 开头：
       例：/Users/admin/Desktop/... → 同样，file 路径是相对于目标路径的，前缀为 ""
    
    结论：MHL 文件中的 <file> 路径已经是相对于 rootPath 的相对路径，也就是卡上的相对路径。
    无论 rootPath 是什么，我们都不需要添加前缀，直接使用 file 路径即可。
    """
    # 始终返回空字符串，因为 MHL 中的 file 路径就是卡上的相对路径
    return ""


def _parse_mhl_file(path: str) -> Iterator[FileEntry]:
    """解析单个 MHL 文件，产出 FileEntry。支持 <hedge><rootPath> 以与卡上路径对齐。"""
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except (ET.ParseError, OSError):
        return
    prefix = _mhl_root_path_prefix(root)
    # 命名空间可能为 hashlist 或空
    ns = {"mhl": "urn:mediahashlist:1.1"}
    for hash_el in root.findall(".//mhl:hash", ns):
        if hash_el is None:
            continue
        file_el = hash_el.find("mhl:file", ns) or hash_el.find("file")
        size_el = hash_el.find("mhl:size", ns) or hash_el.find("size")
        xx_el = _find_xxhash64be_el(hash_el, ns)
        if file_el is None or file_el.text is None:
            continue
        file_text = rel_path_norm(file_el.text.strip())
        if not file_text:
            continue
        rel = (prefix + "/" + file_text) if prefix else file_text
        rel = rel_path_norm(rel)
        if should_skip_relpath(rel):
            continue
        try:
            size = int(size_el.text) if size_el is not None and size_el.text else 0
        except (TypeError, ValueError):
            size = 0
        xx = None
        if xx_el is not None and xx_el.text:
            xx = xx_el.text.strip().lower()
            if len(xx) != 16 or not all(c in "0123456789abcdef" for c in xx):
                xx = None
        yield FileEntry(rel_path=rel, size=size, xxh64be=xx)
    # 无命名空间
    for hash_el in root.findall(".//hash"):
        file_el = hash_el.find("file")
        size_el = hash_el.find("size")
        xx_el = _find_xxhash64be_el(hash_el, None)
        if file_el is None or file_el.text is None:
            continue
        file_text = rel_path_norm(file_el.text.strip())
        if not file_text:
            continue
        rel = (prefix + "/" + file_text) if prefix else file_text
        rel = rel_path_norm(rel)
        if should_skip_relpath(rel):
            continue
        try:
            size = int(size_el.text) if size_el is not None and size_el.text else 0
        except (TypeError, ValueError):
            size = 0
        xx = None
        if xx_el is not None and xx_el.text:
            xx = xx_el.text.strip().lower()
            if len(xx) != 16 or not all(c in "0123456789abcdef" for c in xx):
                xx = None
        yield FileEntry(rel_path=rel, size=size, xxh64be=xx)


def load_mhl(path: str) -> dict[str, FileEntry]:
    """加载单个 MHL，返回 rel_path -> FileEntry（后者归一化路径）。"""
    out: dict[str, FileEntry] = {}
    for e in _parse_mhl_file(path):
        out[e.norm_path()] = e
    return out


def _parse_hedge_txt(path: str) -> dict[str, FileEntry]:
    """
    解析 Hedge Log .txt 格式。
    格式示例:
      Destination: /R02/超燃青春的合唱/01_Data/02_Rename/20260226/AUDIO/TF/70
      -- Transferred files --
      #:1 000_260226.wav
      Path: 000_260226.wav
      Size: 2147385344 bytes
      Hash: 7b9f39ffa511ffd0
    """
    out: dict[str, FileEntry] = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return out
    prefix = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("Destination:"):
            dest = line.split("Destination:", 1)[1].strip().strip("/")
            # 去掉卷名（第一段），得到相对卷根的路径
            parts = dest.split("/")
            if len(parts) > 1:
                prefix = "/".join(parts[1:])
            else:
                prefix = ""
            prefix = rel_path_norm(prefix)
            i += 1
            continue
        if line.strip() == "-- Transferred files --":
            i += 1
            while i < len(lines):
                # 块以 #: 开头，接着文件名
                head = lines[i]
                i += 1
                if not head.strip():
                    continue
                if not head.lstrip().startswith("#:") and "Path:" not in head:
                    break
                path_val = None
                size_val = None
                hash_val = None
                if head.lstrip().startswith("#:"):
                    # #:1 000_260226.wav -> 文件名在同行
                    parts = head.split(None, 2)
                    if len(parts) >= 3:
                        path_val = parts[2].strip()
                while i < len(lines):
                    l = lines[i]
                    if l.strip() == "" or (l.lstrip().startswith("#:") and "Path:" not in l):
                        break
                    if l.strip().startswith("Path:"):
                        path_val = l.split("Path:", 1)[1].strip()
                    elif l.strip().startswith("Size:"):
                        s = l.split("Size:", 1)[1].strip().replace(",", "").replace(" bytes", "").strip()
                        try:
                            size_val = int(s)
                        except ValueError:
                            pass
                    elif l.strip().startswith("Hash:"):
                        hash_val = l.split("Hash:", 1)[1].strip().lower()
                        if len(hash_val) != 16 or not all(c in "0123456789abcdef" for c in hash_val):
                            hash_val = None
                    i += 1
                if path_val is not None and size_val is not None:
                    rel = (prefix + "/" + path_val) if prefix else path_val
                    rel = rel_path_norm(rel)
                    if should_skip_relpath(rel):
                        continue
                    out[rel] = FileEntry(rel_path=rel, size=size_val, xxh64be=hash_val)
            continue
        i += 1
    return out


def load_hedge_txt(path: str) -> dict[str, FileEntry]:
    """加载单个 Hedge Log .txt，返回 rel_path -> FileEntry。"""
    return _parse_hedge_txt(path)


def load_log_directory(
    log_dir: str,
    extensions: tuple[str, ...] = (".mhl", ".xml"),
) -> list[tuple[str, dict[str, FileEntry]]]:
    """
    遍历目录及子目录，加载 MHL/XML 或 TXT 清单。
    extensions 为 (.mhl,.xml) 时用 load_mhl；含 .txt 时用 load_hedge_txt。
    返回 [(log_path, {rel_path: FileEntry}), ...]
    """
    results: list[tuple[str, dict[str, FileEntry]]] = []
    log_dir = os.path.abspath(os.path.expanduser(log_dir))
    if not os.path.isdir(log_dir):
        return results
    use_mhl = any(e in (".mhl", ".xml") for e in extensions)
    use_txt = ".txt" in extensions
    for root, dirs, files in os.walk(log_dir):
        dirs[:] = [d for d in dirs if not should_skip_hidden_name(d)]
        for name in files:
            if should_skip_hidden_name(name):
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext not in extensions:
                continue
            path = os.path.join(root, name)
            manifest: dict[str, FileEntry] = {}
            if use_mhl and ext in (".mhl", ".xml"):
                manifest = load_mhl(path)
            elif use_txt and ext == ".txt":
                manifest = load_hedge_txt(path)
            if manifest:
                results.append((path, manifest))
    return results


def find_matching_manifest(
    card_entries: dict[str, tuple[int, str | None]],
    log_manifests: list[tuple[str, dict[str, FileEntry]]],
) -> tuple[str | None, list[str], list[str]]:
    """
    在已加载的日志清单中找一个与卡上文件完全匹配的（路径+大小+xxh64be）。
    card_entries: norm_rel_path -> (size, xxh64be)
    返回 (匹配的 log_path, 缺失文件列表, 哈希不一致文件列表)。
    若找不到任一完全匹配，返回 (None, [], []) 或 (None, missing, mismatched)。
    """
    for log_path, manifest in log_manifests:
        missing: list[str] = []
        mismatched: list[str] = []
        for rel, (size, xx) in card_entries.items():
            e = manifest.get(rel)
            if e is None:
                missing.append(rel)
                continue
            if e.size != size:
                mismatched.append(rel)
                continue
            if xx is not None and e.xxh64be is not None and xx != e.xxh64be:
                mismatched.append(rel)
        if not missing and not mismatched:
            return (log_path, [], [])
    # 用第一个日志做“最佳匹配”报告
    if not log_manifests:
        return (None, list(card_entries), [])
    log_path, manifest = log_manifests[0]
    missing = []
    mismatched = []
    for rel, (size, xx) in card_entries.items():
        e = manifest.get(rel)
        if e is None:
            missing.append(rel)
        elif e.size != size:
            mismatched.append(rel)
        elif xx is not None and e.xxh64be is not None and xx != e.xxh64be:
            mismatched.append(rel)
    return (None, missing, mismatched)
