import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QApplication, QDialog
from ui.tray import TrayController


def test_recording_entry_lazy_single_instance_and_history(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    tray = TrayController(app)
    assert hasattr(tray, 'bind_recording')
    messages = []
    monkeypatch.setattr(tray, 'show_message', lambda *args: messages.append(args))
    monkeypatch.setitem(sys.modules, 'recording', None)
    folder = tmp_path / 'library'
    tray.bind_recording(folder)
    assert not messages
    tray.record_action.trigger()
    assert messages and '录屏' in messages[-1][0]

    class Dialog(QDialog):
        recording_saved = pyqtSignal(str)

    monkeypatch.setitem(sys.modules, 'recording', SimpleNamespace(RecordingDialog=Dialog))
    tray.record_action.trigger()
    dialog = tray.record_dialog
    assert dialog.isVisible()
    tray.record_action.trigger()
    assert tray.record_dialog is dialog
    path = tmp_path / '录屏.mp4'
    dialog.recording_saved.emit(str(path))
    assert tray.recent_recordings.isEmpty()
    path.write_bytes(b'file already verified by engine')
    dialog.recording_saved.emit(str(path))
    dialog.recording_saved.emit(str(path))
    assert len(tray.recent_recordings.actions()) == 1
    restored = TrayController(app)
    restored.bind_recording(folder)
    assert restored.recent_recordings.actions()[0].text() == path.name
    path.unlink()
    restored.recent_recordings.actions()[0].trigger()
    assert not path.exists()
    dialog.close()
