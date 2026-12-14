import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QInputDialog, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSpinBox, QWidget,
)
from ui.preferences import PreferencesPage
from ui.tray import TrayController


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bound_tray(app, tmp_path):
    settings = QSettings(str(tmp_path / 'preferences.ini'), QSettings.Format.IniFormat)
    manager = Mock()
    native = Mock()
    native.RegisterHotKey.side_effect = lambda hwnd, key, mods, vk: vk != ord('Z')
    tray = TrayController(app)
    tray.bind_capture(manager, settings, ['voiceinput.exe'])
    tray.screenshot_action = tray.menu.addAction('截图')
    tray.record_action = tray.menu.addAction('录屏')
    tray.bind_media_keys(settings, native)

    def apply_popup(enabled):
        settings.setValue('auto_popup_enabled', enabled)
        settings.sync()
        tray.set_auto_popup_enabled(enabled)

    tray.toggle_auto_popup_signal.connect(apply_popup)
    try:
        yield tray, settings, manager
    finally:
        tray.media_keys.close()
        tray.deleteLater()


@pytest.fixture
def page(bound_tray):
    tray, settings, _ = bound_tray
    widget = PreferencesPage(tray, settings)
    try:
        yield widget
    finally:
        widget.close()
        widget.deleteLater()


def test_embedded_page_contract(bound_tray):
    tray, settings, _ = bound_tray
    host = QWidget()
    page = PreferencesPage(tray, settings, host)
    assert isinstance(page, QWidget)
    assert page.parentWidget() is host
    page.refresh()
    assert not settings.allKeys()


def test_cards_scroll_within_the_host_width(app, page):
    scroll = page.findChild(QScrollArea)
    assert scroll.widgetResizable()
    cards = page.findChildren(QFrame, 'settingsCard')
    assert len(cards) >= 4
    for card in cards:
        roles = {label.property('role') for label in card.findChildren(QLabel)}
        assert {'sectionTitle', 'muted'} <= roles
    for width in (640, 950):
        page.resize(width, 400)
        page.show()
        app.processEvents()
        assert page.width() == width
        assert scroll.horizontalScrollBar().maximum() == 0
        assert scroll.verticalScrollBar().maximum() > 0


def test_clipboard_checkboxes_apply_and_follow_tray(page, bound_tray):
    tray, settings, manager = bound_tray
    pause = page.findChild(QCheckBox, 'pauseCapture')
    popup = page.findChild(QCheckBox, 'autoPopup')
    pause.click()
    popup.click()
    assert settings.value('capture/paused', type=bool)
    assert settings.value('auto_popup_enabled', type=bool)
    manager.set_capture_paused.assert_called_with(True)
    tray.pause_capture_action.trigger()
    tray.auto_popup_action.trigger()
    assert not pause.isChecked()
    assert not popup.isChecked()
    tray.set_auto_popup_enabled(True)
    page.refresh()
    assert popup.isChecked()
    assert not settings.value('auto_popup_enabled', type=bool)


def test_exclusions_use_existing_editor_and_refresh_summary(page, bound_tray, monkeypatch):
    tray, settings, manager = bound_tray
    edit = page.findChild(QPushButton, 'editExclusions')
    summary = page.findChild(QLabel, 'excludedProcessesSummary')
    monkeypatch.setattr(QInputDialog, 'getMultiLineText', lambda *args: ('Editor.EXE\neditor.exe', True))
    edit.click()
    manager.set_excluded_processes.assert_called_with(['editor.exe'])
    assert settings.contains('capture/excluded_processes')
    assert summary.text().count('editor.exe') == 1
    monkeypatch.setattr(QInputDialog, 'getMultiLineText', lambda *args: ('', True))
    tray.exclude_action.trigger()
    assert 'editor.exe' not in summary.text()
    manager.set_excluded_processes.assert_called_with([])


