import sys
from pathlib import Path

from PyQt6.QtGui import QImage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core.clipboard_store import ClipboardStore
from core.local_ocr import Recognition, TextLine


def test_image_search_persists_independently_of_notes(tmp_path):
    db = tmp_path / 'test.db'
    store = ClipboardStore(db)
    image = QImage(64, 32, QImage.Format.Format_RGB32)
    image.fill(0xff112233)
    result = Recognition((TextLine('Windows 2026', 1, 2, 60, 29),))
    try:
        item = store.save_image_item(image)
        key = item['id']
        assert hasattr(store, 'save_ocr')
        assert not store.save_ocr(key, 'wrong', result)
        assert not store.list_items(query='2026')
        assert store.save_ocr(key, item['signature'], result, '视窗系统')
        store.update_item_note(key, '手写备注')
        store.update_item_category(key, '截图分类')
        store.save_image_item(image)
    finally:
        store.close()
    store = ClipboardStore(db)
    try:
        for phrase in ['2026', '视窗', '手写备注', '截图分类']:
            assert [r['id'] for r in store.list_items(query=phrase)] == [key]
        assert store.get_ocr(key) == (result, '视窗系统')
        store.delete_item(key)
        assert store.get_ocr(key) is None
        assert not store.save_ocr(key, item['signature'], result)
    finally:
        store.close()


def test_reopening_after_old_version_reindexed_a_note_restores_ocr(tmp_path):
    path = tmp_path / 'history.db'
    store = ClipboardStore(path)
    try:
        image = QImage(64, 32, QImage.Format.Format_RGB32)
        image.fill(0xff774411)
        item = store.save_image_item(image)
        key = item['id']
        result = Recognition((TextLine('unique scan', 1, 1, 30, 20),))
        store.save_ocr(key, item['signature'], result, '识别译文')
        store.update_item_note(key, 'rollback-note')
        with store._conn:
            store._conn.execute('UPDATE fts_items SET search_text=? WHERE item_id=?', ('rollback-note', key))
    finally:
        store.close()
    for _ in range(2):
        store = ClipboardStore(path)
        try:
            for term in ('unique scan', '识别译文', 'rollback-note'):
                assert [r['id'] for r in store.list_items(query=term)] == [key]
            assert store.get_item(key)['search_text'].count('unique scan') == 1
        finally:
            store.close()
