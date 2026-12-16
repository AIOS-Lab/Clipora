"""macOS 全局快捷键监听。

与 Windows 版 ``WindowsHotkeyFilter`` 保持相同的对外接口：
``register_combo(modifiers, vk) -> bool``、``unregister()``、``registered``。

实现基于 ``NSEvent`` 全局/本地事件监控，比对虚拟键码与修饰键标志。
全局监听需要用户在「系统设置 → 隐私与安全性 → 辅助功能」中授权；
未授权时监控对象为空，注册返回 False，行为与 Windows 注册失败一致。
"""

from __future__ import annotations

from typing import Callable

# Windows 风格修饰键位（与 ui/media_keys.py 的 flags 字典一致）
MOD_ALT = 1
MOD_CONTROL = 2
MOD_SHIFT = 4
MOD_META = 8

# ANSI 字母 / 数字的 macOS 虚拟键码
_ANSI_KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7,
    "c": 8, "v": 9, "b": 10, "q": 11, "w": 12, "e": 13, "r": 14, "y": 15,
    "t": 16, "1": 18, "2": 19, "3": 20, "4": 21, "5": 22, "6": 23, "7": 24,
    "8": 25, "9": 26, "0": 29, "o": 31, "u": 32, "i": 33, "p": 35, "l": 37,
    "j": 38, "k": 40, "n": 45, "m": 46,
}

# F1 .. F24 的 macOS 虚拟键码
_FUNCTION_KEYCODES = (
    122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111,
    105, 107, 113, 114, 116, 117, 119, 121, 123, 124, 125, 126,
)


def _vk_to_keycode(vk: int) -> int | None:
    """把 Windows 风格虚拟键码换算为 macOS 虚拟键码。"""
    if 65 <= vk <= 90 or 48 <= vk <= 57:
        return _ANSI_KEYCODES.get(chr(vk).lower())
    if 112 <= vk <= 135:
        index = vk - 112
        if index < len(_FUNCTION_KEYCODES):
            return _FUNCTION_KEYCODES[index]
    return None


def _modifiers_to_flags(modifiers: int) -> int:
    from AppKit import (
        NSEventModifierFlagCommand,
        NSEventModifierFlagControl,
        NSEventModifierFlagOption,
        NSEventModifierFlagShift,
    )

    flags = 0
    if modifiers & MOD_CONTROL:
        flags |= NSEventModifierFlagControl
    if modifiers & MOD_SHIFT:
        flags |= NSEventModifierFlagShift
    if modifiers & MOD_ALT:
        flags |= NSEventModifierFlagOption
    if modifiers & MOD_META:
        flags |= NSEventModifierFlagCommand
    return flags


class MacHotkeyMonitor:
    """NSEvent 监控实现的全局快捷键，接口对齐 WindowsHotkeyFilter。"""

    def __init__(self, hotkey_id: int, callback: Callable[[], None]):
        self.hotkey_id = hotkey_id
        self.callback = callback
        self.registered = False
        self._key_code: int | None = None
        self._flags = 0
        self._global_monitor = None
        self._local_monitor = None

    def register_combo(self, modifiers: int, vk: int) -> bool:
        self._key_code = _vk_to_keycode(vk)
        if self._key_code is None:
            self.registered = False
            return False
        self._flags = _modifiers_to_flags(modifiers)

        from AppKit import NSEvent, NSEventMaskKeyDown

        self._global_monitor = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, self._handle
        )
        self._local_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, self._handle_local
        )
        self.registered = self._global_monitor is not None
        return self.registered

    def unregister(self) -> None:
        if not self.registered:
            return
        from AppKit import NSEvent

        if self._global_monitor is not None:
            NSEvent.removeMonitor_(self._global_monitor)
        if self._local_monitor is not None:
            NSEvent.removeMonitor_(self._local_monitor)
        self._global_monitor = None
        self._local_monitor = None
        self.registered = False

    def _handle(self, event) -> None:
        if self._matches(event):
            self.callback()

    def _handle_local(self, event):
        # 本地监控需要原样返回事件，避免吞掉按键。
        if self._matches(event):
            self.callback()
        return event

    def _matches(self, event) -> bool:
        if self._key_code is None or event.keyCode() != self._key_code:
            return False
        flags = event.modifierFlags()
        return (flags & self._flags) == self._flags
