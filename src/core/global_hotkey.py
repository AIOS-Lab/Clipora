from __future__ import annotations

import ctypes
from ctypes import wintypes

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal


class HotkeyBridge(QObject):
    quick_paste_signal = pyqtSignal()


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class WindowsHotkeyFilter(QAbstractNativeEventFilter):
    """Use the Windows message queue for global hotkeys instead of a keyboard hook."""

    WM_HOTKEY = 0x0312
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    VK_V = ord("V")

    def __init__(self, hotkey_id: int, callback, user32=None):
        super().__init__()
        self.hotkey_id = hotkey_id
        self.callback = callback
        self.user32 = user32 or getattr(getattr(ctypes, "windll", None), "user32", None)
        self.registered = False

    def register(self) -> bool:
        if self.user32 is None:
            return False
        modifiers = self.MOD_CONTROL | self.MOD_SHIFT
        self.registered = bool(self.user32.RegisterHotKey(None, self.hotkey_id, modifiers, self.VK_V))
        return self.registered

    def unregister(self) -> None:
        if self.registered and self.user32 is not None:
            try:
                self.user32.UnregisterHotKey(None, self.hotkey_id)
            finally:
                self.registered = False

    def nativeEventFilter(self, event_type, message):
        try:
            msg = _MSG.from_address(int(message))
        except (TypeError, ValueError, OSError):
            return False, 0

        if msg.message == self.WM_HOTKEY and msg.wParam == self.hotkey_id:
            self.callback()
            return True, 0
        return False, 0
