import json
import os
import sys
import tempfile
from pathlib import Path
from time import monotonic


def run_check(report_path):
    from core import runtime_paths

    result = {}
    with Path(report_path).open('x', encoding='utf-8') as output:
        with tempfile.TemporaryDirectory() as temp:
            os.environ['WIN_CLIPBOARD_AI_PORTABLE'] = '1'
            os.environ['QT_QPA_PLATFORM'] = 'offscreen'
            runtime_paths.get_app_root = lambda: Path(temp)
            try:
                _exercise(result, Path(temp))
            except Exception as exc:
                result['error'] = f'{type(exc).__name__}: {exc}'
            finally:
                import logging
                logging.shutdown()
        json.dump(result, output, ensure_ascii=False, indent=2)
    return 0 if 'error' not in result and all(result.values()) else 1


def _exercise(result, root):
    from PyQt6.QtGui import QFont, QFontDatabase, QImage, QPainter
    from PyQt6.QtWidgets import QApplication
    from core.app_settings import AppSettings
    from core.clipboard_mgr import ClipboardManager
    from core.clipboard_store import ClipboardStore
    from core.local_ocr import recognize
    from discovery import AssistantDialog
    from ui.workspace import Workspace as HistoryPanel
    from ui.quick_paste_popup import QuickPastePopup
    from ui.tray import TrayController

    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    if sys.platform == "win32":
        QFontDatabase.addApplicationFont(str(Path(os.environ['SystemRoot']) / 'Fonts/msyh.ttc'))
    settings = AppSettings.settings()
    if not Path(settings.fileName()).resolve().is_relative_to(root.resolve()):
        raise RuntimeError('自检配置目录未隔离')
    AppSettings.ensure_defaults()
    store = ClipboardStore(root / 'data' / 'clipboard.db')
    manager = ClipboardManager(app.clipboard(), store, enable_native_polling=False)
    try:
        first = store.save_text_item('offline check')
        panel = HistoryPanel(manager)
        panel.show()
        app.processEvents()
        result['history'] = panel._selected_item()['id'] == first['id']
        popup = QuickPastePopup(manager)
        popup._load_items()
        result['quick_paste'] = popup._items[0]['id'] == first['id']
        tray = TrayController(app)
        tray.bind_screenshot(manager)
        tray.bind_capture(manager, settings, [])
        tray.bind_recording(store.db_path.parent)
        from ui.media_keys import MediaKeys
        for name in MediaKeys.defaults:
            settings.setValue('hotkeys/' + name, '')
        tray.bind_media_keys(settings)
        panel.bind_tools(tray, popup)
        tray.simplify_menu(panel.open_settings, popup.show_near_caret)
        popup.open_settings_requested.emit()
        result['settings'] = panel.preferences.isVisible()
        panel.nav['organization'].click()
        result['organization'] = panel.organization.isVisible()
        panel.nav['history'].click()
        image = QImage(640, 140, QImage.Format.Format_RGB32)
        image.fill(0xffffffff)
        painter = QPainter(image)
        painter.setFont(QFont('Microsoft YaHei', 36))
        painter.drawText(32, 90, '中文识别 2026')
        painter.end()
        shot = store.save_image_item(image, source_kind='screenshot')
        result['capture'] = not shot['image'].isNull() and tray.screenshot_action.isEnabled()
        try:
            ocr = recognize(image)
            result['ocr'] = ('2026' in ocr.text and '中文' in ocr.text.replace(' ', '')
                             and store.save_ocr(shot['id'], shot['signature'], ocr)
                             and bool(store.list_items(query='2026')))
        except Exception:
            result['ocr'] = False
        assistant = AssistantDialog(manager)
        assistant.show()
        assistant.query_edit.setText('offline check')
        assistant.run_search()
        timeout = monotonic() + 5
        while assistant._busy and monotonic() < timeout:
            app.processEvents()
        result['assistant'] = bool(assistant._items)

        recorder = None
        try:
            from recording import RecordingDialog
            recorder = RecordingDialog()
        except Exception:
            recorder = None
        result['recording'] = recorder is not None and recorder.session is not None
        if recorder is not None:
            if getattr(sys, 'frozen', False):
                result['audio_host'] = recorder.engine is not None and recorder.engine.is_file()
            try:
                result['video_roundtrip'] = _check_video(recorder.session, image, root)
            except Exception:
                result['video_roundtrip'] = False
            recorder.close()
        else:
            result['video_roundtrip'] = False
        assistant.close()
        popup.close()
        panel.hide()
        app.processEvents()
    finally:
        manager.close()


def _check_video(session, image, root):
    from PyQt6.QtCore import QEventLoop, QTimer
    from recording import engine

    class FixtureCapture:
        def __init__(self, target):
            self.image = image.copy()

        def frame(self):
            return self.image.copy()

        def close(self):
            pass

    loop = QEventLoop()
    saved = []
    errors = []
    session.saved.connect(saved.append)
    session.failed.connect(errors.append)
    session.saved.connect(loop.quit)
    session.failed.connect(loop.quit)
    target = engine.CaptureTarget.for_region('fixture', (0, 0, image.width(), image.height()))
    native = engine.NativeCapture
    engine.NativeCapture = FixtureCapture
    try:
        session.start(target, engine.AudioPlan(), root)
        QTimer.singleShot(1800, session.stop)
        QTimer.singleShot(20000, loop.quit)
        if not errors:
            loop.exec()
        if errors:
            raise RuntimeError(errors[0].splitlines()[0])
        return bool(saved and Path(saved[0]).stat().st_size > 1000 and session.duration_ms > 0)
    finally:
        session.stop()
        engine.NativeCapture = native
