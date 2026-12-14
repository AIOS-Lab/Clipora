import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PyQt6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PyQt6.QtGui import QFocusEvent, QImage, QKeyEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from core.app_settings import AppSettings  # noqa: E402
from core.clipboard_store import ClipboardStore  # noqa: E402
from ui.quick_paste_popup import QuickPastePopup, _FocusTarget  # noqa: E402


class FakeClipboardMgr:
    def __init__(self):
        self.get_history_calls = []
        self.copied_items = []
        self.favorite_calls = []
        self.pinned_calls = []
        self.history = self._build_history(12)

    def get_history(self, **kwargs):
        self.get_history_calls.append(dict(kwargs))
        limit = kwargs.get("limit", len(self.history))
        offset = kwargs.get("offset", 0)
        category_id = kwargs.get("category_id")
        query = (kwargs.get("query") or "").strip()
        common_only = kwargs.get("common_only", False)
        rows = self.history
        if category_id is not None:
            rows = [item for item in rows if item.get("category_id") == category_id]
        if common_only:
            rows = [item for item in rows if item.get("is_favorite") or item.get("is_pinned")]
        if query:
            rows = [
                item
                for item in rows
                if query in item.get("text_content", "")
                or query in item.get("content", "")
                or query in item.get("category_name", "")
            ]
        return rows[offset : offset + limit]

    def list_categories(self):
        return [
            {"id": 1, "name": "文本"},
            {"id": 2, "name": "图片"},
            {"id": 3, "name": "链接"},
            {"id": 4, "name": "配置/账号"},
        ]

    def _build_history(self, count):
        image = QImage(20, 12, QImage.Format.Format_RGB32)
        image.fill(0x224466)
        items = [
            {
                "id": "text-1",
                "type": "text",
                "text_content": "第一条文本，用于快速粘贴。",
                "timestamp": 1710000000,
                "signature": "text",
                "category_id": 1,
                "category_name": "文本",
                "is_favorite": True,
            },
            {
                "id": "image-1",
                "type": "image",
                "image": image,
                "thumb_image": image,
                "timestamp": 1710000001,
                "width": 20,
                "height": 12,
                "signature": "image",
                "category_id": 2,
                "category_name": "图片",
                "is_pinned": True,
            },
        ]
        for index in range(2, count):
            category_id = 3 if index == 2 else 4 if index == 3 else 1
            category_name = {1: "文本", 3: "链接", 4: "配置/账号"}[category_id]
            items.append(
                {
                    "id": f"text-{index + 1}",
                    "type": "text",
                    "text_content": f"第 {index + 1} 条文本",
                    "timestamp": 1710000000 + index,
                    "signature": f"text-{index + 1}",
                    "category_id": category_id,
                    "category_name": category_name,
                    "is_favorite": False,
                    "is_pinned": False,
                }
            )
        return items

    def copy_item_to_clipboard(self, item):
        self.copied_items.append(item)

    def set_item_favorite(self, item_id, enabled):
        self.favorite_calls.append((item_id, enabled))
        for item in self.history:
            if item["id"] == item_id:
                item["is_favorite"] = enabled
                return dict(item)
        return {}

    def set_item_pinned(self, item_id, enabled):
        self.pinned_calls.append((item_id, enabled))
        for item in self.history:
            if item["id"] == item_id:
                item["is_pinned"] = enabled
                return dict(item)
        return {}


class FakeMousePressEvent:
    def __init__(self, global_pos: QPoint):
        self._global_pos = QPointF(global_pos)

    def globalPosition(self):
        return self._global_pos


class QuickPastePopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for name in ("_send_ctrl_v", "_restore_focus_target", "_get_foreground_window",
                     "_get_focus_target", "_caret_screen_pos"):
            guard = patch(f"ui.quick_paste_popup.{name}", return_value=None)
            guard.start()
            cls.addClassCleanup(guard.stop)

    def setUp(self):
        self.clipboard_mgr = FakeClipboardMgr()
        self.popup = QuickPastePopup(self.clipboard_mgr)
        self.addCleanup(self.popup.close)
        self.addCleanup(self.popup.deleteLater)

    def test_second_hotkey_hides_even_when_continuous_paste_is_enabled(self):
        from core.global_hotkey import HotkeyBridge

        bridge = HotkeyBridge()
        bridge.quick_paste_signal.connect(self.popup.show_near_caret)
        bridge.quick_paste_signal.emit()
        self.assertTrue(self.popup.isVisible())
        self.popup.keep_open_button.setChecked(True)
        with patch("ui.quick_paste_popup._get_focus_target") as capture_target:
            bridge.quick_paste_signal.emit()
            capture_target.assert_not_called()
        self.assertFalse(self.popup.isVisible())
        self.assertTrue(self.popup.keep_open_button.isChecked())

    def test_navigation_buttons_hide_before_emitting(self):
        observed = []
        self.popup.open_main_requested.connect(lambda: observed.append(("main", self.popup.isVisible())))
        self.popup.open_settings_requested.connect(lambda: observed.append(("settings", self.popup.isVisible())))
        for button in (self.popup.open_main_button, self.popup.open_settings_button):
            self.popup.show_near_caret()
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(observed, [("main", False), ("settings", False)])

    def test_theme_updates_in_place_without_rebuilding_rows(self):
        self.popup.show_near_caret()
        row = self.popup._row_checkboxes[0]
        self.popup._toggle_checked(0)
        for dark, background in ((False, "#f4f5f6"), (True, "#191c20")):
            self.popup.apply_theme(dark)
            self.assertIn(background, self.popup.container.styleSheet())
            self.assertIn("#087c60", self.popup.container.styleSheet())
            self.assertIs(self.popup._row_checkboxes[0], row)
            self.assertTrue(row.isChecked())
        self.assertTrue(self.popup._image_preview_label.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))

    def test_continuous_paste_keeps_popup_and_target_for_next_click(self):
        target = _FocusTarget(101, 102, 103)
        with patch("ui.quick_paste_popup._get_focus_target", return_value=target):
            self.popup.show_near_caret()
        QTest.mouseClick(self.popup.keep_open_button, Qt.MouseButton.LeftButton)
        outside = self.popup.frameGeometry().topLeft() - QPoint(5, 5)
        self.popup._handle_global_mouse_press(FakeMousePressEvent(outside))
        self.assertTrue(self.popup.isVisible())
        with (patch.object(self.popup, "activateWindow", wraps=self.popup.activateWindow) as activate,
              patch("ui.quick_paste_popup._get_foreground_window", return_value=101),
              patch("ui.quick_paste_popup._send_ctrl_v") as send):
            for index, expected in enumerate(("text-1", "image-1")):
                item = self.popup.list_widget.item(index)
                point = self.popup.list_widget.visualItemRect(item).center()
                QTest.mouseClick(self.popup.list_widget.viewport(), Qt.MouseButton.LeftButton, pos=point)
                self.assertEqual(self.clipboard_mgr.copied_items[-1]["id"], expected)
                self.assertTrue(self.popup.isVisible())
                QTest.qWait(300)
            self.assertEqual(send.call_count, 2)
            self.assertIs(self.popup._focus_target, target)
            activate.assert_not_called()

    def test_mixed_batch_does_not_copy_next_item_after_foreground_changes(self):
        self.popup.show_near_caret()
        self.popup._focus_target = _FocusTarget(101, 102, 103)
        self.popup._toggle_checked(0)
        self.popup._toggle_checked(1)
        with (patch("ui.quick_paste_popup._get_foreground_window", return_value=101) as foreground,
              patch("ui.quick_paste_popup._send_ctrl_v") as send):
            self.popup._paste_checked_items()
            QTest.qWait(300)
            send.assert_called_once()
            foreground.return_value = 201
            QTest.qWait(400)
        self.assertEqual([item["id"] for item in self.clipboard_mgr.copied_items], ["text-1"])

    def test_ctrl_digits_toggle_multiple_rows_for_batch_paste(self):
        self.popup.show_near_caret()
        QTest.keyClick(self.popup.list_widget, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(self.popup.list_widget, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual([item["id"] for item in self.popup._checked_items()], ["text-1", "text-3"])
        self.assertEqual(self.clipboard_mgr.copied_items, [])
        QTest.keyClick(self.popup.list_widget, Qt.Key.Key_Return)
        self.assertEqual(self.clipboard_mgr.copied_items[-1]["text_content"],
                         "第一条文本，用于快速粘贴。\n第 3 条文本")

    def test_reopen_reuses_rows_without_stale_checks(self):
        self.popup.show_near_caret()
        first = self.popup._row_checkboxes[0]
        self.popup._toggle_checked(0)
        self.assertTrue(first.isChecked())
        self.popup.hide()
        self.popup.show_near_caret()
        self.assertIs(self.popup._row_checkboxes[0], first)
        self.assertFalse(first.isChecked())
        self.assertEqual(self.popup.list_widget.currentRow(), 0)

    def _use_sqlite_history(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        settings = QSettings(str(root / "settings.ini"), QSettings.Format.IniFormat)
        settings_patch = patch.object(AppSettings, "settings", return_value=settings)
        settings_patch.start()
        self.addCleanup(settings_patch.stop)
        store = ClipboardStore(root / "clipboard.db")
        self.addCleanup(store.close)
        self.clipboard_mgr.store = store
        self.clipboard_mgr.get_history = store.list_items
        return store, settings

    def test_recent_cap_excludes_old_pins_but_search_and_common_find_them(self):
        store, settings = self._use_sqlite_history()
        with patch("core.clipboard_store._now_ts", return_value=100):
            old = store.save_text_item("archive-only needle")
            store.set_item_pinned(old["id"], True)
        with patch("core.clipboard_store._now_ts", return_value=101):
            for index in range(100):
                store.save_text_item(f"recent entry {index}")

        self.popup._load_items()
        self.assertNotIn(old["id"], [item["id"] for item in self.popup._items])
        self.popup._page_offset = 90
        self.popup._load_items()
        self.assertFalse(self.popup._has_next_page)

        settings.setValue("quick_paste/recent_limit", 50)
        self.popup._page_offset = 40
        self.popup._load_items()
        self.assertFalse(self.popup._has_next_page)

        self.popup._load_categories()
        self.popup._category_tab_buttons["common"].click()
        self.assertEqual([item["id"] for item in self.popup._items], [old["id"]])
        self.popup._category_tab_buttons[None].click()
        self.popup.search_edit.setText("archive-only")
        self.assertNotEqual(self.popup._items[0]["id"], old["id"])
        QTest.qWait(240)
        self.assertEqual([item["id"] for item in self.popup._items], [old["id"]])
        self.popup.search_edit.clear()
        self.assertNotIn(old["id"], [item["id"] for item in self.popup._items])

    def test_recent_image_loads_original_only_when_requested(self):
        store, _ = self._use_sqlite_history()
        image = QImage(480, 240, QImage.Format.Format_RGB32)
        image.fill(0x224466)
        saved = store.save_image_item(image)

        with patch.object(store, "_load_qimage", wraps=store._load_qimage) as load_image:
            self.popup._load_items()
            self.assertNotIn(saved["asset_path"], [call.args[0] for call in load_image.call_args_list])
            row = self.popup.list_widget.itemWidget(self.popup.list_widget.item(0))
            thumb = row.findChild(QLabel, "quickPasteImageThumb")
            self.popup.eventFilter(thumb, QEvent(QEvent.Type.Enter))
            self.assertGreater(self.popup._image_preview_label.pixmap().width(), 44)
            self.popup._paste_by_index(0)

        self.assertEqual(self.clipboard_mgr.copied_items[-1]["image"].width(), 480)

    def test_loads_recent_items_with_limit_and_image_thumbnail(self):
        self.popup._load_items()

        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["limit"], 11)
        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["offset"], 0)
        self.assertEqual(self.popup.list_widget.count(), 10)
        self.assertEqual(self.popup._items[0]["id"], "text-1")
        self.assertEqual(self.popup._items[1]["id"], "image-1")

    def test_loads_categories_and_filters_history(self):
        self.popup._load_categories()

        self.popup._category_tab_buttons[3].click()

        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["category_id"], 3)
        self.assertFalse(self.clipboard_mgr.get_history_calls[-1]["common_only"])
        self.assertEqual([item["id"] for item in self.popup._items], ["text-3"])
        self.assertIn("链接", self.popup.title_label.text())
        self.assertTrue(self.popup._category_tab_buttons[3].isChecked())

    def test_search_filters_current_category_history(self):
        self.popup._load_categories()
        self.popup._category_tab_buttons[1].click()

        self.popup.search_edit.setText("第 5")
        QTest.qWait(240)

        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["query"], "第 5")
        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["category_id"], 1)
        self.assertEqual([item["id"] for item in self.popup._items], ["text-5"])

    def test_global_search_ignores_current_category_filter(self):
        self.popup._load_categories()
        self.popup._category_tab_buttons[1].click()

        self.popup.search_edit.setText("链接")
        self.popup.global_search_check.setChecked(True)

        self.assertIsNone(self.clipboard_mgr.get_history_calls[-1]["category_id"])
        self.assertFalse(self.clipboard_mgr.get_history_calls[-1]["common_only"])

    def test_common_tab_filters_favorite_or_pinned_items(self):
        self.popup._load_categories()

        self.popup._category_tab_buttons["common"].click()

        self.assertTrue(self.clipboard_mgr.get_history_calls[-1]["common_only"])
        self.assertEqual([item["id"] for item in self.popup._items], ["text-1", "image-1"])
        self.assertIn("常用", self.popup.title_label.text())
        self.assertFalse(self.popup.back_to_all_button.isHidden())

    def test_quick_action_marks_item_as_favorite_for_common_tab(self):
        self.popup._load_categories()
        self.popup._category_tab_buttons[3].click()

        self.popup._toggle_item_favorite(0)

        self.assertEqual(self.clipboard_mgr.favorite_calls[-1], ("text-3", True))
        self.assertTrue(self.popup._items[0]["is_favorite"])

    def test_common_empty_state_guides_user_to_star_or_pin(self):
        for item in self.clipboard_mgr.history:
            item["is_favorite"] = False
            item["is_pinned"] = False
        self.popup._load_categories()

        self.popup._category_tab_buttons["common"].click()

        self.assertIn("暂无常用内容", self.popup.list_widget.item(0).text())

    def test_empty_category_layout_keeps_search_tabs_and_list_stacked_at_top(self):
        for item in self.clipboard_mgr.history:
            item["is_favorite"] = False
            item["is_pinned"] = False
        self.popup._load_categories()
        self.popup._category_tab_buttons["common"].click()
        self.popup.resize(680, 900)
        self.popup._position_near_caret()
        self.popup.show()
        self.app.processEvents()

        sections = (self.popup.search_box, self.popup.category_tabs_area,
                    self.popup.status_widget, self.popup.list_widget)
        for upper, lower in zip(sections, sections[1:]):
            gap = lower.geometry().top() - upper.geometry().bottom()
            self.assertGreater(gap, 0)
            self.assertLess(gap, 16)
        self.assertLess(self.popup.search_box.height(), 56)
        self.assertEqual(self.popup.list_widget.height(), self.popup._stable_list_height())
        self.assertGreater(self.popup.height(), 700)

    def test_switching_from_full_history_to_empty_common_tab_keeps_outer_window_height(self):
        for item in self.clipboard_mgr.history:
            item["is_favorite"] = False
            item["is_pinned"] = False
        self.popup._load_categories()
        self.popup._load_items()
        self.popup._position_near_caret()
        full_height = self.popup.height()
        self.assertGreater(full_height, 700)

        self.popup._category_tab_buttons["common"].click()
        self.app.processEvents()

        self.assertEqual(self.popup.height(), full_height)
        self.assertEqual(self.popup.list_widget.height(), self.popup._stable_list_height())

    def test_switching_from_full_history_to_empty_prompt_tab_keeps_outer_window_height(self):
        self.clipboard_mgr.history = [
            item for item in self.clipboard_mgr.history if item.get("category_name") != "Prompt"
        ]
        self.clipboard_mgr.list_categories = lambda: [
            {"id": 1, "name": "文本"},
            {"id": 5, "name": "Prompt"},
        ]
        self.popup._load_categories()
        self.popup._load_items()
        self.popup._position_near_caret()
        full_height = self.popup.height()
        self.assertGreater(full_height, 700)

        self.popup._category_tab_buttons[5].click()
        self.app.processEvents()

        self.assertIn("Prompt", self.popup.title_label.text())
        self.assertEqual(self.popup.height(), full_height)
        self.assertEqual(self.popup.list_widget.height(), self.popup._stable_list_height())

    def test_back_to_all_button_returns_from_common_tab(self):
        self.popup._load_categories()
        self.popup._category_tab_buttons["common"].click()

        self.popup.back_to_all_button.click()

        self.assertIsNone(self.popup._selected_category)
        self.assertTrue(self.popup._category_tab_buttons[None].isChecked())
        self.assertFalse(self.clipboard_mgr.get_history_calls[-1]["common_only"])

    def test_tab_key_switches_between_quick_keys_and_search(self):
        self.popup._load_categories()
        self.popup._load_items()
        self.popup._focus_quick_keys()

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_Tab), Qt.KeyboardModifier.NoModifier)
        )
        self.assertIs(self.popup.focusWidget(), self.popup.search_edit)

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_Tab), Qt.KeyboardModifier.NoModifier)
        )
        self.assertIs(self.popup.focusWidget(), self.popup.list_widget)

    def test_show_near_caret_defaults_to_digit_paste_mode(self):
        self.popup.show_near_caret()
        self.app.processEvents()

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_2), Qt.KeyboardModifier.NoModifier)
        )

        self.assertEqual(len(self.clipboard_mgr.copied_items), 1)
        self.assertEqual(self.clipboard_mgr.copied_items[0]["id"], "image-1")
        self.assertIsNot(self.popup.focusWidget(), self.popup.search_edit)

    def test_search_box_digits_do_not_trigger_direct_paste(self):
        self.popup._load_categories()
        self.popup._load_items()
        self.popup.search_edit.setFocus()

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_2), Qt.KeyboardModifier.NoModifier)
        )

        self.assertEqual(self.clipboard_mgr.copied_items, [])

    def test_image_thumb_hover_shows_large_preview(self):
        self.popup._load_items()
        row = self.popup.list_widget.itemWidget(self.popup.list_widget.item(1))
        thumb = row.findChild(QLabel, "quickPasteImageThumb")

        self.assertIsNotNone(thumb)
        self.popup.eventFilter(thumb, QEvent(QEvent.Type.Enter))

        self.assertIsNotNone(self.popup._image_preview_label.pixmap())
        self.assertFalse(self.popup._image_preview_label.pixmap().isNull())
        self.assertGreater(self.popup._image_preview_label.pixmap().width(), 44)

        self.popup.eventFilter(thumb, QEvent(QEvent.Type.Leave))
        self.assertFalse(self.popup._image_preview_label.isVisible())

    def test_focus_out_does_not_hide_popup(self):
        self.popup.show()
        self.app.processEvents()

        self.popup.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))

        self.assertTrue(self.popup.isVisible())

    def test_outside_click_hides_popup_but_inside_click_keeps_it_open(self):
        self.popup.resize(420, 300)
        self.popup.move(100, 100)
        self.popup.show()
        self.app.processEvents()

        inside_point = self.popup.frameGeometry().center()
        self.popup._handle_global_mouse_press(FakeMousePressEvent(inside_point))
        self.assertTrue(self.popup.isVisible())

        outside_point = self.popup.frameGeometry().topLeft() - QPoint(20, 20)
        self.popup._handle_global_mouse_press(FakeMousePressEvent(outside_point))
        self.assertFalse(self.popup.isVisible())

    def test_escape_key_still_hides_popup(self):
        self.popup.show()
        self.app.processEvents()

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_Escape), Qt.KeyboardModifier.NoModifier)
        )

        self.assertFalse(self.popup.isVisible())

    def test_category_switch_resets_page_and_checked_items(self):
        self.popup._load_items()
        self.popup._toggle_checked(0)
        self.popup._page_offset = 10
        self.popup._load_categories()

        self.popup._category_tab_buttons[2].click()

        self.assertEqual(self.popup._page_offset, 0)
        self.assertEqual(self.popup._checked_items(), [])
        self.assertEqual(self.clipboard_mgr.get_history_calls[-1]["category_id"], 2)

    def test_paste_by_index_copies_selected_item(self):
        self.popup._load_items()
        self.popup._paste_by_index(1)

        self.assertEqual(len(self.clipboard_mgr.copied_items), 1)
        self.assertEqual(self.clipboard_mgr.copied_items[0]["id"], "image-1")

    def test_digit_key_pastes_visible_item_without_checking(self):
        self.popup._load_items()

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_2), Qt.KeyboardModifier.NoModifier)
        )

        self.assertEqual(len(self.clipboard_mgr.copied_items), 1)
        self.assertEqual(self.clipboard_mgr.copied_items[0]["id"], "image-1")
        self.assertEqual(self.popup._checked_items(), [])

    def test_space_toggles_current_item_for_batch_paste(self):
        self.popup._load_items()
        self.popup.list_widget.setCurrentRow(1)

        self.popup.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_Space), Qt.KeyboardModifier.NoModifier)
        )

        self.assertEqual([item["id"] for item in self.popup._checked_items()], ["image-1"])
        self.assertTrue(self.popup.paste_checked_button.isEnabled())

    def test_paste_checked_single_item_uses_existing_direct_paste_path(self):
        self.popup._load_items()
        self.popup._toggle_checked(0)

        self.popup._paste_checked_items()

        self.assertEqual(len(self.clipboard_mgr.copied_items), 1)
        self.assertEqual(self.clipboard_mgr.copied_items[0]["id"], "text-1")

    def test_down_at_bottom_loads_more_history_with_same_visible_number_slots(self):
        self.popup._load_items()
        self.popup.list_widget.setCurrentRow(self.popup.list_widget.count() - 1)

        self.popup._move_selection(1)

        self.assertEqual(self.popup._page_offset, 1)
        self.assertEqual(self.popup.list_widget.currentRow(), self.popup.list_widget.count() - 1)
        self.assertEqual(self.popup._items[-1]["id"], "text-11")
        self.assertEqual(self.popup.list_widget.count(), 10)

    def test_page_down_loads_next_window_and_keeps_number_mapping_local(self):
        self.popup._load_items()

        self.popup._shift_page(self.popup._visible_capacity)
        self.popup._paste_by_index(0)

        self.assertEqual(self.popup._page_offset, 10)
        self.assertEqual(self.popup._items[0]["id"], "text-11")
        self.assertEqual(self.clipboard_mgr.copied_items[0]["id"], "text-11")


