#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
macOS 原生文件/文件夹拖放支持（纯标准库，ctypes + Objective-C 运行时）。
不依赖 tkinterdnd2 / pyobjc，可直接打包进自包含 .app。

与 04-Video-Remux 采用同一原生实现：
  - 使用 objc_getProtocol 并声明 64 位 restype/argtypes，消除指针截断隐患。
  - 精确匹配 NSDraggingDestination 协议 ABI 签名：
    draggingEntered:/draggingUpdated: (Q@:@)、prepareForDragOperation:/performDragOperation: (c@:@ BOOL)。
  - 同时兼容 NSFilenamesPboardType 与 public.file-url (NSPasteboardTypeFileURL)。
  - 将 mouseDown/mouseUp/mouseDragged/rightMouseDown/rightMouseUp/scrollWheel
    透传给 superview (TKContentView)，完整保留 ttk.Entry 光标定位、双击全选、拖选与右键菜单能力。
  - 监听窗口与控件 <Configure> 事件实时同步 NSView frame，解决窗口缩放后拖放热区错位。
  - 日志写入 ~/Library/Logs/DITCardVerify/drop.log 并支持 5MB 轮转。
"""
from __future__ import annotations

import ctypes
import datetime
import os
import sys

P = ctypes.c_void_p
IDX = ctypes.c_size_t          # NSUInteger / NSDragOperation (64-bit)
BOOL = ctypes.c_int8           # macOS 64-bit BOOL 为 signed char（1 字节）

LOG_DIR = os.path.expanduser("~/Library/Logs/DITCardVerify")
DROP_LOG_PATH = os.path.join(LOG_DIR, "drop.log")


class NSRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("w", ctypes.c_double),
        ("h", ctypes.c_double),
    ]


def _rotate_log_if_needed(path: str, max_bytes: int = 5 * 1024 * 1024) -> None:
    try:
        if os.path.isfile(path) and os.path.getsize(path) > max_bytes:
            backup = path + ".1"
            if os.path.exists(backup):
                os.remove(backup)
            os.replace(path, backup)
    except OSError:
        pass


def _dlog(msg: str) -> None:
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        _rotate_log_if_needed(DROP_LOG_PATH)
        with open(DROP_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(
                "[%s] %s\n"
                % (datetime.datetime.now().isoformat(timespec="milliseconds"), msg)
            )
    except Exception:
        pass


_is_mac = sys.platform == "darwin"
_objc = None
_MSGSEND_ADDR = None
_msg_cache: dict = {}
_filename_type_obj = None
_file_url_type_obj = None

_callbacks: dict = {}     # token -> {"drop": fn, "click": fn}
_views: dict = {}         # token -> view ptr（防止 GC）
_view_meta: dict = {}     # int(view ptr) -> token
_keep_alive: list = []    # IMP 函数指针 + 持有的 OC 对象，防止 GC
_sync_fns: list = []      # 所有已注册控件的 frame/显隐同步函数
_class_ready = False
_drop_class = None


def _load():
    global _objc, _MSGSEND_ADDR
    if _objc is not None:
        return _objc
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    ctypes.CDLL(
        "/System/Library/Frameworks/Foundation.framework/Foundation",
        mode=ctypes.RTLD_GLOBAL,
    )
    ctypes.CDLL(
        "/System/Library/Frameworks/AppKit.framework/AppKit",
        mode=ctypes.RTLD_GLOBAL,
    )
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.objc_getClass.restype = P
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = P
    objc.objc_allocateClassPair.argtypes = [P, ctypes.c_char_p, IDX]
    objc.objc_allocateClassPair.restype = P
    objc.objc_registerClassPair.argtypes = [P]
    objc.objc_registerClassPair.restype = None
    objc.class_addMethod.argtypes = [P, P, P, ctypes.c_char_p]
    objc.class_addMethod.restype = ctypes.c_int
    objc.class_addProtocol.argtypes = [P, P]
    objc.class_addProtocol.restype = ctypes.c_int
    objc.objc_getProtocol.argtypes = [ctypes.c_char_p]
    objc.objc_getProtocol.restype = P
    objc.objc_msgSend.restype = P
    objc.objc_msgSend.argtypes = [P, P]
    _MSGSEND_ADDR = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    _objc = objc
    return objc


def _msg(restype, *argtypes):
    """按 (返回类型, 参数类型...) 返回独立的 objc_msgSend 函数指针。"""
    key = (restype, argtypes)
    fn = _msg_cache.get(key)
    if fn is None:
        proto = ctypes.CFUNCTYPE(restype, P, P, *argtypes)
        fn = proto(_MSGSEND_ADDR)
        _msg_cache[key] = fn
    return fn


def _cls(name: str):
    return _load().objc_getClass(name.encode())


def _seln(name: str):
    return _load().sel_registerName(name.encode())


def _send(obj, sel, *args):
    return _msg(P, *([P] * len(args)))(obj, sel, *args)


def _send_count(obj, sel):
    return _msg(IDX)(obj, sel)


def _send_bool_p(obj, sel, arg):
    return _msg(BOOL, P)(obj, sel, arg)


def _send_cstr(obj, sel):
    return _msg(ctypes.c_char_p)(obj, sel)


def _alloc_nsstring(utf8_bytes: bytes):
    ns = _msg(P)(_cls("NSString"), _seln("alloc"))
    ns = _msg(P, ctypes.c_char_p)(ns, _seln("initWithUTF8String:"), utf8_bytes)
    _keep_alive.append(ns)
    return ns


def _filename_type():
    global _filename_type_obj
    if _filename_type_obj is None:
        _filename_type_obj = _alloc_nsstring(b"NSFilenamesPboardType")
    return _filename_type_obj


def _file_url_type():
    global _file_url_type_obj
    if _file_url_type_obj is None:
        _file_url_type_obj = _alloc_nsstring(b"public.file-url")
    return _file_url_type_obj


def _cb_for(view_ptr):
    token = _view_meta.get(int(view_ptr))
    return _callbacks.get(token) if token else None


def _has_file_payload(sender) -> bool:
    """判断拖拽剪贴板是否包含文件/文件夹。"""
    try:
        pboard = _send(sender, _seln("draggingPasteboard"))
        if not pboard:
            return False
        types_arr = _send(pboard, _seln("types"))
        if not types_arr:
            return False
        contains = _seln("containsObject:")
        if _send_bool_p(types_arr, contains, _filename_type()):
            return True
        if _send_bool_p(types_arr, contains, _file_url_type()):
            return True
    except Exception:
        pass
    return False


def _extract_dropped_path(sender) -> str | None:
    """优先从 NSFilenamesPboardType 提取路径，回退到 public.file-url (NSURL)。"""
    pboard = _send(sender, _seln("draggingPasteboard"))
    if not pboard:
        return None

    arr = _msg(P, P)(pboard, _seln("propertyListForType:"), _filename_type())
    if arr:
        cnt = _send_count(arr, _seln("count"))
        if cnt >= 1:
            ns_path = _msg(P, IDX)(arr, _seln("objectAtIndex:"), 0)
            if ns_path:
                cpath = _send_cstr(ns_path, _seln("UTF8String"))
                if cpath:
                    return cpath.decode("utf-8", "replace")

    url_str = _msg(P, P)(pboard, _seln("stringForType:"), _file_url_type())
    if url_str:
        nsurl = _msg(P, P)(_cls("NSURL"), _seln("URLWithString:"), url_str)
        if nsurl:
            ns_path = _send(nsurl, _seln("path"))
            if ns_path:
                cpath = _send_cstr(ns_path, _seln("UTF8String"))
                if cpath:
                    return cpath.decode("utf-8", "replace")
    return None


IMP_DRAG = ctypes.CFUNCTYPE(IDX, P, P, P)
IMP_BOOL = ctypes.CFUNCTYPE(BOOL, P, P, P)
IMP_VOID = ctypes.CFUNCTYPE(None, P, P, P)


def _imp_entered(self_, cmd, sender):
    return 1 if _has_file_payload(sender) else 0


def _imp_updated(self_, cmd, sender):
    return 1 if _has_file_payload(sender) else 0


def _imp_prepare(self_, cmd, sender):
    return 1 if _has_file_payload(sender) else 0


def _imp_perform(self_, cmd, sender):
    try:
        _dlog("performDragOperation 回调进入")
        cbs = _cb_for(self_)
        if not cbs or not cbs.get("drop"):
            _dlog("无 drop 回调，返回 NO")
            return 0
        path = _extract_dropped_path(sender)
        if not path:
            _dlog("未能从剪贴板提取文件路径")
            return 0
        _dlog("拖入路径: %s" % path)
        cbs["drop"](path)
        _dlog("drop 回调完成")
        return 1
    except Exception as e:
        _dlog("perform 异常: %r" % (e,))
        return 0


def _make_event_forwarder(sel_name: str, notify_click: bool = False):
    """将鼠标/滚轮事件转发给 superview (TKContentView)，避免遮挡输入框交互。"""
    def _imp(self_, cmd, event):
        try:
            superview = _send(self_, _seln("superview"))
            if superview:
                _msg(None, P)(superview, _seln(sel_name), event)
            if notify_click:
                cbs = _cb_for(self_)
                if cbs and cbs.get("click"):
                    cbs["click"]()
        except Exception:
            pass
    return _imp


def _build_class():
    global _class_ready, _drop_class
    if _class_ready:
        return _drop_class
    objc = _load()
    name = b"DITVerifyDropView1"
    newcls = objc.objc_allocateClassPair(_cls("NSView"), name, 0)
    if not newcls:
        _drop_class = objc.objc_getClass(name)
        _class_ready = True
        return _drop_class

    for sel_name, fn in [
        ("draggingEntered:", _imp_entered),
        ("draggingUpdated:", _imp_updated),
    ]:
        imp = IMP_DRAG(fn)
        objc.class_addMethod(newcls, _seln(sel_name), ctypes.cast(imp, P), b"Q@:@")
        _keep_alive.append(imp)

    for sel_name, fn in [
        ("prepareForDragOperation:", _imp_prepare),
        ("performDragOperation:", _imp_perform),
    ]:
        imp = IMP_BOOL(fn)
        objc.class_addMethod(newcls, _seln(sel_name), ctypes.cast(imp, P), b"c@:@")
        _keep_alive.append(imp)

    for sel_name, notify_click in [
        ("mouseDown:", True),
        ("mouseUp:", False),
        ("mouseDragged:", False),
        ("rightMouseDown:", False),
        ("rightMouseUp:", False),
        ("scrollWheel:", False),
    ]:
        imp = IMP_VOID(_make_event_forwarder(sel_name, notify_click=notify_click))
        objc.class_addMethod(newcls, _seln(sel_name), ctypes.cast(imp, P), b"v@:@")
        _keep_alive.append(imp)

    try:
        proto = objc.objc_getProtocol(b"NSDraggingDestination")
        if proto:
            objc.class_addProtocol(newcls, proto)
    except Exception:
        pass

    objc.objc_registerClassPair(newcls)
    _drop_class = newcls
    _class_ready = True
    return newcls


def _compute_frame(root, widget) -> NSRect:
    """计算 Tk 控件相对于 NSWindow contentView 左下角的 NSRect。"""
    rx = widget.winfo_rootx() - root.winfo_rootx()
    ry = widget.winfo_rooty() - root.winfo_rooty()
    w = max(1, widget.winfo_width())
    h = max(1, widget.winfo_height())
    win_h = max(1, root.winfo_height())
    mac_y = win_h - ry - h
    return NSRect(rx, mac_y, w, h)


def sync_all() -> None:
    """强制同步所有已注册拖放热区的位置与显隐状态（Notebook 切换标签页时调用）。"""
    for fn in list(_sync_fns):
        try:
            fn()
        except Exception:
            pass


def enable_drop(root, widget, on_drop, on_click=None) -> bool:
    """让控件支持拖放文件夹/文件；窗口缩放或 Notebook 切页时自动同步热区位置与显隐。"""
    if not _is_mac:
        return False
    try:
        _dlog("enable_drop 开始")
        root.update_idletasks()
        cls = _build_class()

        nsapp = _send(_cls("NSApplication"), _seln("sharedApplication"))
        window = _send(nsapp, _seln("keyWindow")) or _send(nsapp, _seln("mainWindow"))
        if not window:
            wins = _send(nsapp, _seln("windows"))
            if wins and _send_count(wins, _seln("count")) > 0:
                window = _msg(P, IDX)(wins, _seln("objectAtIndex:"), 0)
        if not window:
            _dlog("未找到 NSWindow")
            return False
        content = _send(window, _seln("contentView"))
        if not content:
            _dlog("未找到 contentView")
            return False

        is_mapped = bool(widget.winfo_ismapped())
        frame = _compute_frame(root, widget) if is_mapped else NSRect(0, 0, 1, 1)
        inst = _msg(P, NSRect)(
            _send(cls, _seln("alloc")), _seln("initWithFrame:"), frame
        )

        arr = _send(_cls("NSMutableArray"), _seln("array"))
        _msg(None, P)(arr, _seln("addObject:"), _filename_type())
        _msg(None, P)(arr, _seln("addObject:"), _file_url_type())
        _msg(None, P)(inst, _seln("registerForDraggedTypes:"), arr)
        _msg(None, BOOL)(inst, _seln("setHidden:"), 0 if is_mapped else 1)
        _msg(None, P)(content, _seln("addSubview:"), inst)

        token = str(id(on_drop))
        _callbacks[token] = {"drop": on_drop, "click": on_click}
        _views[token] = inst
        _view_meta[int(inst)] = token

        pending = {"id": None}

        def _sync_frame():
            pending["id"] = None
            try:
                if not root.winfo_exists() or not widget.winfo_exists():
                    return
                if not widget.winfo_ismapped():
                    _msg(None, BOOL)(inst, _seln("setHidden:"), 1)
                    return
                new_frame = _compute_frame(root, widget)
                _msg(None, NSRect)(inst, _seln("setFrame:"), new_frame)
                _msg(None, BOOL)(inst, _seln("setHidden:"), 0)
            except Exception:
                pass

        def _schedule_sync(_event=None):
            if pending["id"] is None:
                try:
                    pending["id"] = root.after_idle(_sync_frame)
                except Exception:
                    pass

        _sync_fns.append(_sync_frame)
        root.bind("<Configure>", _schedule_sync, add="+")
        widget.bind("<Configure>", _schedule_sync, add="+")
        widget.bind("<Map>", _schedule_sync, add="+")
        widget.bind("<Unmap>", _schedule_sync, add="+")

        _dlog("enable_drop 成功, token=%s, mapped=%s" % (token, is_mapped))
        return True
    except Exception as e:
        _dlog("enable_drop 失败: %r" % (e,))
        return False
