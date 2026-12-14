import os
import sys
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtCore import Qt, QSettings
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from core.app_settings import AppSettings
from core.clipboard_store import ClipboardStore
from core.clipboard_mgr import ClipboardManager
from ui.tray import TrayController


def test_workspace_without_tray_menu(tmp_path, monkeypatch):
    from ui import workspace as panel
    assert hasattr(panel, 'Workspace')
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    store = ClipboardStore(tmp_path / 'clipboard.db')
    manager = ClipboardManager(app.clipboard(), store, Mock(), enable_native_polling=False)
    tray = TrayController(app)
    tray.bind_capture(manager, settings, ['voiceinput.exe'])
    tray.bind_screenshot(manager)
    tray.bind_recording(tmp_path)
    tray.bind_media_keys(settings, Mock())
    try:
        old = store.save_text_item('archive needle')
        store.set_item_favorite(old['id'], True)
        store.save_text_item('recent text')
        w = panel.Workspace(manager)
        w.bind_tools(tray, Mock())
        w.show_panel()
        app.processEvents()
        assert not w.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert w.search_edit.isVisible()
        assert w.windowTitle() == '拾光 Clipora'
        assert tray.tray.toolTip().startswith(w.windowTitle())
        assert {16, 32, 48, 256} <= {s.width() for s in w.windowIcon().availableSizes()}
        assert tray.tray.icon().pixmap(24).toImage() == w.windowIcon().pixmap(24).toImage()
        assert not w.search_button.isVisible()
        w.search_edit.setText('needle')
        QTest.qWait(300)
        assert w.list_widget.count() == 1
        w.search_edit.setText('no match for sample')
        w.search_edit.returnPressed.emit()
        assert w.list_widget.count() == 0
        assert '匹配' in w.empty_state.text()
        w.search_edit.setText('needle')
        w.search_edit.returnPressed.emit()
        w.nav['assistant'].click()
        assert w.assistant_dialog.isVisible() and not w.assistant_dialog.isWindow()
        w.nav['organization'].click()
        assert w.organization.isVisible()
        w.nav['settings'].click()
        assert w.preferences.isVisible()
        assert 'voiceinput.exe' in w.preferences._exclusions.text()
        assert w.search_button.width() < 180
        w.nav['translate'].click()
        assert w.pages['translate'].input.isVisible()
        w.nav['settings'].click()
        w.preferences.models_requested.emit()
        assert w.assistant_dialog.tabs.currentIndex() == 1
        w.nav['data'].click()
        assert w.data_summary_label.isVisible()
        w.nav['history'].click()
        assert w.search_edit.text() == 'needle'
        w.apply_theme('dark')
        assert w.dark
        w.apply_theme('light')
        assert not w.dark
        w.close()
    finally:
        tray.media_keys.close()
        manager.close()


def test_real_tray_and_popup_routes_use_same_settings(tmp_path, monkeypatch):
    from ui.workspace import Workspace
    from ui.quick_paste_popup import QuickPastePopup
    from PyQt6.QtWidgets import QCheckBox
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'routes.ini'), QSettings.Format.IniFormat)
    settings.setValue('panel/geometry_version', 4)
    settings.setValue('panel/x', 0)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    store = ClipboardStore(tmp_path / 'clipboard.db')
    manager = ClipboardManager(app.clipboard(), store, Mock(), enable_native_polling=False)
    tray = TrayController(app)
    tray.bind_capture(manager, settings, ['voiceinput.exe'])
    tray.bind_screenshot(manager)
    tray.bind_recording(tmp_path)
    tray.bind_media_keys(settings, Mock())
    try:
        w = Workspace(manager)
        popup = QuickPastePopup(manager)
        w.bind_tools(tray, popup)
        tray.simplify_menu(w.open_settings, popup.show_near_caret)
        popup.open_settings_button.click()
        app.processEvents()
        assert w.preferences.isVisible()
        w.preferences.findChild(QCheckBox, 'pauseCapture').click()
        assert tray.pause_capture_action.isChecked()
        popup.open_main_button.click()
        app.processEvents()
        assert w.search_edit.isVisible()
        assert w.nav['history'].isChecked()
        assert not w.clear_btn.isVisible()
        w.nav['favorites'].click()
        assert w.favorite_filter_check.isChecked()
        w.nav['history'].click()
        assert not w.favorite_filter_check.isChecked()
        w.nav['videos'].click()
        assert w.assistant_dialog.type_combo.currentData() == 'video'
        w.nav['assistant'].click()
        assert w.assistant_dialog.type_combo.currentData() == 'all'
        w.close()
        popup.close()
    finally:
        tray.media_keys.close()
        manager.close()
