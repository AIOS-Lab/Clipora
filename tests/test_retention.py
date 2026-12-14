import sys
from pathlib import Path
from unittest.mock import Mock

from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core.clipboard_mgr import ClipboardManager
from core.clipboard_store import ClipboardStore


def test_retention_protects_starred_pinned_and_cutoff(tmp_path, monkeypatch):
    store = ClipboardStore(tmp_path / 'history.db')
    try:
        monkeypatch.setattr('core.clipboard_store._now_ts', lambda: 30 * 86400 + 100)
        rows = [store.save_text_item(str(i), created_at=i)['id'] for i in (1, 2, 99, 100, 101)]
        store.set_item_favorite(rows[0], True)
        store.set_item_pinned(rows[1], True)
        assert store.prune_history() == []
        assert store.prune_history(days=30) == [rows[2]]
        assert store.prune_history(limit=1) == [rows[3]]
        assert {r['id'] for r in store.list_items()} == {rows[0], rows[1], rows[4]}
        assert store._conn.execute('PRAGMA foreign_key_check').fetchall() == []
    finally:
        store.close()


def test_prune_removes_managed_images_only(tmp_path):
    store = ClipboardStore(tmp_path / 'history.db')
    try:
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(1)
        first = store.save_image_item(image, created_at=1)
        image.fill(2)
        second = store.save_image_item(image, created_at=2)
        external = tmp_path / 'recording.mp4'
        external.write_bytes(b'protected')
        with store._conn:
            store._conn.execute('UPDATE item_assets SET asset_path=? WHERE item_id=?', (str(external), second['id']))
        assert len(store.prune_history(days=7)) == 2
        assert not Path(first['asset_path']).exists()
        assert not Path(first['thumb_path']).exists()
        assert external.read_bytes() == b'protected'
        assert store._conn.execute('SELECT COUNT(*) FROM item_assets').fetchone()[0] == 0
    finally:
        store.close()


def test_scheduled_cleanup_rechecks_settings_and_limits_each_batch(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = ClipboardStore(tmp_path / 'history.db')
    settings = QSettings(str(tmp_path / 'history.ini'), QSettings.Format.IniFormat)
    manager = ClipboardManager(Mock(), store, enable_native_polling=False)
    try:
        for i in range(105):
            store.save_text_item(f'历史 {i}', created_at=i + 1)
        timer = manager.start_retention(settings)
        timer.timeout.emit()
        assert store.data_summary()['total'] == 105
        settings.setValue('history/retention', '30d')
        timer.timeout.emit()
        assert store.data_summary()['total'] == 5
        settings.setValue('history/retention', 'unknown')
        timer.timeout.emit()
        assert store.data_summary()['total'] == 5
        settings.setValue('history/retention', '30d')
        timer.timeout.emit()
        assert store.data_summary()['total'] == 0
        assert timer.isActive()
    finally:
        manager.close()