def test_recent_limit_uses_shared_setting_and_bounds(page, bound_tray, monkeypatch):
    tray, settings, _ = bound_tray
    limit = page.findChild(QSpinBox, 'recentLimit')
    assert (limit.minimum(), limit.maximum(), limit.value()) == (50, 100, 100)
    limit.setValue(50)
    assert settings.value('quick_paste/recent_limit', type=int) == 50
    monkeypatch.setattr(QInputDialog, 'getInt', lambda *args: (73, True))
    tray.media_keys.edit_limit()
    page.refresh()
    assert limit.value() == 73
    settings.setValue('quick_paste/recent_limit', '无效')
    page.refresh()
    assert limit.value() == 100
    assert settings.value('quick_paste/recent_limit') == '无效'


def test_hotkeys_apply_conflict_clear_and_follow_tray(page, bound_tray):
    tray, settings, _ = bound_tray
    capture = page.findChild(QLineEdit, 'captureHotkey')
    record = page.findChild(QLineEdit, 'recordHotkey')
    apply_capture = page.findChild(QPushButton, 'applyCaptureHotkey')
    feedback = page.findChild(QLabel, 'captureHotkeyStatus')
    assert capture.text() == 'Ctrl+Alt+Q'
    active = tray.media_keys.active['capture']
    capture.setText('Ctrl+Alt+Z')
    apply_capture.click()
    assert '已被占用' in feedback.text()
    assert tray.media_keys.active['capture'] is active
    assert not settings.contains('hotkeys/capture')
    capture.setText('Ctrl+Alt+F8')
    apply_capture.click()
    assert settings.value('hotkeys/capture') == 'Ctrl+Alt+F8'
    assert '已注册' in feedback.text()
    assert not tray.media_keys.change('record', 'Ctrl+Alt+F9')
    assert record.text() == 'Ctrl+Alt+F9'
    capture.clear()
    apply_capture.click()
    assert settings.value('hotkeys/capture') == ''
    assert 'capture' not in tray.media_keys.active


def test_theme_is_saved_and_refresh_does_not_emit(page, bound_tray):
    _, settings, _ = bound_tray
    picker = page.findChild(QComboBox, 'themeChoice')
    changed = []
    page.theme_changed.connect(changed.append)
    assert picker.currentData() == 'system'
    picker.setCurrentIndex(picker.findData('dark'))
    persisted = QSettings(settings.fileName(), QSettings.Format.IniFormat)
    assert persisted.value('appearance/theme') == 'dark'
    assert changed == ['dark']
    persisted.setValue('appearance/theme', 'light')
    persisted.sync()
    page.refresh()
    assert picker.currentData() == 'light'
    assert changed == ['dark']


def test_settings_destinations_reuse_tray_and_emit_host_navigation(page, bound_tray):
    tray, _, _ = bound_tray
    routes = []
    tray.open_logs_signal.connect(lambda: routes.append('logs'))
    tray.prompt_settings_signal.connect(lambda: routes.append('prompt'))
    tray.llm_settings_signal.connect(lambda: routes.append('llm'))
    page.models_requested.connect(lambda: routes.append('models'))
    page.data_requested.connect(lambda: routes.append('data'))
    for name in ('openLogs', 'openPromptSettings', 'openGeneralModels', 'openSmartModels', 'openDataManagement'):
        page.findChild(QPushButton, name).click()
    assert routes == ['logs', 'prompt', 'llm', 'models', 'data']


def test_startup_sync_can_be_disabled(page, bound_tray):
    _, settings, _ = bound_tray
    control = page.findChild(QCheckBox, 'syncStartup')
    assert control is not None and control.isChecked()
    control.click()
    assert not settings.value('capture/sync_startup', True, type=bool)


def test_welcome_options(app, tmp_path):
    from PyQt6.QtCore import QTimer
    from ui.welcome import choose_capture
    for action, result in [('startCapture', (False, False)), ('pauseCapture', (True, False)), ('close', None)]:
        def respond():
            dialog = app.activeModalWidget()
            if action == 'close':
                dialog.close()
            else:
                dialog.findChild(QPushButton, action).click()
        QTimer.singleShot(0, respond)
        assert choose_capture(tmp_path) == ((*result, 'Ctrl+Shift+V') if result else None)


