import os
import sys
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication
from ui.tray import TrayController


def test_media_keys_conflict_restore_and_disable(tmp_path):
    app = QApplication.instance() or QApplication([])
    tray = TrayController(app)
    assert hasattr(tray, 'bind_media_keys')
    tray.screenshot_action = tray.menu.addAction('截图')
    tray.record_action = tray.menu.addAction('录屏')
    native = Mock()
    native.RegisterHotKey.side_effect = lambda hwnd, key, mods, vk: vk != ord('Z')
    settings = QSettings(str(tmp_path / 'hotkeys.ini'), QSettings.Format.IniFormat)
    tray.bind_media_keys(settings, native)
    keys = tray.media_keys
    try:
        assert set(keys.active) == {'capture', 'record', 'paste'}
        assert keys.current('paste') == 'Ctrl+Shift+V'
        assert keys.change('capture', 'Ctrl+Alt+Z')
        assert keys.active['capture'].registered
        assert not settings.contains('hotkeys/capture')
        assert keys.change('capture', 'Ctrl+Shift+V')
        assert keys.change('capture', 'F')
        assert not keys.change('capture', 'Ctrl+Alt+F8')
        assert settings.value('hotkeys/capture') == 'Ctrl+Alt+F8'
        assert keys.change('record', 'Ctrl+Alt+F8')
        assert not keys.change('record', '')
        assert 'record' not in keys.active
        assert tray.record_action.isEnabled()
    finally:
        keys.close()
    assert not keys.active
