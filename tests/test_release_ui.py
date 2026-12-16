import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtWidgets import QApplication, QPushButton
from PyQt6.QtCore import QSettings
from core.app_settings import AppSettings
from core.clipboard_mgr import ClipboardManager
from core.clipboard_store import ClipboardStore
from ui.tray import TrayController
from ui.workspace import Workspace


def test_brand_and_project_links(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'test.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    manager = ClipboardManager(app.clipboard(), ClipboardStore(tmp_path / 'test.db'), Mock(), enable_native_polling=False)
    tray = TrayController(app)
    window = Workspace(manager)
    try:
        assert window.windowIcon().cacheKey() == tray.tray.icon().cacheKey()
        opened = []
        monkeypatch.setattr('PyQt6.QtGui.QDesktopServices.openUrl', lambda url: opened.append(url.toString()) or True)
        window.resize(830, 600)
        window.show()
        app.processEvents()
        for key in ('repositoryLink', 'websiteLink'):
            link = window.findChild(QPushButton, key)
            assert link.isVisible() and link.width() >= link.sizeHint().width()
            assert link.text() == link.toolTip().removeprefix('https://')
            link.click()
        assert opened == ['https://github.com/AIOS-Lab/Clipora', 'https://prismor.org']
        assert window.width() == 830
        assert window.preview_stack.y() < window.favorite_btn.y()
    finally:
        window.close()
        manager.close()


@pytest.mark.parametrize('tag,expected', [('v1.0.0', '发现新版本'), ('v0.9.9', '暂无更新'), ('v1.10.0', '发现新版本'), ('unknown', '无法识别')])
def test_version_comparison(tag, expected):
    from ui.release import update_message
    assert expected in update_message(200, json.dumps({'tag_name': tag}).encode())
    assert '未找到' in update_message(404, b'')
    assert '稍后' in update_message(403, b'')
    assert '失败' in update_message(0, b'')
    assert '无法识别' in update_message(200, b'bad data')


def test_real_update_request_loopback(monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QFrame, QVBoxLayout, QLabel
    from ui import release
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"tag_name":"v2.1.0"}')

    app = QApplication.instance() or QApplication([])
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        monkeypatch.setattr(release, 'LATEST', f'http://127.0.0.1:{server.server_port}/latest')
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            frame = QFrame()
            release.add_release_controls(QVBoxLayout(frame))
            button = frame.findChild(QPushButton, 'checkUpdates')
            button.click()
            for _ in range(150):
                if button.isEnabled():
                    break
                QTest.qWait(20)
            assert calls == ['/latest']
            assert '2.1.0' in frame.findChild(QLabel, 'updateStatus').text()
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize('theme,width,height', [('dark', 1108, 658), ('light', 830, 600)])
def test_compact_workspace_geometry(theme, width, height, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'style.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    store = ClipboardStore(tmp_path / 'test.db')
    manager = ClipboardManager(app.clipboard(), store, Mock(), enable_native_polling=False)
    for i in range(36):
        store.save_text_item(f'项目周报 {i} ' + '会议摘要和详细记录' * 12)
    window = Workspace(manager)
    try:
        window.apply_theme(theme)
        window.show()
        app.processEvents()
        window.resize(width, height)
        app.processEvents()
        assert window.text_preview.font().pixelSize() == 13
        assert window.nav['history'].font().pixelSize() == 13
        assert window.list_widget.sizeHintForRow(0) <= 62
        assert window.list_widget.viewport().height() >= 6 * window.list_widget.sizeHintForRow(0)
        assert {w.height() for w in (window.search_edit, window.type_filter_combo, window.category_filter_combo, window.assistant_btn)} == {32}
        combo_pos = window.detail_category_combo.mapTo(window.preview_stack.parentWidget(), window.detail_category_combo.pos())
        assert window.preview_stack.geometry().bottom() < combo_pos.y()
        assert window.note_edit.geometry().bottom() <= window.details.currentWidget().height()
        assert not window.save_btn.isVisible()
        assert window.width() == width
    finally:
        window.close()
        manager.close()
