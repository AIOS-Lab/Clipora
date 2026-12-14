import os
import sys
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QInputDialog
from ui.tray import TrayController


def test_capture_preferences_round_trip(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = str(tmp_path / 'settings.ini')
    manager = Mock()
    tray = TrayController(app)
    assert hasattr(tray, 'bind_capture')
    tray.bind_capture(manager, QSettings(path, QSettings.Format.IniFormat), ['voiceinput.exe'])
    manager.set_excluded_processes.assert_called_once_with(['voiceinput.exe'])
    tray.pause_capture_action.trigger()
    manager.set_capture_paused.assert_called_with(True)
    assert '暂停' in tray.tray.toolTip()
    with patch.object(QInputDialog, 'getMultiLineText', return_value=(' Test.EXE\ntest.exe\n', True)):
        tray.exclude_action.trigger()
    manager.set_excluded_processes.assert_called_with(['test.exe'])
    restored = TrayController(app)
    other = Mock()
    restored.bind_capture(other, QSettings(path, QSettings.Format.IniFormat), ['voiceinput.exe'])
    other.set_capture_paused.assert_called_once_with(True)
    other.set_excluded_processes.assert_called_once_with(['test.exe'])
    with patch.object(QInputDialog, 'getMultiLineText', return_value=('', False)):
        restored.exclude_action.trigger()
    other.set_excluded_processes.assert_called_once_with(['test.exe'])
    with patch.object(QInputDialog, 'getMultiLineText', return_value=('', True)):
        restored.exclude_action.trigger()
    other.set_excluded_processes.assert_called_with([])
    restored.pause_capture_action.trigger()
    other.set_capture_paused.assert_called_with(False)


def test_tray_controls_real_capture_in_isolated_qt(tmp_path, monkeypatch):
    from PyQt6.QtCore import QMimeData, QObject, pyqtSignal
    from core.capture_policy import DEFAULT_EXCLUDED_PROCESSES
    from core.clipboard_mgr import ClipboardManager
    from core.clipboard_store import ClipboardStore

    class Clipboard(QObject):
        dataChanged = pyqtSignal()
        sequence = 1
        owner = 'editor.exe'

        def __init__(self):
            super().__init__()
            self.payload = QMimeData()
            self.payload.setText('启动时的文本')

        def mimeData(self):
            return self.payload

        def copy(self, text, owner):
            self.owner = owner
            self.sequence += 1
            self.payload.setText(text)
            self.dataChanged.emit()

    app = QApplication.instance() or QApplication([])
    clipboard = Clipboard()
    settings = QSettings(str(tmp_path / 'test.ini'), QSettings.Format.IniFormat)
    settings.setValue('capture/paused', True)
    monkeypatch.setattr(ClipboardManager, '_default_clipboard_owner_provider', lambda self: clipboard.owner, raising=False)
    monkeypatch.setattr(ClipboardManager, 'DEFERRED_CAPTURE_DELAYS_MS', ())
    monkeypatch.setattr('core.clipboard_mgr.AppSettings.load_memory_analysis_settings', lambda: {'enabled': False})
    store = ClipboardStore(tmp_path / 'history.db')
    manager = ClipboardManager(clipboard, store, clipboard_sequence_provider=lambda: clipboard.sequence, enable_native_polling=False)
    try:
        tray = TrayController(app)
        tray.bind_capture(manager, settings, DEFAULT_EXCLUDED_PROCESSES)
        manager.capture_current_clipboard()
        clipboard.copy('暂停时的文本', 'editor.exe')
        tray.pause_capture_action.trigger()
        manager._capture_deferred_clipboard_snapshot()
        clipboard.copy('语音中转', 'ImeService.exe')
        clipboard.copy('语音中转二', 'voiceinput.exe')
        assert not store.list_items()
        clipboard.copy('主动复制', 'editor.exe')
        assert [r['text_content'] for r in store.list_items()] == ['主动复制']
    finally:
        manager.close()