if __name__ == "__main__":
    unittest.main()


def test_adaptive_list_reflows_and_keeps_actions_accessible(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'popup.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    settings.setValue('quick_paste/adaptive', True)
    manager = FakeClipboardMgr()
    popup = QuickPastePopup(manager)
    try:
        popup._load_categories()
        popup._category_tab_buttons[3].click()
        popup.show()
        app.processEvents()
        assert popup.list_widget.height() == 2 * popup.ROW_HEIGHT + 8
        assert popup._row_checkboxes[0].geometry().right() < popup.list_widget.viewport().width()
        assert any(label.text() == '链' for label in popup.list_widget.findChildren(QLabel))
        screen = app.primaryScreen().availableGeometry()
        popup.move(10, screen.bottom() - popup.height())
        popup._category_tab_buttons[None].click()
        app.processEvents()
        assert popup.geometry().bottom() <= screen.bottom()
        assert popup.list_widget.height() == popup._visible_capacity * popup.ROW_HEIGHT + 8
        assert not popup._row_pin_buttons[0].isHidden()
        assert popup._row_pin_buttons[3].isHidden()
        popup.list_widget.setCurrentRow(3)
        assert not popup._row_pin_buttons[3].isHidden()
        settings.setValue('quick_paste/adaptive', False)
        popup._category_tab_buttons[3].click()
        assert popup.list_widget.height() == popup._visible_capacity * popup.ROW_HEIGHT + 8
    finally:
        popup.close()
        popup.deleteLater()
