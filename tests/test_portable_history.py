import sys
from pathlib import Path
from shutil import copytree

import pytest
from PyQt6.QtGui import QImage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core.clipboard_store import ClipboardStore


def test_moved_history_never_deletes_source_assets(tmp_path):
    source = tmp_path / 'old'
    store = ClipboardStore(source / 'clipboard.db')
    image = QImage(25, 20, QImage.Format.Format_RGB32)
    image.fill(0xff336699)
    item = store.save_image_item(image)
    store.close()
    target = tmp_path / 'moved'
    copytree(source, target)
    local = ClipboardStore(target / 'clipboard.db')
    try:
        moved = local.get_item(item['id'])
        assert Path(moved['asset_path']).parent == target / 'assets'
        assert Path(moved['thumb_path']).parent == target / 'thumbs'
        assert not moved['image'].isNull()
        local.delete_item(item['id'])
        assert Path(item['asset_path']).is_file() and Path(item['thumb_path']).is_file()
        assert not Path(moved['asset_path']).exists()
    finally:
        local.close()


def test_seed_portable_is_atomic_and_preserves_existing_data(tmp_path):
    from core.portable_history import seed_history
    primary = tmp_path / 'pythonw'
    store = ClipboardStore(primary / 'clipboard.db')
    image = QImage(25, 20, QImage.Format.Format_RGB32)
    image.fill(0xff336699)
    item = store.save_image_item(image)
    legacy = ClipboardStore(tmp_path / 'python' / 'clipboard.db')
    legacy.save_text_item('only old')
    legacy.close()
    destination = tmp_path / 'data'
    destination.mkdir()
    try:
        assert seed_history(primary, destination, legacy.db_path) == 2
        with pytest.raises(FileExistsError):
            seed_history(primary, destination, legacy.db_path)
        Path(item['asset_path']).unlink()
        with pytest.raises(FileNotFoundError):
            seed_history(primary, tmp_path / 'failed')
        assert not (tmp_path / 'failed').exists()
        restored = ClipboardStore(destination / 'clipboard.db')
        try:
            assert restored.list_items(query='only old')
            assert not restored.get_item(item['id'])['image'].isNull()
        finally:
            restored.close()
    finally:
        store.close()
