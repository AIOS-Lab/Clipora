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
from PyQt6.QtCore import QSettings  # noqa: E402
from ui.panel import HistoryPanel  # noqa: E402


class FakeClipboardMgr:
    def __init__(self):
        self.callback = None
        self.get_history_calls = []
        self.clear_scope_calls = []
        self.backups = []
        self.history = [
            {
                "id": f"text-{index}",
                "type": "text",
                "content": f"历史 {index}",
                "text_content": f"历史 {index}",
                "timestamp": 1710000000 + index,
                "category_name": "文本",
                "source_kind": "clipboard",
                "is_favorite": False,
                "is_pinned": False,
            }
            for index in range(35)
        ]

    def set_callback(self, callback):
        self.callback = callback

    def get_history(self, **kwargs):
        self.get_history_calls.append(dict(kwargs))
        limit = kwargs.get("limit", len(self.history))
        offset = kwargs.get("offset", 0)
        return self.history[offset : offset + limit]

    def list_categories(self):
        return []

    def copy_item_to_clipboard(self, item):
        return None

    def add_ai_result(self, *args, **kwargs):
        return None

    def request_item_analysis(self, *args, **kwargs):
        return False

    def update_item_category(self, *args, **kwargs):
        return False

    def update_item_note(self, *args, **kwargs):
        return False

    def set_item_favorite(self, *args, **kwargs):
        return False

    def set_item_pinned(self, *args, **kwargs):
        return False

    def delete_item(self, *args, **kwargs):
        return None

    def clear_history(self):
        return None

    def data_summary(self):
        return {
            "total": len(self.history),
            "text": len(self.history),
            "image": 0,
            "favorite": 0,
            "pinned": 0,
            "analyzed": 0,
            "db_size": 1024,
            "assets_size": 2048,
            "thumbs_size": 512,
            "db_path": str(Path(self.callback.__name__ if self.callback else ".").parent / "clipboard.db"),
            "assets_dir": str(Path(".") / "assets"),
            "thumbs_dir": str(Path(".") / "thumbs"),
        }

    def clear_items_by_scope(self, scope, *, older_than_days=30):
        self.clear_scope_calls.append((scope, older_than_days))
        return 3

    def create_data_backup(self, output_path):
        self.backups.append(Path(output_path))
        Path(output_path).write_text("backup", encoding="utf-8")
        return Path(output_path)


