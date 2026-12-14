# -*- coding: utf-8 -*-
"""
GUI 配置持久化：保存至 ~/Library/Application Support/DITCardVerify/config.json。
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any

DEFAULT_CONFIG_PATH = os.path.expanduser(
    "~/Library/Application Support/DITCardVerify/config.json"
)

CONFIG_VERSION = 2

DEFAULT_CONFIG: dict[str, Any] = {
    "target_path": "",
    "mode": "auto",
    "auto_unmount": True,
    "allow_target_fallback": True,
}


def load_config(path: str | None = None) -> dict[str, Any]:
    """读取持久化配置，文件缺失或损坏时安全回退到默认值。"""
    cfg = dict(DEFAULT_CONFIG)
    cfg_path = path or DEFAULT_CONFIG_PATH
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError, TypeError):
        return cfg

    if not isinstance(raw, dict):
        return cfg

    raw_ver = raw.get("config_version", 1)
    is_legacy = not isinstance(raw_ver, int) or raw_ver < CONFIG_VERSION

    target_path = raw.get("target_path")
    if isinstance(target_path, str):
        cfg["target_path"] = target_path

    mode = raw.get("mode")
    if not is_legacy and mode in ("auto", "manual"):
        cfg["mode"] = mode

    auto_unmount = raw.get("auto_unmount")
    if isinstance(auto_unmount, bool):
        cfg["auto_unmount"] = auto_unmount

    allow_fallback = raw.get("allow_target_fallback")
    if not is_legacy and isinstance(allow_fallback, bool):
        cfg["allow_target_fallback"] = allow_fallback

    return cfg


def save_config(cfg: dict[str, Any], path: str | None = None) -> bool:
    """以原子替换方式写入配置，失败时返回 False。"""
    cfg_path = path or DEFAULT_CONFIG_PATH
    payload = {
        "config_version": CONFIG_VERSION,
        "target_path": str(cfg.get("target_path", "")),
        "mode": cfg.get("mode") if cfg.get("mode") in ("auto", "manual") else "auto",
        "auto_unmount": bool(cfg.get("auto_unmount", True)),
        "allow_target_fallback": bool(cfg.get("allow_target_fallback", True)),
    }
    parent = os.path.dirname(os.path.abspath(cfg_path))
    tmp_path: str | None = None
    try:
        os.makedirs(parent, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".config_", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        os.replace(tmp_path, cfg_path)
        return True
    except OSError:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False
