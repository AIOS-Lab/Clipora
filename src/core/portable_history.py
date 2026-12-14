from contextlib import closing
import hashlib
from pathlib import Path
import shutil
import sqlite3
import tempfile


def rebase_assets(db, assets, thumbs):
    changes = []
    for key, original, thumb in db.execute('SELECT item_id,asset_path,thumb_path FROM item_assets'):
        local = str(assets / Path(original).name)
        small = str(thumbs / Path(thumb).name) if thumb else ''
        if (original, thumb) != (local, small):
            changes.append((local, small, key))
    if changes:
        with db:
            db.executemany('UPDATE item_assets SET asset_path=?, thumb_path=? WHERE item_id=?', changes)


def _digest(path):
    with path.open('rb') as reader:
        return hashlib.file_digest(reader, 'sha256').digest()


def seed_history(source: Path, destination: Path, legacy: Path | None = None) -> int:
    from core.clipboard_store import ClipboardStore

    source = source.resolve()
    destination = destination.resolve()
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError('目标数据目录已有内容，已停止迁移')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.history-') as tmp:
        stage = Path(tmp) / 'data'
        stage.mkdir()
        path = stage / 'clipboard.db'
        with closing(sqlite3.connect((source / 'clipboard.db').as_uri() + '?mode=ro', uri=True)) as original, closing(sqlite3.connect(path)) as snapshot:
            original.backup(snapshot)
            for folder, column in [('assets', 'asset_path'), ('thumbs', 'thumb_path')]:
                (stage / folder).mkdir()
                for (value,) in snapshot.execute(f'SELECT {column} FROM item_assets'):
                    if not value:
                        continue
                    old = source / folder / Path(value).name
                    new = stage / folder / old.name
                    shutil.copyfile(old, new)
                    if _digest(old) != _digest(new):
                        raise OSError('迁移图片校验失败')
        with closing(ClipboardStore(path)) as store:
            if legacy is not None:
                store.restore_legacy_text(legacy)
            db = store._conn
            rebase_assets(db, destination / 'assets', destination / 'thumbs')
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('迁移后的历史数据库校验失败')
            count = db.execute('SELECT COUNT(*) FROM items').fetchone()[0]
        if destination.exists():
            destination.rmdir()
        stage.rename(destination)
        return count