def test_model_consent_is_explicit_and_reversible(page, bound_tray, monkeypatch):
    from core.app_settings import AppSettings
    _, settings, _ = bound_tray
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    control = page.findChild(QCheckBox, 'enableModelRequests')
    assert control is not None and not control.isChecked()
    control.click()
    assert settings.value('privacy/model_requests', False, type=bool)
    control.click()
    assert not settings.value('privacy/model_requests', True, type=bool)


def test_history_policy_requires_confirmation(page, bound_tray, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    _, settings, _ = bound_tray
    choice = page.findChild(QComboBox, 'historyRetention')
    assert choice and choice.currentData() == 'all'
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.No)
    choice.setCurrentIndex(choice.findData('30d'))
    assert choice.currentData() == 'all' and not settings.contains('history/retention')
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    choice.setCurrentIndex(choice.findData('30d'))
    assert settings.value('history/retention') == '30d'
    choice.setCurrentIndex(choice.findData('all'))
    assert settings.value('history/retention') == 'all'


def test_paste_hotkey_rolls_back_and_tray_tracks_binding(page, bound_tray):
    tray, settings, _ = bound_tray
    tray.recent_recordings = tray.menu.addMenu('录屏文件')
    paste = Mock()
    tray.simplify_menu(Mock(), paste)
    keys = tray.media_keys
    editor = page.findChild(QLineEdit, 'pasteHotkey')
    save = page.findChild(QPushButton, 'applyPasteHotkey')
    assert editor.text() == 'Ctrl+Shift+V'
    editor.setText('Alt+V')
    save.click()
    active = keys.active['paste']
    assert active.registered and settings.value('hotkeys/paste') == 'Alt+V'
    action = next(a for a in tray.menu.actions() if a.text().startswith('快捷粘贴'))
    assert 'Alt+V' in action.text()
    active.callback()
    paste.assert_called_once()
    for conflict in ('Ctrl+Alt+Q', 'Alt+Z', 'F'):
        editor.setText(conflict)
        save.click()
        assert keys.active['paste'] is active and active.registered
        assert settings.value('hotkeys/paste') == 'Alt+V'
    assert not keys.change('capture', 'Ctrl+Shift+V')
    editor.clear()
    save.click()
    assert not active.registered and 'paste' not in keys.active
    assert action.text() == '快捷粘贴'
    action.trigger()
    assert paste.call_count == 2


def test_adaptive_popup_setting(page, bound_tray):
    _, settings, _ = bound_tray
    control = page.findChild(QCheckBox, 'adaptivePopup')
    assert control and not control.isChecked()
    control.click()
    assert settings.value('quick_paste/adaptive', False, type=bool)


def test_manual_update_only(page, monkeypatch):
    button = page.findChild(QPushButton, 'checkUpdates')
    assert button is not None and button.isEnabled()
    from core.release import VERSION
    assert VERSION in page.findChild(QLabel, 'currentVersion').text()
    assert page.findChild(QLabel, 'updateStatus').text().startswith('手动')
    reply = Mock()
    reply.attribute.return_value = 200
    reply.readAll.return_value = b'{"tag_name":"v2.0.0"}'
    get = Mock(return_value=reply)
    monkeypatch.setattr('PyQt6.QtNetwork.QNetworkAccessManager.get', get)
    page.refresh()
    get.assert_not_called()
    button.click()
    button.click()
    get.assert_called_once()
    assert get.call_args.args[0].url().toString() == 'https://api.github.com/repos/AIOS-Lab/Clipora/releases/latest'
    assert not button.isEnabled()
    reply.finished.connect.call_args.args[0]()
    assert button.isEnabled()
    assert '2.0.0' in page.findChild(QLabel, 'updateStatus').text()
