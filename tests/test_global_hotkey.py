import ctypes
import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.global_hotkey import WindowsHotkeyFilter, _MSG  # noqa: E402


class FakeUser32:
    def __init__(self, register_result=True):
        self.register_result = register_result
        self.register_calls = []
        self.unregister_calls = []

    def RegisterHotKey(self, hwnd, hotkey_id, modifiers, virtual_key):
        self.register_calls.append((hwnd, hotkey_id, modifiers, virtual_key))
        return self.register_result

    def UnregisterHotKey(self, hwnd, hotkey_id):
        self.unregister_calls.append((hwnd, hotkey_id))
        return True


class WindowsHotkeyFilterTests(unittest.TestCase):
    def test_register_uses_ctrl_shift_v(self):
        user32 = FakeUser32()
        hotkey = WindowsHotkeyFilter(7, lambda: None, user32=user32)

        self.assertTrue(hotkey.register())
        self.assertEqual(
            user32.register_calls,
            [(None, 7, hotkey.MOD_CONTROL | hotkey.MOD_SHIFT, hotkey.VK_V)],
        )

        hotkey.unregister()
        self.assertEqual(user32.unregister_calls, [(None, 7)])

    def test_native_event_emits_only_matching_hotkey(self):
        calls = []
        hotkey = WindowsHotkeyFilter(7, lambda: calls.append("hit"))

        msg = _MSG()
        msg.message = hotkey.WM_HOTKEY
        msg.wParam = 7

        handled, result = hotkey.nativeEventFilter("windows_generic_MSG", ctypes.addressof(msg))

        self.assertTrue(handled)
        self.assertEqual(result, 0)
        self.assertEqual(calls, ["hit"])


if __name__ == "__main__":
    unittest.main()
