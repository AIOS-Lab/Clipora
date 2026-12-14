import sys
from pathlib import Path
from hashlib import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core.clipboard_store import ClipboardStore


def test_restore_legacy_text_preserves_metadata_and_does_not_resurrect(tmp_path):
    legacy = ClipboardStore(tmp_path / 'python' / 'clipboard.db')
    old = legacy.save_text_item('archived fragment', created_at=101)
    legacy.update_item_note(old['id'], 'early note')
    legacy.update_item_category(old['id'], '旧资料')
    legacy.set_item_favorite(old['id'], True)
    legacy.save_text_item('duplicate', created_at=102)
    legacy.close()
    before = sha256(legacy.db_path.read_bytes()).digest()
    current = ClipboardStore(tmp_path / 'pythonw' / 'clipboard.db')
    try:
        item = current.save_text_item('duplicate', created_at=1000)
        current.update_item_note(item['id'], 'new note')
        assert hasattr(current, 'restore_legacy_text')
        assert current.restore_legacy_text(legacy.db_path) == 1
        assert current.restore_legacy_text(legacy.db_path) == 0
        assert len(current.list_items()) == 2
        assert current.get_item(item['id'])['note'] == 'new note'
        hit, = current.list_items(query='early note')
        assert hit['category_name'] == '旧资料' and hit['is_favorite']
        assert hit['timestamp'] == 101 and hit['text_content'] == 'archived fragment'
        assert not current._conn.execute('PRAGMA foreign_key_check').fetchall()
        current.delete_item(hit['id'])
        assert current.restore_legacy_text(legacy.db_path) == 0
        assert len(current.list_items()) == 1
    finally:
        current.close()
    assert sha256(legacy.db_path.read_bytes()).digest() == before
