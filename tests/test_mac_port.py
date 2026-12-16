import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

mac_only = unittest.skipUnless(sys.platform == "darwin", "macOS 专属后端")


class MacHotkeyMappingTests(unittest.TestCase):
    def test_letter_digit_function_key_codes(self):
        from core.mac_hotkey import _vk_to_keycode

        self.assertEqual(_vk_to_keycode(ord("V")), 9)
        self.assertEqual(_vk_to_keycode(ord("0")), 29)
        self.assertEqual(_vk_to_keycode(112), 122)  # F1
        self.assertIsNone(_vk_to_keycode(200))

    @mac_only
    def test_monitor_register_and_unregister(self):
        from core.mac_hotkey import MacHotkeyMonitor, MOD_CONTROL, MOD_SHIFT

        calls = []
        monitor = MacHotkeyMonitor(1, lambda: calls.append("hit"))
        try:
            self.assertTrue(monitor.register_combo(MOD_CONTROL | MOD_SHIFT, ord("V")))
            self.assertTrue(monitor.registered)
        finally:
            monitor.unregister()
        self.assertFalse(monitor.registered)


class PasteBridgeTests(unittest.TestCase):
    def test_permission_check_returns_bool(self):
        from core.paste_bridge import has_accessibility_permission

        self.assertIsInstance(has_accessibility_permission(), bool)

    @mac_only
    def test_post_cmd_v_does_not_raise(self):
        from core.paste_bridge import post_cmd_v

        # 未授权时事件被静默丢弃；这里只验证调用路径不抛异常。
        post_cmd_v()


class DataRootPathTests(unittest.TestCase):
    def test_data_root_uses_platform_folder_not_argv_name(self):
        from core import runtime_paths

        os.environ.pop("WIN_CLIPBOARD_AI_PORTABLE", None)
        root = runtime_paths.get_data_root()
        self.assertEqual(root.name, runtime_paths.APP_FOLDER_NAME)
        self.assertNotIn("main.py", root.parts)
        if sys.platform == "darwin":
            self.assertEqual(root.parent, Path.home() / "Library" / "Application Support")


class MacRecordingTargetsTests(unittest.TestCase):
    @mac_only
    def test_list_windows_returns_triplets(self):
        from recording.targets import list_windows

        windows = list_windows(0)
        for handle, pid, title in windows:
            self.assertIsInstance(handle, int)
            self.assertIsInstance(pid, int)
            self.assertIsInstance(title, str)

    @mac_only
    def test_unknown_window_is_unavailable(self):
        from recording.targets import window_available

        self.assertFalse(window_available(2 ** 30, 2 ** 30))


if __name__ == "__main__":
    unittest.main()
