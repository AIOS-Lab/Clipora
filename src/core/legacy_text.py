import sqlite3
import uuid
from contextlib import closing
from pathlib import Path


def restore(db: sqlite3.Connection, source: Path) -> int:
    source = source.resolve()
    added = 0
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=1)) as old, db:
        old.row_factory = sqlite3.Row
        old.execute('BEGIN')
        db.execute('BEGIN IMMEDIATE')
        db.execute('''CREATE TABLE IF NOT EXISTS legacy_text_sources (
            source TEXT NOT NULL, source_id TEXT NOT NULL, item_hash TEXT NOT NULL,
            local_id TEXT NOT NULL, PRIMARY KEY(source, source_id, item_hash))''')
        seen = {tuple(row) for row in db.execute(
            'SELECT source_id, item_hash FROM legacy_text_sources WHERE source=?', (str(source),))}
        categories = {}

        def mapped(category):
            if category is None:
                return None
            if category not in categories:
                row = old.execute('SELECT name,color,sort_order,is_builtin,created_at,updated_at FROM categories WHERE id=?', (category,)).fetchone()
                if not row:
                    raise ValueError('旧库分类缺失')
                db.execute('INSERT OR IGNORE INTO categories(name,color,sort_order,is_builtin,created_at,updated_at) VALUES(?,?,?,?,?,?)', tuple(row))
                categories[category] = db.execute('SELECT id FROM categories WHERE name=?', (row['name'],)).fetchone()[0]
            return categories[category]

        for row in old.execute('''SELECT i.*, t.text_content, t.html_content, t.normalized_text,
                n.note_text, n.updated_at AS note_time, f.search_text
                FROM items i JOIN item_text t ON t.item_id=i.id
                LEFT JOIN item_notes n ON n.item_id=i.id LEFT JOIN fts_items f ON f.item_id=i.id
                WHERE i.item_type='text' '''):
            key = row['id'], row['item_hash']
            if key in seen:
                continue
            existing = db.execute("SELECT id FROM items WHERE item_type='text' AND item_hash=? LIMIT 1", (row['item_hash'],)).fetchone()
            if existing:
                local_id = existing[0]
            else:
                local_id = str(uuid.uuid4())
                category = mapped(row['category_id'])
                db.execute('''INSERT INTO items(id,item_hash,item_type,source_kind,mime_type,category_id,
                    is_favorite,is_pinned,content_preview,metadata_json,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''', (local_id, row['item_hash'], 'text', row['source_kind'],
                    row['mime_type'], category, row['is_favorite'], row['is_pinned'], row['content_preview'],
                    row['metadata_json'], row['created_at'], row['updated_at']))
                db.execute('INSERT INTO item_text(item_id,text_content,html_content,normalized_text) VALUES(?,?,?,?)',
                           (local_id, row['text_content'], row['html_content'], row['normalized_text']))
                db.execute('INSERT INTO item_notes(item_id,note_text,updated_at) VALUES(?,?,?)',
                           (local_id, row['note_text'] or '', row['note_time'] or row['updated_at']))
                db.execute('INSERT INTO fts_items(item_id,search_text,updated_at) VALUES(?,?,?)',
                           (local_id, row['search_text'] or row['text_content'], row['updated_at']))
                for event in old.execute('SELECT * FROM item_category_events WHERE item_id=? ORDER BY id', (row['id'],)):
                    db.execute('''INSERT INTO item_category_events(item_id,item_hash,from_category_id,to_category_id,source,reason,created_at)
                        VALUES(?,?,?,?,?,?,?)''', (local_id, row['item_hash'], mapped(event['from_category_id']),
                        mapped(event['to_category_id']), event['source'], event['reason'], event['created_at']))
                added += 1
            db.execute('INSERT INTO legacy_text_sources VALUES(?,?,?,?)', (str(source), *key, local_id))
    return added
