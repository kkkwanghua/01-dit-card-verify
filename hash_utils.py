# -*- coding: utf-8 -*-
"""
XXH64BE 哈希计算，与 Hedge OffShoot 默认校验一致。
"""
from __future__ import annotations

import os
from typing import BinaryIO, Callable

import xxhash


def xxh64be_stream(
    f: BinaryIO,
    chunk: int = 8 * 1024 * 1024,
    stop_check: Callable[[], bool] | None = None,
    progress: Callable[[int], None] | None = None,
) -> str | None:
    """对文件流计算 XXH64 并以大端 16 位十六进制返回（与 Hedge XXH64BE 一致）。
    stop_check 返回 True 时中止并返回 None。
    progress 在每读取一个块后回调，参数为本次读取的字节数。
    """
    h = xxhash.xxh64()
    while True:
        if stop_check and stop_check():
            return None
        data = f.read(chunk)
        if not data:
            break
        h.update(data)
        if progress:
            progress(len(data))
    # 64-bit 大端十六进制，16 字符（8 字节）
    return format(h.intdigest() & 0xFFFFFFFFFFFFFFFF, "016x")


def xxh64be_file(
    path: str,
    chunk: int = 8 * 1024 * 1024,
    stop_check: Callable[[], bool] | None = None,
    progress: Callable[[int], None] | None = None,
) -> str | None:
    """对本地文件计算 XXH64BE，失败或中止返回 None。
    progress 在每读取一个块后回调，参数为本次读取的字节数。
    """
    try:
        with open(path, "rb") as f:
            return xxh64be_stream(f, chunk, stop_check=stop_check, progress=progress)
    except (OSError, IOError):
        return None


def normalize_relpath(rel: str) -> str:
    """统一相对路径格式：正斜杠、无前导斜杠。"""
    return rel.replace("\\", "/").lstrip("/")
