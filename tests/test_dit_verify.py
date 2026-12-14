# -*- coding: utf-8 -*-
"""
01-dit-card-verify 自动化测试（仅依赖 Python 标准库 unittest）。
若当前测试环境未安装 C 扩展 xxhash，会自动启用测试专用的纯 Python XXH64 实现以完成全链路测试。
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def _install_test_xxhash_if_missing() -> bool:
    """若系统未安装 xxhash，则注入符合 XXH64 规范的测试用模块。返回是否使用了真实 xxhash。"""
    try:
        import xxhash  # noqa: F401
        return True
    except ImportError:
        pass

    MASK64 = 0xFFFFFFFFFFFFFFFF
    PRIME64_1 = 0x9E3779B185EBCA87
    PRIME64_2 = 0xC2B2AE3D27D4EB4F
    PRIME64_3 = 0x165667B19E3779F9
    PRIME64_4 = 0x85EBCA77C2B2AE63
    PRIME64_5 = 0x27D4EB2F165667C5

    def _rotl64(x: int, r: int) -> int:
        return ((x << r) | (x >> (64 - r))) & MASK64

    def _round64(acc: int, inp: int) -> int:
        acc = (acc + inp * PRIME64_2) & MASK64
        acc = _rotl64(acc, 31)
        return (acc * PRIME64_1) & MASK64

    def _merge_round64(acc: int, val: int) -> int:
        val = _round64(0, val)
        acc ^= val
        return (acc * PRIME64_1 + PRIME64_4) & MASK64

    class _PureXXH64:
        def __init__(self, data: bytes = b"", seed: int = 0) -> None:
            self._seed = seed & MASK64
            self._buf = bytearray()
            if data:
                self.update(data)

        def update(self, data: bytes) -> None:
            self._buf.extend(data)

        def intdigest(self) -> int:
            data = bytes(self._buf)
            length = len(data)
            p = 0
            if length >= 32:
                v1 = (self._seed + PRIME64_1 + PRIME64_2) & MASK64
                v2 = (self._seed + PRIME64_2) & MASK64
                v3 = self._seed & MASK64
                v4 = (self._seed - PRIME64_1) & MASK64
                limit = length - 32
                while p <= limit:
                    k1, k2, k3, k4 = struct.unpack_from("<4Q", data, p)
                    v1 = _round64(v1, k1)
                    v2 = _round64(v2, k2)
                    v3 = _round64(v3, k3)
                    v4 = _round64(v4, k4)
                    p += 32
                h64 = (
                    _rotl64(v1, 1) + _rotl64(v2, 7) + _rotl64(v3, 12) + _rotl64(v4, 18)
                ) & MASK64
                h64 = _merge_round64(h64, v1)
                h64 = _merge_round64(h64, v2)
                h64 = _merge_round64(h64, v3)
                h64 = _merge_round64(h64, v4)
            else:
                h64 = (self._seed + PRIME64_5) & MASK64

            h64 = (h64 + length) & MASK64

            while p + 8 <= length:
                (k1,) = struct.unpack_from("<Q", data, p)
                h64 ^= _round64(0, k1)
                h64 = (_rotl64(h64, 27) * PRIME64_1 + PRIME64_4) & MASK64
                p += 8

            if p + 4 <= length:
                (k1,) = struct.unpack_from("<I", data, p)
                h64 ^= (k1 * PRIME64_1) & MASK64
                h64 = (_rotl64(h64, 23) * PRIME64_2 + PRIME64_3) & MASK64
                p += 4

            while p < length:
                h64 ^= (data[p] * PRIME64_5) & MASK64
                h64 = (_rotl64(h64, 11) * PRIME64_1) & MASK64
                p += 1

            h64 ^= h64 >> 33
            h64 = (h64 * PRIME64_2) & MASK64
            h64 ^= h64 >> 29
            h64 = (h64 * PRIME64_3) & MASK64
            h64 ^= h64 >> 32
            return h64

        def hexdigest(self) -> str:
            return format(self.intdigest(), "016x")

    mod = types.ModuleType("xxhash")
    mod.xxh64 = _PureXXH64  # type: ignore[attr-defined]
    sys.modules["xxhash"] = mod
    return False


USING_NATIVE_XXHASH = _install_test_xxhash_if_missing()

import config_store  # noqa: E402
import hash_utils  # noqa: E402
import log_parser  # noqa: E402
import verify  # noqa: E402


def _write_bytes(path: str, data: bytes) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _write_text(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class TestHashUtils(unittest.TestCase):
    def test_xxh64be_reference_vectors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_file = _write_bytes(os.path.join(tmp, "empty.mov"), b"")
            self.assertEqual(hash_utils.xxh64be_file(empty_file), "ef46db3751d8e999")

            abc_file = _write_bytes(os.path.join(tmp, "abc.mov"), b"abc")
            self.assertEqual(hash_utils.xxh64be_file(abc_file), "44bc2cf5ad770999")


class TestLogParser(unittest.TestCase):
    def test_mhl_1_1_namespaced_and_non_namespaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mhl_ns = _write_text(
                os.path.join(tmp, "ns.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="1.1" xmlns="urn:mediahashlist:1.1">
  <hash>
    <file>A001/C001.MOV</file>
    <size>1024</size>
    <xxhash64be>0123456789abcdef</xxhash64be>
  </hash>
  <hash>
    <file>._C001.MOV</file>
    <size>4096</size>
    <xxhash64be>1111111111111111</xxhash64be>
  </hash>
</hashlist>
""",
            )
            entries = log_parser.load_mhl(mhl_ns)
            self.assertEqual(list(entries.keys()), ["A001/C001.MOV"])
            self.assertEqual(entries["A001/C001.MOV"].size, 1024)
            self.assertEqual(entries["A001/C001.MOV"].xxh64be, "0123456789abcdef")

            mhl_plain = _write_text(
                os.path.join(tmp, "plain.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="1.1">
  <hash>
    <file>B001/clip.mp4</file>
    <size>2048</size>
    <xxhash64be>FEDCBA9876543210</xxhash64be>
  </hash>
</hashlist>
""",
            )
            entries2 = log_parser.load_mhl(mhl_plain)
            self.assertIn("B001/clip.mp4", entries2)
            self.assertEqual(entries2["B001/clip.mp4"].xxh64be, "fedcba9876543210")

    def test_asc_mhl_2_0_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            asc_mhl = _write_text(
                os.path.join(tmp, "asc2.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="2.0" xmlns="urn:ASC:MHL:v2.0">
  <hashes>
    <hash>
      <path size="4096" lastmodificationdate="2026-04-01T10:00:00Z">CamA/A001C001.mov</path>
      <xxh64>44bc2cf5ad770999</xxh64>
    </hash>
    <hash>
      <path size="100">.hidden/skip.mov</path>
      <xxh64>ef46db3751d8e999</xxh64>
    </hash>
  </hashes>
</hashlist>
""",
            )
            entries = log_parser.load_mhl(asc_mhl)
            self.assertEqual(list(entries.keys()), ["CamA/A001C001.mov"])
            entry = entries["CamA/A001C001.mov"]
            self.assertEqual(entry.size, 4096)
            self.assertEqual(entry.xxh64be, "44bc2cf5ad770999")

    def test_xxhash64_le_not_confused_with_xxhash64be(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mhl_le_only = _write_text(
                os.path.join(tmp, "le_only.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="1.1">
  <hash>
    <file>clip.mov</file>
    <size>3</size>
    <xxhash64>990977adf52cbc44</xxhash64>
  </hash>
</hashlist>
""",
            )
            entries = log_parser.load_mhl(mhl_le_only)
            entry = entries["clip.mov"]
            self.assertIsNone(entry.xxh64be)
            self.assertEqual(entry.xxh64le, "990977adf52cbc44")

            res = log_parser.evaluate_manifests(
                {"clip.mov": (3, "44bc2cf5ad770999")},
                [(mhl_le_only, entries)],
            )
            self.assertIsNone(res.matched_log)
            self.assertEqual(res.mismatched, ["clip.mov"])
            self.assertIn("xxhash64", res.mismatch_reasons["clip.mov"])
            self.assertIn("缺少 XXH64BE", res.mismatch_reasons["clip.mov"])

    def test_hedge_txt_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            txt = _write_text(
                os.path.join(tmp, "hedge.txt"),
                """Destination: /R02/Project/AUDIO/TF70
-- Transferred files --
#:1 000_260226.wav
Path: 000_260226.wav
Size: 2048 bytes
Hash: 7b9f39ffa511ffd0

#:2 ._000_260226.wav
Path: ._000_260226.wav
Size: 4096 bytes
Hash: 1111111111111111
""",
            )
            entries = log_parser.load_hedge_txt(txt)
            self.assertEqual(list(entries.keys()), ["Project/AUDIO/TF70/000_260226.wav"])
            e = entries["Project/AUDIO/TF70/000_260226.wav"]
            self.assertEqual(e.size, 2048)
            self.assertEqual(e.xxh64be, "7b9f39ffa511ffd0")

    def test_p0_card_read_failure_never_passes(self) -> None:
        manifest = {
            "clip.mov": log_parser.FileEntry("clip.mov", 100, "0123456789abcdef"),
        }
        res = log_parser.evaluate_manifests(
            {"clip.mov": (100, None)},
            [("/logs/a.mhl", manifest)],
        )
        self.assertIsNone(res.matched_log)
        self.assertEqual(res.missing, [])
        self.assertEqual(res.mismatched, ["clip.mov"])
        self.assertEqual(res.mismatch_reasons["clip.mov"], "读卡失败")

        matched, missing, mismatched = log_parser.find_matching_manifest(
            {"clip.mov": (100, None)},
            [("/logs/a.mhl", manifest)],
        )
        self.assertIsNone(matched)
        self.assertEqual(mismatched, ["clip.mov"])

    def test_p0_mhl_missing_xxhash64be_never_passes(self) -> None:
        manifest = {
            "clip.mov": log_parser.FileEntry("clip.mov", 100, None),
        }
        res = log_parser.evaluate_manifests(
            {"clip.mov": (100, "0123456789abcdef")},
            [("/logs/md5_only.mhl", manifest)],
        )
        self.assertIsNone(res.matched_log)
        self.assertEqual(res.mismatched, ["clip.mov"])
        self.assertEqual(res.mismatch_reasons["clip.mov"], "MHL 缺少 XXH64BE")

    def test_best_matching_manifest_selection(self) -> None:
        card_entries = {
            "a.mov": (10, "aaaaaaaaaaaaaaaa"),
            "b.mov": (20, "bbbbbbbbbbbbbbbb"),
            "c.mov": (30, "cccccccccccccccc"),
        }
        mhl_wrong = {
            "other.mov": log_parser.FileEntry("other.mov", 10, "9999999999999999"),
        }
        mhl_closest = {
            "a.mov": log_parser.FileEntry("a.mov", 10, "aaaaaaaaaaaaaaaa"),
            "b.mov": log_parser.FileEntry("b.mov", 20, "bbbbbbbbbbbbbbbb"),
            "c.mov": log_parser.FileEntry("c.mov", 30, "dddddddddddddddd"),
        }
        res = log_parser.evaluate_manifests(
            card_entries,
            [("/logs/first_wrong.mhl", mhl_wrong), ("/logs/second_closest.mhl", mhl_closest)],
        )
        self.assertIsNone(res.matched_log)
        self.assertEqual(res.best_log, "/logs/second_closest.mhl")
        self.assertEqual(res.missing, [])
        self.assertEqual(res.mismatched, ["c.mov"])
        self.assertEqual(res.mismatch_reasons["c.mov"], "哈希不一致")


class TestVerifyWorkflow(unittest.TestCase):
    def test_default_media_extensions_unchanged_5_formats(self) -> None:
        self.assertEqual(
            verify.DEFAULT_MEDIA_EXTENSIONS,
            frozenset({".mov", ".mp4", ".mxf", ".wav", ".mp3"}),
        )

    def test_compare_card_to_entries_defaults_require_hash_true(self) -> None:
        card_entries = {"a.mov": (10, None)}
        target_entries = {"a.mov": log_parser.FileEntry("a.mov", 10, "aaaaaaaaaaaaaaaa")}
        missing, mismatched = verify._compare_card_to_entries(card_entries, target_entries)
        self.assertEqual(missing, [])
        self.assertEqual(mismatched, ["a.mov"])

    def test_hidden_files_and_non_media_filtered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            card = os.path.join(tmp, "Card01")
            _write_bytes(os.path.join(card, "clip.mov"), b"abc")
            _write_bytes(os.path.join(card, "._clip.mov"), b"appledouble")
            _write_bytes(os.path.join(card, ".DS_Store"), b"ds")
            _write_bytes(os.path.join(card, ".Spotlight-V100", "nested.mov"), b"hidden")
            _write_bytes(os.path.join(card, "notes.txt"), b"ignore me")

            entries = verify.scan_directory(card, extensions=verify.DEFAULT_MEDIA_EXTENSIONS)
            self.assertEqual(list(entries.keys()), ["clip.mov"])
            self.assertEqual(entries["clip.mov"], (3, "44bc2cf5ad770999"))

    def test_run_verify_mhl_pass_and_card_read_fail_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            card = os.path.join(tmp, "A001")
            target_root = os.path.join(tmp, "Backup")
            log_dir = os.path.join(target_root, "A001")
            report_root = os.path.join(tmp, "Reports")

            _write_bytes(os.path.join(card, "C001.MOV"), b"abc")
            _write_text(
                os.path.join(log_dir, "A001.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="1.1" xmlns="urn:mediahashlist:1.1">
  <hash>
    <file>C001.MOV</file>
    <size>3</size>
    <xxhash64be>44bc2cf5ad770999</xxhash64be>
  </hash>
</hashlist>
""",
            )

            orig_save = verify.save_verification_report

            def _save_to_tmp(*args, **kwargs):
                kwargs["primary_root"] = report_root
                kwargs["fallback_root"] = os.path.join(tmp, "FallbackReports")
                return orig_save(*args, **kwargs)

            with mock.patch.object(verify, "save_verification_report", side_effect=_save_to_tmp), \
                 mock.patch.object(verify, "send_macos_notification") as mock_notify:
                ok, detail, missing, mismatched, card_entries, ctx, report_path = verify.run_verify_with_target_root(
                    card, target_root, send_notification=True
                )
                self.assertTrue(ok)
                self.assertEqual(missing, [])
                self.assertEqual(mismatched, [])
                self.assertIsNotNone(report_path)
                self.assertTrue(os.path.isfile(report_path or ""))
                mock_notify.assert_called_once()

            # 模拟读卡失败（xxh64be_file 返回 None），绝不可放行
            with mock.patch.object(verify, "xxh64be_file", return_value=None), \
                 mock.patch.object(verify, "save_verification_report", side_effect=_save_to_tmp), \
                 mock.patch.object(verify, "send_macos_notification") as mock_notify:
                ok, detail, missing, mismatched, _, ctx, _ = verify.run_verify_with_target_root(
                    card, target_root, send_notification=False
                )
                self.assertFalse(ok)
                self.assertEqual(mismatched, ["C001.MOV"])
                self.assertIn("读卡失败", detail)
                self.assertIsNotNone(ctx)
                self.assertEqual(ctx.mismatch_reasons.get("C001.MOV"), "读卡失败")
                mock_notify.assert_not_called()

    def test_target_fallback_and_stage_callbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            card = os.path.join(tmp, "B002")
            target_root = os.path.join(tmp, "Backup")
            target_dir = os.path.join(target_root, "B002")
            report_root = os.path.join(tmp, "Reports")

            _write_bytes(os.path.join(card, "clip.mp4"), b"video-data-123")
            _write_bytes(os.path.join(target_dir, "clip.mp4"), b"video-data-123")

            orig_save = verify.save_verification_report

            def _save_to_tmp(*args, **kwargs):
                kwargs["primary_root"] = report_root
                kwargs["fallback_root"] = os.path.join(tmp, "FallbackReports")
                return orig_save(*args, **kwargs)

            stages: list[str] = []
            with mock.patch.object(verify, "save_verification_report", side_effect=_save_to_tmp), \
                 mock.patch.object(verify, "send_macos_notification"):
                # 关闭兜底时应直接失败
                ok_off, detail_off, _, _, _, _, _ = verify.run_verify_with_target_root(
                    card,
                    target_root,
                    send_notification=False,
                    allow_target_fallback=False,
                )
                self.assertFalse(ok_off)
                self.assertIn("未在日志目录中找到任何 MHL", detail_off)

                # 开启兜底时应通过，并按顺序触发阶段回调
                ok_on, detail_on, _, _, _, ctx_on, _ = verify.run_verify_with_target_root(
                    card,
                    target_root,
                    send_notification=False,
                    allow_target_fallback=True,
                    stage_callback=stages.append,
                )
                self.assertTrue(ok_on)
                self.assertIsNotNone(ctx_on)
                self.assertEqual(ctx_on.mode, "target_scan")
                self.assertEqual(stages, ["扫描卡内文件", "比对 MHL 清单", "校验目标目录"])

    def test_report_fallback_on_desktop_permission_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 用普通文件占据 primary_root 路径，触发 OSError（NotADirectoryError / FileExistsError）
            blocked_primary = _write_text(os.path.join(tmp, "blocked_desktop"), "not a dir")
            fallback_root = os.path.join(tmp, "fallback_logs")

            report_path = verify.save_verification_report(
                card_name="A001",
                result_ok=True,
                detail="校验通过",
                missing=[],
                mismatched=[],
                card_entries={"clip.mov": (3, "44bc2cf5ad770999")},
                compare_context=None,
                primary_root=blocked_primary,
                fallback_root=fallback_root,
            )
            self.assertIsNotNone(report_path)
            self.assertTrue((report_path or "").startswith(fallback_root))
            self.assertTrue(os.path.isfile(report_path or ""))

            # 当主目录和回退目录都失败时，应返回 None 而不抛异常
            blocked_fallback = _write_text(os.path.join(tmp, "blocked_fallback"), "not a dir")
            report_none = verify.save_verification_report(
                card_name="A001",
                result_ok=True,
                detail="校验通过",
                missing=[],
                mismatched=[],
                card_entries={},
                compare_context=None,
                primary_root=blocked_primary,
                fallback_root=blocked_fallback,
            )
            self.assertIsNone(report_none)

    def test_list_volumes_excludes_system_and_target_volumes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_volumes = os.path.join(tmp, "Volumes")
            for name in (
                "Macintosh HD",
                "Macintosh HD - Data",
                "Recovery",
                "Preboot",
                "Update",
                "VM",
                "com.apple.TimeMachine.localsnapshots",
                ".hidden_vol",
                "XsanTarget",
                "A001",
                "B002",
            ):
                os.makedirs(os.path.join(fake_volumes, name), exist_ok=True)

            target_sub = os.path.join(fake_volumes, "XsanTarget", "Project", "Day01")
            os.makedirs(target_sub, exist_ok=True)

            vols = sorted(
                os.path.basename(p)
                for p in verify.list_volumes(
                    exclude_paths=[target_sub],
                    volumes_dir=fake_volumes,
                )
            )
            self.assertEqual(vols, ["A001", "B002"])

    def test_run_verify_uses_best_matching_mhl_for_failure_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            card = os.path.join(tmp, "C003")
            target_root = os.path.join(tmp, "Backup")
            log_dir = os.path.join(target_root, "C003")
            report_root = os.path.join(tmp, "Reports")

            _write_bytes(os.path.join(card, "a.mov"), b"abc")
            _write_bytes(os.path.join(card, "b.mov"), b"def")
            _write_text(
                os.path.join(log_dir, "01_unrelated.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="1.1">
  <hash>
    <file>other.mov</file>
    <size>3</size>
    <xxhash64be>44bc2cf5ad770999</xxhash64be>
  </hash>
</hashlist>
""",
            )
            _write_text(
                os.path.join(log_dir, "02_closest.mhl"),
                """<?xml version="1.0" encoding="UTF-8"?>
<hashlist version="1.1">
  <hash>
    <file>a.mov</file>
    <size>3</size>
    <xxhash64be>44bc2cf5ad770999</xxhash64be>
  </hash>
  <hash>
    <file>b.mov</file>
    <size>3</size>
    <xxhash64be>0000000000000000</xxhash64be>
  </hash>
</hashlist>
""",
            )

            orig_save = verify.save_verification_report

            def _save_to_tmp(*args, **kwargs):
                kwargs["primary_root"] = report_root
                kwargs["fallback_root"] = os.path.join(tmp, "FallbackReports")
                return orig_save(*args, **kwargs)

            with mock.patch.object(verify, "save_verification_report", side_effect=_save_to_tmp), \
                 mock.patch.object(verify, "send_macos_notification"):
                ok, detail, missing, mismatched, _, ctx, report_path = verify.run_verify_with_target_root(
                    card, target_root, send_notification=False
                )
            self.assertFalse(ok)
            self.assertEqual(missing, [])
            self.assertEqual(mismatched, ["b.mov"])
            self.assertIsNotNone(ctx)
            self.assertEqual(os.path.basename(ctx.source_path), "02_closest.mhl")
            self.assertEqual(ctx.mismatch_reasons.get("b.mov"), "哈希不一致")
            self.assertIsNotNone(report_path)
            with open(report_path or "", "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("02_closest.mhl", content)
            self.assertIn("[哈希不一致]", content)

    def test_watch_propagates_stop_flag_and_excludes_target(self) -> None:
        stop_calls = [0]

        def stop_fn() -> bool:
            stop_calls[0] += 1
            return stop_calls[0] >= 4

        seen_exclude_args: list[object] = []
        vol_snapshots = [
            [],
            ["/Volumes/NewCard"],
        ]
        call_idx = [0]

        def fake_list_volumes(exclude_paths=None, volumes_dir="/Volumes"):
            seen_exclude_args.append(exclude_paths)
            i = min(call_idx[0], len(vol_snapshots) - 1)
            call_idx[0] += 1
            return list(vol_snapshots[i])

        captured_stop_check: list[object] = []

        def fake_run_verify(vol, target_root, **kwargs):
            captured_stop_check.append(kwargs.get("stop_check"))
            return (True, "ok", [], [], {}, None, None)

        with mock.patch.object(verify, "list_volumes", side_effect=fake_list_volumes), \
             mock.patch.object(verify, "run_verify_with_target_root", side_effect=fake_run_verify), \
             mock.patch.object(os.path, "isdir", return_value=True):
            verify.watch_and_verify_on_new_card(
                "/Volumes/BackupRoot/Proj",
                poll_interval=0.0,
                mount_settle_seconds=0.0,
                stop_flag=stop_fn,
            )

        self.assertTrue(seen_exclude_args)
        self.assertEqual(seen_exclude_args[0], ["/Volumes/BackupRoot/Proj"])
        self.assertEqual(captured_stop_check, [stop_fn])


class TestDropTargetHelpers(unittest.TestCase):
    def test_drop_target_imports_and_frame_math(self) -> None:
        import drop_target

        class _FakeWidget:
            def __init__(self, x, y, w, h):
                self._x, self._y, self._w, self._h = x, y, w, h

            def winfo_rootx(self):
                return self._x

            def winfo_rooty(self):
                return self._y

            def winfo_width(self):
                return self._w

            def winfo_height(self):
                return self._h

        root = _FakeWidget(100, 50, 960, 720)
        entry = _FakeWidget(180, 90, 600, 24)
        frame = drop_target._compute_frame(root, entry)
        self.assertEqual((frame.x, frame.y, frame.w, frame.h), (80, 720 - 40 - 24, 600, 24))

    def test_normalize_dropped_path_file_to_parent_dir(self) -> None:
        import gui

        with tempfile.TemporaryDirectory() as tmp:
            f = _write_bytes(os.path.join(tmp, "Card", "clip.mov"), b"x")
            self.assertEqual(gui._normalize_dropped_path(f), os.path.dirname(f))
            self.assertEqual(gui._normalize_dropped_path(tmp), os.path.abspath(tmp))


class TestConfigStore(unittest.TestCase):
    def test_save_and_load_config_and_corrupt_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = os.path.join(tmp, "sub", "config.json")
            defaults = config_store.load_config(cfg_file)
            self.assertEqual(defaults, config_store.DEFAULT_CONFIG)
            self.assertEqual(defaults["mode"], "auto")
            self.assertTrue(defaults["allow_target_fallback"])

            saved = config_store.save_config(
                {
                    "target_path": "/Volumes/Backup/Day01",
                    "mode": "manual",
                    "auto_unmount": False,
                    "allow_target_fallback": False,
                },
                path=cfg_file,
            )
            self.assertTrue(saved)
            loaded = config_store.load_config(cfg_file)
            self.assertEqual(
                loaded,
                {
                    "target_path": "/Volumes/Backup/Day01",
                    "mode": "manual",
                    "auto_unmount": False,
                    "allow_target_fallback": False,
                },
            )

            # 旧版无 config_version 配置升级时，保留 target_path，恢复默认 auto + allow_target_fallback=True
            _write_text(
                cfg_file,
                '{"target_path": "/Volumes/Legacy", "mode": "manual", "auto_unmount": true, "allow_target_fallback": false}',
            )
            migrated = config_store.load_config(cfg_file)
            self.assertEqual(migrated["target_path"], "/Volumes/Legacy")
            self.assertEqual(migrated["mode"], "auto")
            self.assertTrue(migrated["allow_target_fallback"])

            # 损坏 JSON 时应回退默认值而不崩溃
            _write_text(cfg_file, "{bad json")
            self.assertEqual(config_store.load_config(cfg_file), config_store.DEFAULT_CONFIG)


if __name__ == "__main__":
    unittest.main()
