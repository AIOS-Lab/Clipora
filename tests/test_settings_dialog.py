import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PyQt6.QtWidgets import QApplication  # noqa: E402

import core.app_settings as app_settings  # noqa: E402
from ui.settings_dialog import LLMSettingsDialog  # noqa: E402


class LLMSettingsDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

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

        self.dialog = LLMSettingsDialog()
        self.addCleanup(self.dialog.close)
        self.addCleanup(self.dialog.deleteLater)

    def test_advanced_settings_are_hidden_by_default_and_expandable(self):
        self.assertTrue(self.dialog.general_advanced_group.isHidden())
        self.assertTrue(self.dialog.memory_advanced_group.isHidden())

        self.dialog.advanced_mode_check.setChecked(True)

        self.assertFalse(self.dialog.general_advanced_group.isHidden())
        self.assertFalse(self.dialog.memory_advanced_group.isHidden())


if __name__ == "__main__":
    unittest.main()
