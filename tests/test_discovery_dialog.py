import sys
from pathlib import Path

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QPushButton

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from core.app_settings import AppSettings
from discovery import AssistantDialog


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    ini = str(tmp_path / "fake.ini")
    monkeypatch.setattr(AppSettings, "settings", lambda: QSettings(ini, QSettings.Format.IniFormat))


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def test_non_modal_dialog_supports_locate_copy_and_favorite(app):
    calls = []

    class Manager:
        def get_history(self, **filters):
            return [{"id": "sample-id", "type": "text", "content_preview": "示例"}]

        def copy_item_to_clipboard(self, item):
            calls.append(("copy", item["id"]))

        def set_item_favorite(self, item_id, enabled):
            calls.append(("favorite", item_id, enabled))

    dialog = AssistantDialog(Manager())
    dialog.locate_requested.connect(lambda item: calls.append(("locate", item)))
    assert dialog.isModal() is False
    buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
    buttons["本地检索"].click()
    buttons["定位"].click()
    buttons["复制"].click()
    buttons["切换收藏"].click()
    assert calls == [("locate", "sample-id"), ("copy", "sample-id"), ("favorite", "sample-id", True)]
    dialog.close()


def test_video_discovery_uses_media_catalog(app, tmp_path, monkeypatch):
    from unittest.mock import Mock
    from PyQt6.QtGui import QDesktopServices
    from core.clipboard_store import ClipboardStore
    from core.media_catalog import MediaCatalog
    store = ClipboardStore(tmp_path / 'clipboard.db')
    manager = Mock(store=store)
    movie = tmp_path / '会议_2026.mp4'
    movie.write_bytes(b'synthetic')
    catalog = MediaCatalog(tmp_path)
    catalog.add_video(str(movie))
    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(Path(url.toLocalFile())) or True)
    dialog = AssistantDialog(manager)
    try:
        dialog.query_edit.setText('会议')
        dialog.run_search()
        assert dialog.results.count() == 1
        dialog.type_combo.setCurrentIndex(dialog.type_combo.findData('video'))
        dialog.run_search()
        assert dialog._selected()['type'] == 'video'
        dialog._locate_selected()
        assert opened == [movie]
        dialog._copy_selected()
        assert manager.copy_item_to_clipboard.call_args.args[0]['text_content'] == str(movie)
        dialog._favorite_selected()
        catalog.add_video(str(movie))
        assert dialog.service.search(item_type='video', favorite_only=True)[0]['is_favorite']
        assert not dialog.service.search(item_type='video', end=1)
        assert not store.list_recent_summaries(100)
        movie.unlink()
        dialog._locate_selected()
        assert len(opened) == 1 and '文件' in dialog.status.text()
    finally:
        dialog.close()
        store.close()
