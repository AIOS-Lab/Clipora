import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QSettings


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import core.app_settings as app_settings  # noqa: E402
from core.app_settings import AppSettings  # noqa: E402


class AppSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings_file = Path(self.temp_dir.name) / "settings.ini"
        self.patch_portable_mode = patch.object(app_settings, "is_portable_mode", return_value=True)
        self.patch_settings_path = patch.object(app_settings, "get_settings_path", return_value=self.settings_file)
        self.patch_portable_mode.start()
        self.patch_settings_path.start()
        self.addCleanup(self.patch_portable_mode.stop)
        self.addCleanup(self.patch_settings_path.stop)
        self.addCleanup(self.temp_dir.cleanup)

    def test_memory_analysis_defaults_to_manual_mode(self):
        AppSettings.ensure_defaults()
        loaded = AppSettings.load_memory_analysis_settings()

        self.assertTrue(loaded["enabled"])
        self.assertFalse(loaded["auto_analyze_text"])

    def test_legacy_auto_analyze_setting_migrates_to_manual_once(self):
        settings = QSettings(str(self.settings_file), QSettings.Format.IniFormat)
        settings.setValue("memory_analysis/auto_analyze_text", True)
        settings.sync()

        AppSettings.ensure_defaults()
        self.assertFalse(AppSettings.load_memory_analysis_settings()["auto_analyze_text"])

        AppSettings.save_memory_analysis_settings({"auto_analyze_text": True})
        AppSettings.ensure_defaults()
        self.assertTrue(AppSettings.load_memory_analysis_settings()["auto_analyze_text"])


if __name__ == "__main__":
    unittest.main()
