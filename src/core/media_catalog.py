import sqlite3
from contextlib import closing
from pathlib import Path


class MediaCatalog:
    def __init__(self, folder: Path):
        self.path = folder / 'media.db'

    def add_video(self, file: str):
        path = Path(file).resolve(strict=True)
        if not path.is_file() or not path.stat().st_size:
            raise ValueError('找不到有效的录制文件')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS videos(path TEXT PRIMARY KEY COLLATE NOCASE, saved_ns INTEGER NOT NULL)')
            db.execute('INSERT INTO videos(path, saved_ns) VALUES(?, ?) ON CONFLICT(path) DO UPDATE SET saved_ns=excluded.saved_ns', (str(path), path.stat().st_mtime_ns))

    def _ensure_favorites(self, db):
        if not any(row[1] == 'favorite' for row in db.execute('PRAGMA table_info(videos)')):
            db.execute('ALTER TABLE videos ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0')

    def favorite(self, video_id, enabled):
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            self._ensure_favorites(db)
            db.execute('UPDATE videos SET favorite=? WHERE rowid=?', (int(enabled), int(video_id.removeprefix('video:'))))

    def search(self, query, start, end, favorite_only, limit):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            self._ensure_favorites(db)
            rows = db.execute('''SELECT rowid, path, saved_ns, favorite FROM videos
                WHERE instr(lower(path), lower(?)) > 0 AND saved_ns >= ? AND saved_ns < ? AND favorite >= ?
                ORDER BY favorite DESC, saved_ns DESC LIMIT ?''',
                (query, start * 1e9 if start is not None else 0, end * 1e9 if end is not None else 1e20,
                 int(favorite_only), limit))
            return [dict(id=f'video:{key}', type='video', asset_path=path, timestamp=stamp / 1e9,
                         content_preview=Path(path).name, is_favorite=bool(favorite))
                    for key, path, stamp, favorite in rows]

    def videos(self, limit: int = 100, query: str = '') -> list[Path]:
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=0.2)) as db:
            rows = db.execute('SELECT path FROM videos WHERE instr(lower(path), lower(?)) > 0 ORDER BY saved_ns DESC, path LIMIT ?', (query, limit))
            return [Path(row[0]) for row in rows]
