"""跨平台粘贴注入桥接。

Windows 分支沿用浮窗里的 Win32 按键事件；macOS 分支通过 Quartz 事件后置发送
``Cmd+V``。合成事件需要辅助功能权限，未授权时事件会被系统静默丢弃。
"""

from __future__ import annotations

import sys

# macOS 虚拟键码
_KVK_ANSI_V = 9
_KVK_COMMAND = 55


def post_cmd_v() -> None:
    """在当前前台应用粘贴剪贴板内容（macOS 后置 Cmd+V）。"""
    if sys.platform != "darwin":
        return
    try:
        from Quartz import (
            CGEventCreateKeyboardEvent,
            CGEventPost,
            CGEventSourceCreate,
            kCGEventSourceStateHIDSystemState,
            kCGHIDEventTap,
        )
    except Exception:
        return

    source = CGEventSourceCreate(kCGEventSourceStateHIDSystemState)
    if source is None:
        return
    try:
        events = (
            (_KVK_COMMAND, True),
            (_KVK_ANSI_V, True),
            (_KVK_ANSI_V, False),
            (_KVK_COMMAND, False),
        )
        for key_code, down in events:
            event = CGEventCreateKeyboardEvent(source, key_code, down)
            if event is not None:
                CGEventPost(kCGHIDEventTap, event)
    except Exception:
        pass


def has_accessibility_permission() -> bool:
    """当前进程是否已获得辅助功能（合成事件）权限。非 macOS 返回 True。"""
    if sys.platform != "darwin":
        return True
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return False
