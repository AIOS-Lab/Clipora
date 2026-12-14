import hashlib
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.clipboard_mgr import ClipboardManager  # noqa: E402


class FakeSignal:
    def __init__(self):
        self._callbacks = []

    def connect(self, callback):
        self._callbacks.append(callback)

    def emit(self):
        for callback in list(self._callbacks):
            callback()


class FakeMimeData:
    def __init__(self, text="", html="", image: QImage | None = None):
        self._text = text
        self._html = html
        self._image = image

    def hasImage(self):
        return self._image is not None and not self._image.isNull()

    def hasText(self):
        return bool(self._text)

    def hasHtml(self):
        return bool(self._html)

    def text(self):
        return self._text

    def html(self):
        return self._html

    def formats(self):
        return getattr(self, "native_formats", {})

    def data(self, name):
        return self.native_formats[name]


class FakeClipboard:
    def __init__(self):
        self.dataChanged = FakeSignal()
        self.mime = FakeMimeData()

    def mimeData(self):
        return self.mime

    def image(self):
        return self.mime._image or QImage()

    def set_text(self, text, html=""):
        self.mime = FakeMimeData(text=text, html=html)

    def set_image(self, image):
        self.mime = FakeMimeData(image=image)

    def set_empty(self):
        self.mime = FakeMimeData()


class FakeStore:
    def __init__(self):
        self.text_items = []
        self.image_items = []
        self.closed = False

    def save_text_item(self, text, *, html_content="", source_kind="clipboard", **_kwargs):
        signature = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
        item = {
            "id": f"text-{len(self.text_items) + 1}",
            "type": "text",
            "signature": signature,
            "text_content": text,
            "html_content": html_content,
            "source_kind": source_kind,
            "analysis_status": "",
        }
        self.text_items.append(item)
        return item

    def save_image_item(self, image, *, source_kind="clipboard"):
        item = {
            "id": f"image-{len(self.image_items) + 1}",
            "type": "image",
            "signature": f"image-{len(self.image_items) + 1}",
            "source_kind": source_kind,
            "image": image,
        }
        self.image_items.append(item)
        return item

    def close(self):
        self.closed = True


class SequenceProvider:
    def __init__(self, value=1):
        self.value = value

    def __call__(self):
        return self.value


class ClipboardManagerCaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.clipboard = FakeClipboard()
        self.store = FakeStore()
        self.sequence = SequenceProvider(1)
        self.settings_patch = patch(
            "core.clipboard_mgr.AppSettings.load_memory_analysis_settings",
            return_value={
                "enabled": True,
                "auto_analyze_text": False,
                "resolved_api_key": "",
            },
        )
        self.settings_patch.start()
        self.owner = None
        owner_patch = patch.object(
            ClipboardManager, "_default_clipboard_owner_provider", lambda _: self.owner, create=True
        )
        self.addCleanup(owner_patch.stop)
        owner_patch.start()
        self.manager = ClipboardManager(
            self.clipboard,
            self.store,
            clipboard_sequence_provider=self.sequence,
            enable_native_polling=False,
        )

    def tearDown(self):
        self.manager.close()
        self.settings_patch.stop()

    def test_startup_capture_records_existing_text_without_change_signal(self):
        self.clipboard.set_text("启动前已经复制的文本", html="<p>启动前已经复制的文本</p>")

        item = self.manager.capture_current_clipboard()
        self.manager.capture_current_clipboard()

        self.assertIsNotNone(item)
        self.assertEqual(len(self.store.text_items), 1)
        self.assertEqual(self.store.text_items[0]["text_content"], "启动前已经复制的文本")
        self.assertEqual(self.store.text_items[0]["html_content"], "<p>启动前已经复制的文本</p>")
        self.assertEqual(self.manager._last_clipboard_sequence, 1)

    def test_startup_capture_records_existing_image_without_change_signal(self):
        image = QImage(10, 6, QImage.Format.Format_RGB32)
        image.fill(QColor("#884422"))
        self.clipboard.set_image(image)

        item = self.manager.capture_current_clipboard()

        self.assertIsNotNone(item)
        self.assertEqual(len(self.store.image_items), 1)
        self.assertFalse(self.store.image_items[0]["image"].isNull())

    def test_qt_data_changed_records_text(self):
        self.clipboard.set_text("通过快捷键复制的文本", html="<p>通过快捷键复制的文本</p>")

        self.clipboard.dataChanged.emit()

        self.assertEqual(len(self.store.text_items), 1)
        self.assertEqual(self.store.text_items[0]["text_content"], "通过快捷键复制的文本")
        self.assertEqual(self.store.text_items[0]["html_content"], "<p>通过快捷键复制的文本</p>")

    def test_polling_sequence_change_records_text_when_qt_signal_is_missing(self):
        self.clipboard.set_text("通过右键菜单复制的文本")
        self.sequence.value = 2

        self.manager._poll_clipboard_sequence()

        self.assertEqual(len(self.store.text_items), 1)
        self.assertEqual(self.store.text_items[0]["text_content"], "通过右键菜单复制的文本")

    def test_polling_sequence_change_records_image_when_qt_signal_is_missing(self):
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(QColor("#336699"))
        self.clipboard.set_image(image)
        self.sequence.value = 2

        self.manager._poll_clipboard_sequence()

        self.assertEqual(len(self.store.image_items), 1)
        self.assertFalse(self.store.image_items[0]["image"].isNull())

    def test_polling_ignores_unchanged_sequence(self):
        self.clipboard.set_text("序列号没有变化时不应重复读取")

        self.manager._poll_clipboard_sequence()

        self.assertEqual(self.store.text_items, [])

    def test_polling_does_not_capture_while_suspended(self):
        self.clipboard.set_text("程序自己写回剪贴板的内容")
        self.sequence.value = 2

        with self.manager.suspend_capture():
            self.manager._poll_clipboard_sequence()

        self.assertEqual(self.store.text_items, [])
        self.assertEqual(self.manager._last_clipboard_sequence, 2)

    def test_qt_and_polling_paths_share_dedup_guard(self):
        self.clipboard.set_text("同一次复制可能触发 Qt 与轮询两条路径")
        self.clipboard.dataChanged.emit()
        self.sequence.value = 2

        self.manager._poll_clipboard_sequence()

        self.assertEqual(len(self.store.text_items), 1)

    def test_deferred_capture_records_late_rendered_text(self):
        self.clipboard.set_empty()
        self.clipboard.dataChanged.emit()
        self.assertEqual(self.store.text_items, [])

        self.clipboard.set_text("延迟渲染后才可读取的文本")
        self.manager._capture_deferred_clipboard_snapshot()

        self.assertEqual(len(self.store.text_items), 1)
        self.assertEqual(self.store.text_items[0]["text_content"], "延迟渲染后才可读取的文本")

    def test_history_exclusion_prevents_even_reading_the_payload(self):
        self.clipboard.set_text("排除内容")
        self.clipboard.mime.native_formats = {
            'application/x-qt-windows-mime;value="CanIncludeInClipboardHistory"': bytes(4),
        }
        with patch.object(self.clipboard.mime, "text", side_effect=AssertionError("读取了正文")):
            self.clipboard.dataChanged.emit()
        self.assertEqual(self.store.text_items, [])

    def test_cloud_exclusion_keeps_local_history_without_auto_analysis(self):
        self.clipboard.set_text("仅限本地")
        self.clipboard.mime.native_formats = {"CanUploadToCloudClipboard": bytes(4)}
        with patch.object(self.manager, "_maybe_schedule_analysis") as schedule:
            item = self.manager.capture_current_clipboard()
        self.assertEqual(item["text_content"], "仅限本地")
        schedule.assert_not_called()

    def test_cloud_exclusion_survives_delayed_payload_without_visible_flag(self):
        self.clipboard.mime.native_formats = {"CanUploadToCloudClipboard": bytes(4)}
        with patch("core.clipboard_mgr.QTimer.singleShot") as deferred:
            self.clipboard.dataChanged.emit()
        self.clipboard.set_text("晚到的本地内容")
        with patch.object(self.manager, "_maybe_schedule_analysis") as schedule:
            for call in deferred.call_args_list:
                call.args[1]()
        self.assertEqual(len(self.store.text_items), 1)
        schedule.assert_not_called()

    def test_sequence_change_during_payload_read_discards_mismatched_snapshot(self):
        def change_clipboard():
            self.sequence.value += 1
            self.owner = "voiceinput.exe"
            return "读取期间切换为中转文本"

        self.clipboard.set_text("普通复制")
        with patch.object(self.clipboard.mime, "text", side_effect=change_clipboard):
            self.clipboard.dataChanged.emit()
        self.assertEqual(self.store.text_items, [])

    def test_same_sequence_stays_excluded_when_delayed_owner_lookup_fails(self):
        self.owner = "ImeService.exe"
        with patch("core.clipboard_mgr.QTimer.singleShot") as schedule:
            self.clipboard.dataChanged.emit()
        self.owner = None
        self.clipboard.set_text("中转内容延迟出现")
        for call in schedule.call_args_list:
            call.args[1]()
        self.clipboard.dataChanged.emit()
        self.assertEqual(self.store.text_items, [])

    def test_voice_restore_does_not_touch_history_and_active_copy_accepts_same_phrase(self):
        self.clipboard.set_text("旧剪贴板")
        self.manager.capture_current_clipboard()
        self.owner = r"C:\Input\VOICEINPUT.EXE"
        self.clipboard.set_text("语音内容")
        self.sequence.value += 1
        self.clipboard.dataChanged.emit()
        self.owner = None
        self.clipboard.set_text("旧剪贴板")
        self.sequence.value += 1
        self.manager._poll_clipboard_sequence()
        self.owner = "notepad.exe"
        self.clipboard.set_text("语音内容")
        self.sequence.value += 1
        self.clipboard.dataChanged.emit()
        self.assertEqual([item["text_content"] for item in self.store.text_items], ["旧剪贴板", "语音内容"])

    def test_configured_exclusions_replace_defaults_and_match_basename(self):
        self.manager.set_excluded_processes([r"C:\Tools\CUSTOM.exe"])
        self.owner = "custom.EXE"
        self.clipboard.set_text("用户排除应用")
        self.sequence.value += 1
        self.manager._poll_clipboard_sequence()
        self.owner = "voiceinput.exe"
        self.clipboard.set_text("用户已取消默认排除")
        self.sequence.value += 1
        self.manager._poll_clipboard_sequence()
        self.assertEqual([item["text_content"] for item in self.store.text_items], ["用户已取消默认排除"])

    def test_pause_discards_pending_callbacks_and_late_notification_for_paused_value(self):
        with patch("core.clipboard_mgr.QTimer.singleShot") as schedule:
            self.clipboard.dataChanged.emit()
        self.manager.set_capture_paused(True)
        self.clipboard.set_text("暂停期间的内容")
        self.sequence.value += 1
        self.assertIsNone(self.manager.capture_current_clipboard())
        self.manager.set_capture_paused(False)
        self.clipboard.dataChanged.emit()
        self.assertEqual(self.store.text_items, [])
        self.clipboard.set_text("恢复后的新复制")
        self.sequence.value += 1
        for call in schedule.call_args_list:
            call.args[1]()
        self.assertEqual(self.store.text_items, [])
        self.manager._poll_clipboard_sequence()
        self.assertEqual([item["text_content"] for item in self.store.text_items], ["恢复后的新复制"])

    def test_late_qt_notification_does_not_record_a_tool_write(self):
        with self.manager.suspend_capture():
            self.clipboard.set_text("工具写入")
            self.sequence.value += 1
        self.clipboard.dataChanged.emit()
        self.assertEqual(self.store.text_items, [])


if __name__ == "__main__":
    unittest.main()
