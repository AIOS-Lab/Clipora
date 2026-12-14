import os
import sys
import time
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
from core.clipboard_store import ClipboardStore
from core.local_ocr import Recognition, TextLine
from ui.tray import TrayController


def test_capture_flow(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    tray = TrayController(app)
    assert hasattr(tray, 'bind_screenshot')
    from ui import screenshot_results
    store = ClipboardStore(tmp_path / 'history.db')
    manager = Mock(store=store)
    image = QImage(240, 100, QImage.Format.Format_RGB32)
    image.fill(0xffcccccc)
    monkeypatch.setattr(screenshot_results, 'recognize', lambda img: Recognition((TextLine('Example', 4, 6, 200, 42),)))
    monkeypatch.setattr(screenshot_results, 'translate', lambda text: '例子')
    try:
        tray.bind_screenshot(manager)
        tray.screenshot.image_ready.emit(image)
        manager.copy_item_to_clipboard.assert_called_once()
        tray.screenshot.recognize_requested.emit(image, True)
        deadline = time.monotonic() + 3
        while not store.list_items(query='例子') and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert len(store.list_items()) == 1
        assert store.list_items(query='例子')[0]['id'] == store.list_items(query='Example')[0]['id']
        dialog = next(iter(tray.result_windows))
        assert dialog.original.toPlainText() == 'Example'
        assert dialog.translated.toPlainText() == '例子'
        dialog.close()
        image.fill(0xffdddddd)
        monkeypatch.setattr(screenshot_results, 'recognize', Mock(side_effect=RuntimeError('识别失败')))
        tray.screenshot.recognize_requested.emit(image, False)
        dialog = next(d for d in tray.result_windows if d.isVisible())
        deadline = time.monotonic() + 3
        while '失败' not in dialog.status.text() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert '失败' in dialog.status.text()
        assert len(store.list_items()) == 2
        dialog.close()
    finally:
        store.close()


def test_translation_preview_preserves_source_and_exports_at_native_resolution(tmp_path, monkeypatch):
    from ui.screenshot_results import ScreenshotResults
    from PyQt6.QtWidgets import QFileDialog
    app = QApplication.instance() or QApplication([])
    image = QImage(720, 200, QImage.Format.Format_RGB32)
    image.fill(0xff336699)
    image.setDevicePixelRatio(1.5)
    original = image.copy()
    dialog = ScreenshotResults(Mock(), dict(id='shot', signature='hash', image=image))
    dialog.auto_translate = False
    dialog._recognized(Recognition((TextLine('Save', 5, 5, 180, 45), TextLine('Open', 420, 100, 680, 160))), '')
    dialog._translated('保存\n打开文件', '')
    assert hasattr(dialog, 'preview_image')
    translated = dialog.preview_image()
    assert translated.size() == image.size()
    assert translated.pixel(7, 7) != original.pixel(7, 7)
    assert translated.pixel(422, 102) != original.pixel(422, 102)
    assert translated.pixel(320, 70) == original.pixel(320, 70)
    assert image == original
    dialog.tabs.setCurrentIndex(0)
    assert dialog.preview_image() == original
    dialog.tabs.setCurrentIndex(1)
    target = tmp_path / 'translated.png'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(target), 'PNG'))
    dialog.save_image.click()
    assert QImage(str(target)).size() == original.size()
    assert QImage(str(target)).pixel(422, 102) == translated.pixel(422, 102)
    dialog.close()
