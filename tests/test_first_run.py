from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QSettings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import main


@pytest.mark.parametrize('choice', [(False, True), (False, False), (True, False)])
def test_local_first_run_starts_quietly_without_general_provider(monkeypatch, tmp_path, choice):
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(main.AppSettings, 'settings', lambda: settings)
    monkeypatch.delenv('SILICONFLOW_API_KEY', raising=False)
    welcome = Mock(return_value=(*choice, 'Alt+V'))
    monkeypatch.setattr(main, 'choose_capture', welcome)
    monkeypatch.setattr(main, 'get_data_root', lambda: tmp_path)
    for name in ('SingleInstanceGuard', 'QApplication', 'TrayController', 'ClipboardManager',
                 'ClipboardStore', 'HistoryPanel', 'QuickPastePopup',
                 'QTimer', 'open_llm_settings'):
        monkeypatch.setattr(main, name, Mock())
    main.ClipboardStore.return_value.db_path = tmp_path / 'clipboard.db'
    main.QApplication.return_value.exec.return_value = 0
    assert main.main() == 0
    for call in main.QTimer.singleShot.call_args_list:
        call.args[1]()
    main.open_llm_settings.assert_not_called()
    capture = main.ClipboardManager.return_value.capture_current_clipboard
    if choice[1]:
        capture.assert_called_once()
    else:
        capture.assert_not_called()
    main.TrayController.return_value.show.assert_called_once()
    main.HistoryPanel.return_value.show_panel.assert_called_once()
    assert main.AppSettings.load_memory_analysis_settings()['key_optional']

    welcome.assert_called_once_with(tmp_path)
    assert settings.value('hotkeys/paste') == 'Alt+V'


def test_capture_choices_survive_restart(monkeypatch, tmp_path):
    for paused, sync in ((True, False), (False, False), (False, True)):
        settings = QSettings(str(tmp_path / f'{paused}-{sync}.ini'), QSettings.Format.IniFormat)
        welcome = Mock(return_value=(paused, sync, ''))
        monkeypatch.setattr(main, 'choose_capture', welcome)
        monkeypatch.setattr(main, 'get_data_root', lambda: tmp_path)
        assert not main.prepare_capture(settings, background=True)
        welcome.assert_not_called()
        assert main.prepare_capture(settings, background=False)
        assert main.prepare_capture(settings, background=True)
        assert main.prepare_capture(settings, background=False)
        welcome.assert_called_once_with(tmp_path)
        assert settings.value('capture/paused', type=bool) == paused
        assert settings.value('capture/sync_startup', type=bool) == sync


def test_close_welcome_exits_before_monitoring(monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(main.AppSettings, 'settings', lambda: settings)
    monkeypatch.setattr(main, 'choose_capture', lambda root: None)
    monkeypatch.setattr(main, 'get_data_root', lambda: tmp_path)
    monkeypatch.setattr(sys, 'argv', ['Clipora'])
    for name in ('SingleInstanceGuard', 'QApplication', 'ClipboardManager', 'ClipboardStore'):
        monkeypatch.setattr(main, name, Mock())
    assert main.main() == 0
    main.ClipboardManager.assert_not_called()
    main.ClipboardStore.assert_not_called()
    main.SingleInstanceGuard.return_value.release.assert_called_once()
    assert not settings.allKeys()


def test_existing_settings_preserve_pause(monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    settings.setValue('prompt/default_prompt', '已有配置')
    settings.setValue('capture/paused', True)
    monkeypatch.setattr(main, 'choose_capture', Mock())
    assert main.prepare_capture(settings, background=False)
    main.choose_capture.assert_not_called()
    assert settings.value('capture/paused', type=bool)