class HistoryPanelAutoPopupTests(unittest.TestCase):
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

        settings = QSettings(str(self.settings_file), QSettings.Format.IniFormat)
        settings.setValue("auto_popup_enabled", False)
        settings.sync()
        self.settings = settings

        self.clipboard_mgr = FakeClipboardMgr()
        self.panel = HistoryPanel(self.clipboard_mgr)
        self.panel.set_auto_popup_enabled(False)
        self.addCleanup(self.panel.close)
        self.addCleanup(self.panel.deleteLater)

    def test_assistant_locates_archived_item_and_returns_to_recent(self):
        from unittest.mock import Mock
        item = dict(self.clipboard_mgr.history[0], id='archived-900', text_content='历史命中')
        self.clipboard_mgr.store = Mock()
        self.clipboard_mgr.store.get_item.return_value = item
        self.clipboard_mgr.store.list_items.side_effect = self.clipboard_mgr.get_history
        self.assertTrue(hasattr(self.panel, 'locate_entry'))
        self.panel.locate_entry(item['id'])
        self.assertEqual(self.panel._selected_item()['id'], item['id'])
        self.assertEqual(self.panel.list_widget.count(), 1)
        self.panel.on_history_event('add', self.clipboard_mgr.history[0])
        self.assertEqual(self.panel._selected_item()['id'], item['id'])
        self.panel.history_view_btn.click()
        self.assertEqual(self.panel.list_widget.count(), 30)
        self.clipboard_mgr.store.get_item.return_value = None
        self.panel.locate_entry('deleted')
        self.assertEqual(self.panel.list_widget.count(), 30)

    def test_hidden_panel_defers_history_queries_until_shown(self):
        self.clipboard_mgr.get_history_calls.clear()
        self.panel.on_history_event("update")
        self.panel.on_history_event("delete")

        self.assertEqual(self.clipboard_mgr.get_history_calls, [])
        self.panel.show_panel()
        self.assertEqual(len(self.clipboard_mgr.get_history_calls), 1)

    def test_visible_history_refresh_reuses_unchanged_rows(self):
        self.panel.show_panel()
        row = self.panel.list_widget.item(1)
        self.panel.list_widget.setCurrentItem(row)
        self.clipboard_mgr.history.pop(0)

        self.panel.on_history_event("delete")

        self.assertIs(self.panel.list_widget.item(0), row)
        self.assertIs(self.panel.list_widget.currentItem(), row)

    def test_history_panel_requests_recent_items_with_extra_row_probe(self):
        self.panel.load_history()

        self.assertTrue(self.clipboard_mgr.get_history_calls)
        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["limit"], 31)
        self.assertEqual(self.panel.list_widget.count(), 30)
        self.assertTrue(self.panel.load_more_btn.isEnabled())

    def test_load_more_history_expands_visible_window(self):
        self.panel.load_history()

        self.panel.load_more_history()

        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["limit"], 61)
        self.assertEqual(self.panel.list_widget.count(), 35)
        self.assertFalse(self.panel.load_more_btn.isEnabled())

    def test_recent_capture_status_explains_new_clipboard_item(self):
        self.panel.on_history_event(
            "add",
            {
                "id": "new",
                "type": "text",
                "source_kind": "clipboard",
                "category_name": "配置/账号",
                "timestamp": 1710000040,
            },
        )

        self.assertIn("最近捕获：文本 00:00:40", self.panel.status_label.text())

    def test_data_management_mode_shows_summary(self):
        self.panel.show_data_management()

        self.assertEqual(self.panel.workspace_stack.currentIndex(), 1)
        self.assertIn("总历史：35 条", self.panel.data_summary_label.text())
        self.assertIn("数据库：1.0 KB", self.panel.data_summary_label.text())

    def test_footer_checkbox_syncs_with_setting_and_popup_behavior(self):
        calls = []

        def persist(enabled):
            calls.append(bool(enabled))
            self.settings.setValue("auto_popup_enabled", bool(enabled))
            self.settings.sync()
            self.panel.set_auto_popup_enabled(bool(enabled), announce=True)

        self.panel.auto_popup_changed.connect(persist)

        shown = []
        self.panel.show_panel = lambda: shown.append("shown")

        self.assertEqual(self.panel.auto_popup_check.text(), "复制后弹出：关")
        self.assertFalse(self.panel.auto_popup_check.isChecked())

        self.panel.auto_popup_check.setChecked(True)
        self.assertTrue(self.panel.auto_popup_check.isChecked())
        self.assertEqual(self.panel.auto_popup_check.text(), "复制后弹出：开")
        self.assertTrue(self.settings.value("auto_popup_enabled", False, type=bool))
        self.assertIn("复制后自动弹出：已开启", self.panel.status_label.text())

        self.panel.on_history_event("add", {"source_kind": "clipboard"})
        self.assertEqual(shown, ["shown"])

        self.panel.auto_popup_check.setChecked(False)
        self.assertFalse(self.panel.auto_popup_check.isChecked())
        self.assertEqual(self.panel.auto_popup_check.text(), "复制后弹出：关")
        self.assertFalse(self.settings.value("auto_popup_enabled", True, type=bool))
        self.assertIn("复制后自动弹出：已关闭", self.panel.status_label.text())

        self.panel.on_history_event("add", {"source_kind": "clipboard"})
        self.assertEqual(shown, ["shown"])
        self.assertEqual(calls, [True, False])


if __name__ == "__main__":
    unittest.main()
