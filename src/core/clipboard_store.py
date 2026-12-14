from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage

from core.runtime_paths import get_assets_dir, get_database_path, get_thumbs_dir


def _now_ts() -> int:
    return int(time.time())


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _short_preview(text: str, limit: int = 140) -> str:
    compact = _normalize_text(text)
    if len(compact) <= limit:
        return compact
    return compact[:limit].rstrip() + "..."


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes((text or "").encode("utf-8"))


class ClipboardStore:
    """本地剪贴板记忆本的 SQLite 持久化层。"""

    BUILTIN_CATEGORIES = [
        ("文本", 10, True),
        ("链接", 20, True),
        ("代码", 30, True),
        ("Prompt", 40, True),
        ("待办", 50, True),
        ("图片", 60, True),
        ("配置/账号", 70, True),
        ("其他", 80, True),
    ]

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        assets_dir: Path | None = None,
        thumbs_dir: Path | None = None,
    ):
        self.db_path = Path(db_path or get_database_path())
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path is None:
            self.assets_dir = get_assets_dir()
            self.thumbs_dir = get_thumbs_dir()
        else:
            self.assets_dir = Path(assets_dir or self.db_path.parent / "assets")
            self.thumbs_dir = Path(thumbs_dir or self.db_path.parent / "thumbs")
            self.assets_dir.mkdir(parents=True, exist_ok=True)
            self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._configure()
        self._init_schema()
        self._ensure_builtin_categories()
        from core.portable_history import rebase_assets
        rebase_assets(self._conn, self.assets_dir, self.thumbs_dir)
        self._repair_legacy_ocr_index()

    def _repair_legacy_ocr_index(self):
        with self._conn:
            self._conn.execute('''
                UPDATE fts_items AS f SET search_text = f.search_text
                    || CASE WHEN instr(f.search_text, o.recognized_text) = 0
                            THEN char(10) || o.recognized_text ELSE '' END
                    || CASE WHEN instr(f.search_text, o.translation) = 0
                            THEN char(10) || o.translation ELSE '' END
                FROM image_ocr AS o JOIN items AS i ON i.id = o.item_id AND i.item_hash = o.image_hash
                WHERE f.item_id = o.item_id AND (instr(f.search_text, o.recognized_text) = 0
                                             OR instr(f.search_text, o.translation) = 0)
            ''')

    # ------------------------------------------------------------------
    #  初始化与基础设施
    # ------------------------------------------------------------------
    def _configure(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.execute("PRAGMA temp_store = MEMORY")
            self._conn.execute('PRAGMA mmap_size = 134217728')
            self._conn.execute("PRAGMA busy_timeout = 3000")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    color TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    is_builtin INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    item_hash TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    source_kind TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT '',
                    category_id INTEGER,
                    is_favorite INTEGER NOT NULL DEFAULT 0,
                    is_pinned INTEGER NOT NULL DEFAULT 0,
                    content_preview TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    FOREIGN KEY(category_id) REFERENCES categories(id)
                );

                CREATE INDEX IF NOT EXISTS idx_items_created_at ON items(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_items_recent_order ON items(created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_items_display_order
                    ON items(is_pinned DESC, is_favorite DESC, created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_items_hash ON items(item_hash);
                CREATE INDEX IF NOT EXISTS idx_items_category ON items(category_id);
                CREATE INDEX IF NOT EXISTS idx_items_favorite ON items(is_favorite, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_items_pinned ON items(is_pinned, created_at DESC);

                CREATE TABLE IF NOT EXISTS item_text (
                    item_id TEXT PRIMARY KEY,
                    text_content TEXT NOT NULL,
                    html_content TEXT NOT NULL DEFAULT '',
                    normalized_text TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS item_assets (
                    item_id TEXT PRIMARY KEY,
                    asset_path TEXT NOT NULL,
                    thumb_path TEXT NOT NULL DEFAULT '',
                    sha256 TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    width INTEGER,
                    height INTEGER,
                    file_size INTEGER,
                    original_name TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_item_assets_sha256 ON item_assets(sha256);

                CREATE TABLE IF NOT EXISTS item_notes (
                    item_id TEXT PRIMARY KEY,
                    note_text TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS item_category_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT,
                    item_hash TEXT NOT NULL,
                    from_category_id INTEGER,
                    to_category_id INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY(from_category_id) REFERENCES categories(id),
                    FOREIGN KEY(to_category_id) REFERENCES categories(id)
                );

                CREATE INDEX IF NOT EXISTS idx_item_category_events_hash
                    ON item_category_events(item_hash, created_at DESC);

                CREATE TABLE IF NOT EXISTS analysis_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT NOT NULL,
                    analysis_type TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    requested_model TEXT NOT NULL DEFAULT '',
                    actual_model TEXT NOT NULL DEFAULT '',
                    tool_calls_supported INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'ok',
                    error_text TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    model TEXT NOT NULL DEFAULT '',
                    result_text TEXT NOT NULL DEFAULT '',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_analysis_results_item_created
                    ON analysis_results(item_id, created_at DESC, id DESC);

                CREATE TABLE IF NOT EXISTS image_ocr (
                    item_id TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
                    image_hash TEXT NOT NULL,
                    lines_json TEXT NOT NULL,
                    recognized_text TEXT NOT NULL,
                    translation TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS fts_items (
                    item_id TEXT PRIMARY KEY,
                    search_text TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_fts_items_updated_at ON fts_items(updated_at DESC);
                """
            )
            self._ensure_table_columns(
                "analysis_results",
                {
                    "requested_model": "TEXT NOT NULL DEFAULT ''",
                    "actual_model": "TEXT NOT NULL DEFAULT ''",
                    "tool_calls_supported": "INTEGER NOT NULL DEFAULT 0",
                    "status": "TEXT NOT NULL DEFAULT 'ok'",
                    "error_text": "TEXT NOT NULL DEFAULT ''",
                    "duration_ms": "INTEGER NOT NULL DEFAULT 0",
                },
            )
            self._conn.commit()

    def _ensure_builtin_categories(self) -> None:
        now = _now_ts()
        with self._lock:
            for name, sort_order, is_builtin in self.BUILTIN_CATEGORIES:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO categories
                        (name, color, sort_order, is_builtin, created_at, updated_at)
                    VALUES (?, '', ?, ?, ?, ?)
                    """,
                    (name, sort_order, 1 if is_builtin else 0, now, now),
                )
            self._conn.commit()

    # ------------------------------------------------------------------
    #  分类
    # ------------------------------------------------------------------
    def list_categories(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, name, color, sort_order, is_builtin, created_at, updated_at
                FROM categories
                ORDER BY sort_order ASC, name ASC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_category_by_id(self, category_id: int | None) -> dict[str, Any] | None:
        if category_id is None:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, name, color, sort_order, is_builtin, created_at, updated_at
                FROM categories
                WHERE id = ?
                """,
                (category_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_category_by_name(self, name: str) -> dict[str, Any] | None:
        clean_name = (name or "").strip()
        if not clean_name:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, name, color, sort_order, is_builtin, created_at, updated_at
                FROM categories
                WHERE name = ?
                """,
                (clean_name,),
            ).fetchone()
        return dict(row) if row else None

    def ensure_category(self, name: str, is_builtin: bool = False) -> dict[str, Any]:
        clean_name = (name or "").strip() or "其他"
        existing = self.get_category_by_name(clean_name)
        if existing:
            return existing

        now = _now_ts()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO categories
                    (name, color, sort_order, is_builtin, created_at, updated_at)
                VALUES (?, '', ?, ?, ?, ?)
                """,
                (
                    clean_name,
                    1000 if not is_builtin else 0,
                    1 if is_builtin else 0,
                    now,
                    now,
                ),
            )
            self._conn.commit()
        created = self.get_category_by_name(clean_name)
        if created is None:
            raise RuntimeError(f"无法创建分类：{clean_name}")
        return created

    def _ensure_table_columns(self, table_name: str, columns: dict[str, str]) -> None:
        existing = {
            row["name"]
            for row in self._conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        for column, ddl in columns.items():
            if column in existing:
                continue
            self._conn.execute(
                f"ALTER TABLE {table_name} ADD COLUMN {column} {ddl}"
            )

    def _resolve_category_from_override(self, item_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT e.to_category_id, c.name
                FROM item_category_events e
                JOIN categories c ON c.id = e.to_category_id
                WHERE e.item_hash = ? AND e.source = 'user'
                ORDER BY e.created_at DESC, e.id DESC
                LIMIT 1
                """,
                (item_hash,),
            ).fetchone()
        return dict(row) if row else None

    def find_item_by_hash(
        self,
        item_hash: str,
        *,
        item_type: str | None = None,
    ) -> dict[str, Any] | None:
        if not item_hash:
            return None
        params: list[Any] = [item_hash]
        where = "item_hash = ?"
        if item_type:
            where += " AND item_type = ?"
            params.append(item_type)
        with self._lock:
            row = self._conn.execute(
                f"""
                SELECT id
                FROM items
                WHERE {where}
                ORDER BY created_at DESC
                LIMIT 1
                """,
                params,
            ).fetchone()
        return self.get_item(row["id"]) if row else None

    def classify_text(self, text: str, html: str = "", item_hash: str | None = None) -> str:
        clean_text = (text or "").strip()
        if not clean_text:
            return "文本"

        normalized_hash = item_hash or _sha256_text(clean_text)
        override = self._resolve_category_from_override(normalized_hash)
        if override:
            return override["name"]

        lower = clean_text.lower()
        if self._looks_like_url(clean_text):
            return "链接"
        if self._looks_like_code(clean_text, html):
            return "代码"
        if self._looks_like_prompt(clean_text, html):
            return "Prompt"
        if self._looks_like_todo(clean_text):
            return "待办"
        if self._looks_like_account_or_config(clean_text):
            return "配置/账号"
        return "文本"

    @staticmethod
    def _looks_like_url(text: str) -> bool:
        return bool(re.fullmatch(r"https?://\S+", text.strip()))

    @staticmethod
    def _looks_like_code(text: str, html: str = "") -> bool:
        probe = f"{text}\n{html}".strip()
        if "```" in probe:
            return True

        code_signals = [
            r"\bdef\s+\w+\(",
            r"\bclass\s+\w+",
            r"\bimport\s+\w+",
            r"\bfrom\s+\w+\s+import\s+",
            r"\bfunction\s+\w+\(",
            r"\bconst\s+\w+",
            r"\blet\s+\w+",
            r"\bvar\s+\w+",
            r"\bSELECT\b",
            r"\bINSERT\b",
            r"\bUPDATE\b",
            r"\bDELETE\b",
            r"\bpackage\s+\w+",
            r"\bpublic\s+class\b",
        ]
        if any(re.search(pattern, probe, re.IGNORECASE) for pattern in code_signals):
            return True

        brace_score = probe.count("{") + probe.count("}") + probe.count(";")
        if brace_score >= 8:
            return True

        lines = [line for line in probe.splitlines() if line.strip()]
        indented_lines = sum(1 for line in lines if line.startswith("    ") or line.startswith("\t"))
        return len(lines) >= 4 and indented_lines >= 2

    @staticmethod
    def _looks_like_prompt(text: str, html: str = "") -> bool:
        probe = f"{text}\n{html}".strip()
        keywords = [
            "你是",
            "请",
            "扮演",
            "必须",
            "输出",
            "规则",
            "系统提示词",
            "Prompt",
            "system prompt",
            "assistant",
            "user",
        ]
        score = sum(1 for keyword in keywords if keyword.lower() in probe.lower())
        return score >= 3 or ("prompt" in probe.lower() and score >= 2)

    @staticmethod
    def _looks_like_todo(text: str) -> bool:
        probe = text.strip().lower()
        keywords = [
            "todo",
            "待办",
            "记得",
            "需要",
            "后续",
            "跟进",
            "稍后",
            "安排",
            "清单",
        ]
        if any(keyword in probe for keyword in keywords):
            return True
        return bool(re.search(r"^(\-|\*|\d+\.)\s+", probe, re.MULTILINE))

    @staticmethod
    def _looks_like_account_or_config(text: str) -> bool:
        probe = text.lower()
        if re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", probe):
            return True
        keywords = [
            "api_key",
            "api key",
            "token",
            "secret",
            "密码",
            "密钥",
            "账号",
            "配置",
            "参数",
        ]
        return any(keyword in probe for keyword in keywords)

    # ------------------------------------------------------------------
    #  保存与更新
    # ------------------------------------------------------------------
    def save_text_item(
        self,
        text: str,
        *,
        html_content: str = "",
        source_kind: str = "clipboard",
        source_item_id: str | None = None,
        created_at: int | None = None,
    ) -> dict[str, Any]:
        clean_text = text or ""
        normalized_text = _normalize_text(clean_text)
        item_hash = _sha256_text(clean_text)
        timestamp = created_at or _now_ts()
        existing = self.find_item_by_hash(item_hash, item_type="text")
        if existing:
            category_name = self.classify_text(clean_text, html_content, item_hash=item_hash)
            if existing.get("category_name") == "文本" and category_name != "文本":
                category = self.ensure_category(
                    category_name,
                    is_builtin=category_name in {name for name, _, _ in self.BUILTIN_CATEGORIES},
                )
                with self._lock:
                    self._conn.execute(
                        "UPDATE items SET category_id = ?, created_at = ?, updated_at = ? WHERE id = ?",
                        (category["id"], timestamp, timestamp, existing["id"]),
                    )
                    self._record_category_event(
                        item_id=existing["id"],
                        item_hash=item_hash,
                        from_category_id=existing.get("category_id"),
                        to_category_id=category["id"],
                        source="auto",
                        reason="重复文本自动重分类",
                        created_at=timestamp,
                    )
                    self._refresh_item_search_index(existing["id"], timestamp)
                    self._conn.commit()
                return self.get_item(existing["id"]) or {}
            return self._touch_existing_item(existing["id"], timestamp)

        category_name = self.classify_text(clean_text, html_content, item_hash=item_hash)
        category = self.ensure_category(category_name, is_builtin=category_name in {name for name, _, _ in self.BUILTIN_CATEGORIES})
        item_id = str(uuid.uuid4())
        preview = _short_preview(clean_text)
        metadata_json = json.dumps(
            {
                "source_item_id": source_item_id,
                "html_length": len(html_content or ""),
                "normalized_text": normalized_text,
            },
            ensure_ascii=False,
        )

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO items
                    (id, item_hash, item_type, source_kind, mime_type, category_id,
                     is_favorite, is_pinned, content_preview, metadata_json,
                     created_at, updated_at)
                VALUES (?, ?, 'text', ?, 'text/plain', ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    item_hash,
                    source_kind,
                    category["id"],
                    preview,
                    metadata_json,
                    timestamp,
                    timestamp,
                ),
            )
            self._conn.execute(
                """
                INSERT INTO item_text (item_id, text_content, html_content, normalized_text)
                VALUES (?, ?, ?, ?)
                """,
                (item_id, clean_text, html_content or "", normalized_text),
            )
            self._conn.execute(
                """
                INSERT INTO item_notes (item_id, note_text, updated_at)
                VALUES (?, '', ?)
                """,
                (item_id, timestamp),
            )
            self._write_search_index(
                item_id=item_id,
                search_text=self._compose_search_text(
                    item_type="text",
                    category_name=category["name"],
                    content=clean_text,
                    note_text="",
                    source_kind=source_kind,
                    analysis_text="",
                    html_content=html_content or "",
                ),
                updated_at=timestamp,
            )
            self._record_category_event(
                item_id=item_id,
                item_hash=item_hash,
                from_category_id=None,
                to_category_id=category["id"],
                source="auto",
                reason="文本自动分类",
                created_at=timestamp,
            )
            self._conn.commit()
        return self.get_item(item_id) or {}

    def save_image_item(
        self,
        image: QImage,
        *,
        source_kind: str = "clipboard",
        source_item_id: str | None = None,
        created_at: int | None = None,
    ) -> dict[str, Any]:
        if image.isNull():
            raise ValueError("图片为空，无法保存")

        timestamp = created_at or _now_ts()
        png_bytes = self._image_to_png_bytes(image)
        item_hash = _sha256_bytes(png_bytes)
        existing = self.find_item_by_hash(item_hash, item_type="image")
        if existing:
            return self._touch_existing_item(existing["id"], timestamp)

        width = image.width()
        height = image.height()
        category_override = self._resolve_category_from_override(item_hash)
        category_name = category_override["name"] if category_override else "图片"
        category = self.ensure_category(category_name, is_builtin=category_name in {name for name, _, _ in self.BUILTIN_CATEGORIES})
        item_id = str(uuid.uuid4())

        asset_path = self.assets_dir / f"{item_hash}.png"
        thumb_path = self.thumbs_dir / f"{item_hash}.png"
        if not asset_path.exists():
            image.save(str(asset_path), "PNG")
        self._write_thumbnail(image, thumb_path)
        file_size = asset_path.stat().st_size if asset_path.exists() else len(png_bytes)

        metadata_json = json.dumps(
            {
                "source_item_id": source_item_id,
                "thumbnail": str(thumb_path),
            },
            ensure_ascii=False,
        )
        preview = f"图片 {width}×{height}"

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO items
                    (id, item_hash, item_type, source_kind, mime_type, category_id,
                     is_favorite, is_pinned, content_preview, metadata_json,
                     created_at, updated_at)
                VALUES (?, ?, 'image', ?, 'image/png', ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    item_hash,
                    source_kind,
                    category["id"],
                    preview,
                    metadata_json,
                    timestamp,
                    timestamp,
                ),
            )
            self._conn.execute(
                """
                INSERT INTO item_assets
                    (item_id, asset_path, thumb_path, sha256, mime_type,
                     width, height, file_size, original_name, metadata_json)
                VALUES (?, ?, ?, ?, 'image/png', ?, ?, ?, '', ?)
                """,
                (
                    item_id,
                    str(asset_path),
                    str(thumb_path),
                    item_hash,
                    width,
                    height,
                    file_size,
                    metadata_json,
                ),
            )
            self._conn.execute(
                """
                INSERT INTO item_notes (item_id, note_text, updated_at)
                VALUES (?, '', ?)
                """,
                (item_id, timestamp),
            )
            self._write_search_index(
                item_id=item_id,
                search_text=self._compose_search_text(
                    item_type="image",
                    category_name=category["name"],
                    content=preview,
                    note_text="",
                    source_kind=source_kind,
                    analysis_text="",
                ),
                updated_at=timestamp,
            )
            self._record_category_event(
                item_id=item_id,
                item_hash=item_hash,
                from_category_id=None,
                to_category_id=category["id"],
                source="auto",
                reason="图片自动分类",
                created_at=timestamp,
            )
            self._conn.commit()
        return self.get_item(item_id) or {}

    def save_analysis_result(
        self,
        item_id: str,
        *,
        analysis_type: str,
        provider: str = "",
        requested_model: str = "",
        actual_model: str = "",
        tool_calls_supported: bool = False,
        status: str = "ok",
        error_text: str = "",
        duration_ms: int = 0,
        result_text: str = "",
        result_json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.get_item(item_id):
            raise KeyError(f"找不到条目：{item_id}")
        timestamp = _now_ts()
        normalized_result = dict(result_json or {})
        normalized_result.setdefault("requested_model", requested_model)
        normalized_result.setdefault("actual_model", actual_model)
        normalized_result.setdefault("tool_calls_supported", bool(tool_calls_supported))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO analysis_results
                    (item_id, analysis_type, provider, requested_model, actual_model,
                     tool_calls_supported, status, error_text, duration_ms,
                     model, result_text, result_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    analysis_type,
                    provider,
                    requested_model,
                    actual_model,
                    1 if tool_calls_supported else 0,
                    status,
                    error_text,
                    duration_ms,
                    actual_model or requested_model,
                    result_text,
                    json.dumps(normalized_result, ensure_ascii=False),
                    timestamp,
                ),
            )
            self._refresh_item_search_index(item_id, timestamp)
            self._conn.commit()
        return self.get_item(item_id) or {}

    def update_item_category(
        self,
        item_id: str,
        category_name: str,
        *,
        source: str = "user",
        reason: str = "用户手动改分类",
    ) -> dict[str, Any]:
        category = self.ensure_category(category_name)
        item = self.get_item(item_id)
        if not item:
            raise KeyError(f"找不到条目：{item_id}")
        now = _now_ts()
        with self._lock:
            self._conn.execute(
                "UPDATE items SET category_id = ?, updated_at = ? WHERE id = ?",
                (category["id"], now, item_id),
            )
            self._record_category_event(
                item_id=item_id,
                item_hash=item["item_hash"],
                from_category_id=item.get("category_id"),
                to_category_id=category["id"],
                source=source,
                reason=reason,
                created_at=now,
            )
            self._refresh_item_search_index(item_id, now)
            self._conn.commit()
        return self.get_item(item_id) or {}

    def update_item_note(self, item_id: str, note_text: str) -> dict[str, Any]:
        item = self.get_item(item_id)
        if not item:
            raise KeyError(f"找不到条目：{item_id}")
        clean_note = (note_text or "").strip()
        now = _now_ts()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO item_notes (item_id, note_text, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    note_text = excluded.note_text,
                    updated_at = excluded.updated_at
                """,
                (item_id, clean_note, now),
            )
            self._refresh_item_search_index(item_id, now)
            self._conn.commit()
        return self.get_item(item_id) or {}

    def set_item_favorite(self, item_id: str, enabled: bool) -> dict[str, Any]:
        return self._toggle_flag(item_id, "is_favorite", enabled)

    def set_item_pinned(self, item_id: str, enabled: bool) -> dict[str, Any]:
        return self._toggle_flag(item_id, "is_pinned", enabled)

    def _touch_existing_item(self, item_id: str, timestamp: int) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                "UPDATE items SET created_at = ?, updated_at = ? WHERE id = ?",
                (timestamp, timestamp, item_id),
            )
            self._conn.commit()
        return self.get_item(item_id) or {}

    def _toggle_flag(self, item_id: str, column: str, enabled: bool) -> dict[str, Any]:
        item = self.get_item(item_id)
        if not item:
            raise KeyError(f"找不到条目：{item_id}")
        now = _now_ts()
        value = 1 if enabled else 0
        with self._lock:
            self._conn.execute(
                f"UPDATE items SET {column} = ?, updated_at = ? WHERE id = ?",
                (value, now, item_id),
            )
            self._refresh_item_search_index(item_id, now)
            self._conn.commit()
        return self.get_item(item_id) or {}

    def delete_item(self, item_id: str) -> None:
        item = self.get_item(item_id)
        if not item:
            return
        asset = self._get_asset_row(item_id)
        with self._lock:
            self._conn.execute("DELETE FROM analysis_results WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM item_notes WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM item_text WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM item_assets WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM fts_items WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            self._conn.commit()
        if asset:
            self._safe_unlink(asset.get("asset_path"))
            self._safe_unlink(asset.get("thumb_path"))

    def clear_all_items(self) -> None:
        assets: list[dict[str, Any]]
        with self._lock:
            assets = [dict(row) for row in self._conn.execute("SELECT asset_path, thumb_path FROM item_assets").fetchall()]
            self._conn.execute("DELETE FROM analysis_results")
            self._conn.execute("DELETE FROM item_notes")
            self._conn.execute("DELETE FROM item_text")
            self._conn.execute("DELETE FROM item_assets")
            self._conn.execute("DELETE FROM fts_items")
            self._conn.execute("DELETE FROM items")
            self._conn.commit()
        for asset in assets:
            self._safe_unlink(asset.get("asset_path"))
            self._safe_unlink(asset.get("thumb_path"))

    def data_summary(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT 'total' AS name, COUNT(*) AS value FROM items
                UNION ALL SELECT 'text', COUNT(*) FROM items WHERE item_type = 'text'
                UNION ALL SELECT 'image', COUNT(*) FROM items WHERE item_type = 'image'
                UNION ALL SELECT 'favorite', COUNT(*) FROM items WHERE is_favorite = 1
                UNION ALL SELECT 'pinned', COUNT(*) FROM items WHERE is_pinned = 1
                UNION ALL SELECT 'analyzed', COUNT(DISTINCT item_id) FROM analysis_results WHERE status = 'ok'
                """
            ).fetchall()
        counts = {row["name"]: int(row["value"]) for row in rows}
        return {
            **counts,
            "db_path": str(self.db_path),
            "assets_dir": str(self.assets_dir),
            "thumbs_dir": str(self.thumbs_dir),
            "db_size": self._path_size(self.db_path),
            "assets_size": self._directory_size(self.assets_dir),
            "thumbs_size": self._directory_size(self.thumbs_dir),
        }

    def clear_items_by_scope(self, scope: str, *, older_than_days: int = 30) -> int:
        where = ""
        params: list[Any] = []
        if scope == "non_favorite":
            where = "WHERE is_favorite = 0 AND is_pinned = 0"
        elif scope == "old":
            where = "WHERE created_at < ? AND is_favorite = 0 AND is_pinned = 0"
            params.append(_now_ts() - max(1, int(older_than_days)) * 86400)
        elif scope == "images":
            where = "WHERE item_type = 'image' AND is_favorite = 0 AND is_pinned = 0"
        else:
            raise ValueError(f"未知清理范围：{scope}")

        with self._lock:
            rows = self._conn.execute(f"SELECT id FROM items {where}", params).fetchall()
        item_ids = [row["id"] for row in rows]
        for item_id in item_ids:
            self.delete_item(item_id)
        return len(item_ids)

    def prune_history(self, *, days=0, limit=0) -> list[str]:
        if days <= 0 and limit <= 0:
            return []
        cutoff = _now_ts() - days * 86400 if days > 0 else None
        with self._lock:
            with self._conn:
                self._conn.execute('BEGIN IMMEDIATE')
                rows = self._conn.execute('''
                    SELECT i.id, i.item_hash, a.sha256, a.asset_path, a.thumb_path
                    FROM items i LEFT JOIN item_assets a ON a.item_id=i.id
                    WHERE i.is_favorite=0 AND i.is_pinned=0 AND i.item_type IN ('text','image')
                    AND (? IS NULL OR i.created_at < ?)
                    ORDER BY i.created_at DESC, i.id DESC LIMIT 100 OFFSET ?
                ''', (cutoff, cutoff, max(0, limit))).fetchall()
                ids = [row['id'] for row in rows]
                self._conn.executemany('DELETE FROM items WHERE id=?', ((key,) for key in ids))
            for row in rows:
                if not row['asset_path'] or row['sha256'] != row['item_hash']:
                    continue
                for field, folder in (('asset_path', self.assets_dir), ('thumb_path', self.thumbs_dir)):
                    path = Path(row[field] or '')
                    if path.parent == folder and path.name == f"{row['item_hash']}.png":
                        self._safe_unlink(str(path))
            return ids

    def create_backup(self, output_path: Path) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path = target.parent / f"{target.stem}.snapshot.db"
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            with self._lock:
                snapshot = sqlite3.connect(snapshot_path)
                try:
                    self._conn.backup(snapshot)
                finally:
                    snapshot.close()
            archive.write(snapshot_path, arcname=self.db_path.name)
            for folder, arc_prefix in ((self.assets_dir, "assets"), (self.thumbs_dir, "thumbs")):
                if not folder.exists():
                    continue
                for path in folder.rglob("*"):
                    if path.is_file():
                        archive.write(path, arcname=str(Path(arc_prefix) / path.relative_to(folder)))
        self._safe_unlink(str(snapshot_path))
        return target

    # ------------------------------------------------------------------
    #  查询
    # ------------------------------------------------------------------
    def restore_legacy_text(self, source: Path) -> int:
        from core.legacy_text import restore

        if not source.is_file() or source.samefile(self.db_path):
            return 0
        with self._lock:
            return restore(self._conn, source)

    def list_recent_summaries(
        self, limit: int, *, category_id: int | None = None
    ) -> list[dict[str, Any]]:
        category_filter = "WHERE i.category_id = ?" if category_id is not None else ""
        params = (limit, category_id) if category_id is not None else (limit,)
        with self._lock:
            rows = self._conn.execute(
                f"""
                WITH recent AS MATERIALIZED (
                    SELECT id FROM items ORDER BY created_at DESC, id DESC LIMIT ?
                )
                SELECT i.id, i.item_type AS type, i.category_id, c.name AS category_name,
                       i.created_at AS timestamp, i.is_pinned, i.is_favorite,
                       i.content_preview AS content, a.thumb_path, a.width, a.height
                FROM recent
                CROSS JOIN items i ON i.id = recent.id
                LEFT JOIN categories c ON c.id = i.category_id
                LEFT JOIN item_assets a ON a.item_id = i.id
                {category_filter}
                ORDER BY i.is_pinned DESC, i.is_favorite DESC, i.created_at DESC, i.id DESC
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def list_items(
        self,
        *,
        query: str = "",
        category_id: int | None = None,
        item_type: str | None = None,
        favorite_only: bool = False,
        pinned_only: bool = False,
        common_only: bool = False,
        limit: int = 500,
        offset: int = 0,
        load_images: bool = True,
    ) -> list[dict[str, Any]]:
        query = (query or "").strip()
        params: list[Any] = []
        where = ["1 = 1"]
        if category_id is not None:
            where.append("i.category_id = ?")
            params.append(category_id)
        if item_type and item_type != "all":
            where.append("i.item_type = ?")
            params.append(item_type)
        if favorite_only:
            where.append("i.is_favorite = 1")
        if pinned_only:
            where.append("i.is_pinned = 1")
        if common_only:
            where.append("(i.is_favorite = 1 OR i.is_pinned = 1)")
        if query:
            like = f'%{query}%'
            order = 'i.is_pinned DESC, i.is_favorite DESC, i.created_at DESC, i.id DESC'
            filters = ' AND '.join(where)
            with self._lock:
                recent = []
                if 0 < limit <= 128 and 0 <= offset <= 128 - limit:
                    recent = self._conn.execute(f'''
                        WITH recent AS MATERIALIZED (
                            SELECT i.id FROM items i WHERE {filters} ORDER BY {order} LIMIT 128
                        )
                        SELECT r.id FROM recent r CROSS JOIN fts_items f ON f.item_id=r.id
                        WHERE f.search_text LIKE ? LIMIT ?
                    ''', (*params, like, limit + offset)).fetchall()
                if recent and len(recent) == limit + offset:
                    where.append('''(f.search_text LIKE ? OR i.content_preview LIKE ?
                        OR t.text_content LIKE ? OR n.note_text LIKE ? OR c.name LIKE ?)''')
                    params.extend([like] * 5)
                else:
                    matches = self._conn.execute(f'''
                        SELECT i.id FROM items i WHERE {filters} AND i.id IN (
                            SELECT item_id FROM fts_items WHERE search_text LIKE ?
                            UNION ALL SELECT id FROM items WHERE content_preview LIKE ?
                            UNION ALL SELECT item_id FROM item_text WHERE text_content LIKE ?
                            UNION ALL SELECT item_id FROM item_notes WHERE note_text LIKE ?
                            UNION ALL SELECT id FROM items WHERE category_id IN
                                (SELECT id FROM categories WHERE name LIKE ?)
                        ) ORDER BY {order} LIMIT ? OFFSET ?
                    ''', (*params, *((like,) * 5), limit, offset)).fetchall()
                    if not matches:
                        return []
                    where = ['i.id IN (SELECT value FROM json_each(?))']
                    params = [json.dumps([row[0] for row in matches])]
                    offset = 0

        sql = f"""
            SELECT
                i.id,
                i.item_hash,
                i.item_type,
                i.source_kind,
                i.mime_type,
                i.category_id,
                i.is_favorite,
                i.is_pinned,
                i.content_preview,
                i.metadata_json,
                i.created_at,
                i.updated_at,
                c.name AS category_name,
                c.color AS category_color,
                n.note_text,
                n.updated_at AS note_updated_at,
                t.text_content,
                t.html_content,
                t.normalized_text,
                a.asset_path,
                a.thumb_path,
                a.sha256 AS asset_hash,
                a.width,
                a.height,
                a.file_size,
                a.original_name,
                a.metadata_json AS asset_metadata_json,
                ar.analysis_type AS analysis_type,
                ar.provider AS analysis_provider,
                ar.requested_model AS analysis_requested_model,
                ar.actual_model AS analysis_actual_model,
                ar.tool_calls_supported AS analysis_tool_calls_supported,
                ar.status AS analysis_status,
                ar.error_text AS analysis_error_text,
                ar.duration_ms AS analysis_duration_ms,
                ar.result_text AS analysis_result_text,
                ar.result_json AS analysis_result_json,
                ar.created_at AS analysis_created_at,
                f.search_text
            FROM items i
            LEFT JOIN categories c ON c.id = i.category_id
            LEFT JOIN item_notes n ON n.item_id = i.id
            LEFT JOIN item_text t ON t.item_id = i.id
            LEFT JOIN item_assets a ON a.item_id = i.id
            LEFT JOIN analysis_results ar ON ar.id = (
                SELECT id
                FROM analysis_results
                WHERE item_id = i.id
                ORDER BY created_at DESC, id DESC
                LIMIT 1
            )
            LEFT JOIN fts_items f ON f.item_id = i.id
            WHERE {" AND ".join(where)}
            ORDER BY i.is_pinned DESC, i.is_favorite DESC, i.created_at DESC, i.id DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_item(dict(row), load_images=load_images) for row in rows]

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    i.id,
                    i.item_hash,
                    i.item_type,
                    i.source_kind,
                    i.mime_type,
                    i.category_id,
                    i.is_favorite,
                    i.is_pinned,
                    i.content_preview,
                    i.metadata_json,
                    i.created_at,
                    i.updated_at,
                    c.name AS category_name,
                    c.color AS category_color,
                    n.note_text,
                    n.updated_at AS note_updated_at,
                    t.text_content,
                    t.html_content,
                    t.normalized_text,
                    a.asset_path,
                    a.thumb_path,
                    a.sha256 AS asset_hash,
                    a.width,
                    a.height,
                    a.file_size,
                    a.original_name,
                    a.metadata_json AS asset_metadata_json,
                    ar.analysis_type AS analysis_type,
                    ar.provider AS analysis_provider,
                    ar.requested_model AS analysis_requested_model,
                    ar.actual_model AS analysis_actual_model,
                    ar.tool_calls_supported AS analysis_tool_calls_supported,
                    ar.status AS analysis_status,
                    ar.error_text AS analysis_error_text,
                    ar.duration_ms AS analysis_duration_ms,
                    ar.result_text AS analysis_result_text,
                    ar.result_json AS analysis_result_json,
                    ar.created_at AS analysis_created_at,
                    f.search_text
                FROM items i
                LEFT JOIN categories c ON c.id = i.category_id
                LEFT JOIN item_notes n ON n.item_id = i.id
                LEFT JOIN item_text t ON t.item_id = i.id
                LEFT JOIN item_assets a ON a.item_id = i.id
                LEFT JOIN analysis_results ar ON ar.id = (
                    SELECT id
                    FROM analysis_results
                    WHERE item_id = i.id
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                )
                LEFT JOIN fts_items f ON f.item_id = i.id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
        return self._row_to_item(dict(row)) if row else None

    def get_recent_items(self, limit: int = 500) -> list[dict[str, Any]]:
        return self.list_items(limit=limit)

    # ------------------------------------------------------------------
    #  内部辅助
    # ------------------------------------------------------------------
    def _row_to_item(self, row: dict[str, Any], *, load_images: bool = True) -> dict[str, Any]:
        metadata = self._load_json(row.get("metadata_json"))
        asset_metadata = self._load_json(row.get("asset_metadata_json"))
        analysis_json = self._load_json(row.get("analysis_result_json"))
        item: dict[str, Any] = {
            "id": row["id"],
            "signature": row["item_hash"],
            "item_hash": row["item_hash"],
            "type": row["item_type"],
            "source_kind": row["source_kind"],
            "mime_type": row.get("mime_type", ""),
            "category_id": row.get("category_id"),
            "category_name": row.get("category_name") or "未分类",
            "category_color": row.get("category_color") or "",
            "is_favorite": bool(row.get("is_favorite", 0)),
            "is_pinned": bool(row.get("is_pinned", 0)),
            "content": row.get("text_content") or row.get("content_preview") or "",
            "content_preview": row.get("content_preview") or "",
            "text_content": row.get("text_content") or "",
            "html_content": row.get("html_content") or "",
            "normalized_text": row.get("normalized_text") or "",
            "asset_path": row.get("asset_path") or "",
            "thumb_path": row.get("thumb_path") or "",
            "asset_hash": row.get("asset_hash") or "",
            "width": row.get("width"),
            "height": row.get("height"),
            "file_size": row.get("file_size"),
            "original_name": row.get("original_name") or "",
            "note": row.get("note_text") or "",
            "note_updated_at": row.get("note_updated_at"),
            "created_at": row["created_at"],
            "timestamp": row["created_at"],
            "updated_at": row["updated_at"],
            "search_text": row.get("search_text") or "",
            "metadata": metadata,
            "asset_metadata": asset_metadata,
            "analysis_type": row.get("analysis_type") or "",
            "analysis_provider": row.get("analysis_provider") or "",
            "analysis_requested_model": row.get("analysis_requested_model") or "",
            "analysis_actual_model": row.get("analysis_actual_model") or "",
            "analysis_tool_calls_supported": bool(row.get("analysis_tool_calls_supported", 0)),
            "analysis_status": row.get("analysis_status") or "",
            "analysis_error_text": row.get("analysis_error_text") or "",
            "analysis_duration_ms": row.get("analysis_duration_ms") or 0,
            "analysis_result_text": row.get("analysis_result_text") or "",
            "analysis_created_at": row.get("analysis_created_at"),
            "analysis_json": analysis_json,
            "analysis_title": analysis_json.get("title", ""),
            "analysis_summary": analysis_json.get("summary", ""),
            "analysis_tags": analysis_json.get("tags", []),
            "analysis_suggested_category": analysis_json.get("suggested_category", ""),
            "analysis_content_kind": analysis_json.get("content_kind", ""),
            "analysis_importance": analysis_json.get("importance", ""),
            "analysis_next_action": analysis_json.get("next_action", ""),
            "analysis_note_suggestion": analysis_json.get("note_suggestion", ""),
            "analysis_should_favorite": bool(analysis_json.get("should_favorite", False)),
            "analysis_should_pin": bool(analysis_json.get("should_pin", False)),
        }
        item["image"] = None
        item["thumb_image"] = None
        if item["type"] == "image":
            if load_images:
                item["thumb_image"] = self._load_qimage(item["thumb_path"])
                item["image"] = self._load_qimage(item["asset_path"])
                if item["image"].isNull():
                    item["image"] = item["thumb_image"]
            item["content"] = item["content_preview"] or f"图片 {item.get('width') or 0}×{item.get('height') or 0}"
        return item

    def _load_qimage(self, path: str | None) -> QImage:
        if not path:
            return QImage()
        path_obj = Path(path)
        if not path_obj.exists():
            return QImage()
        return QImage(str(path_obj))

    def _load_json(self, raw: str | None) -> dict[str, Any]:
        if not raw:
            return {}
        try:
            loaded = json.loads(raw)
            return loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _record_category_event(
        self,
        *,
        item_id: str | None,
        item_hash: str,
        from_category_id: int | None,
        to_category_id: int,
        source: str,
        reason: str,
        created_at: int,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO item_category_events
                (item_id, item_hash, from_category_id, to_category_id, source, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, item_hash, from_category_id, to_category_id, source, reason, created_at),
        )

    def _compose_search_text(
        self,
        *,
        item_type: str,
        category_name: str,
        content: str,
        note_text: str,
        source_kind: str,
        analysis_text: str,
        html_content: str = "",
    ) -> str:
        parts = [
            item_type,
            category_name,
            source_kind,
            content,
            note_text,
            analysis_text,
            html_content,
        ]
        return "\n".join(part for part in parts if part)

    def _write_search_index(self, *, item_id: str, search_text: str, updated_at: int) -> None:
        self._conn.execute(
            """
            INSERT INTO fts_items (item_id, search_text, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                search_text = excluded.search_text,
                updated_at = excluded.updated_at
            """,
            (item_id, search_text, updated_at),
        )

    def save_ocr(self, item_id: str, image_hash: str, result, translation: str = '') -> bool:
        from dataclasses import asdict

        if not result.text.strip():
            return False
        lines = json.dumps([asdict(line) for line in result.lines], ensure_ascii=False)
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO image_ocr(item_id, image_hash, lines_json, recognized_text, translation)
                SELECT id, item_hash, ?, ?, ? FROM items
                WHERE id = ? AND item_type = 'image' AND item_hash = ?
                ON CONFLICT(item_id) DO UPDATE SET
                    image_hash = excluded.image_hash, lines_json = excluded.lines_json,
                    recognized_text = excluded.recognized_text,
                    translation = CASE WHEN excluded.translation = '' AND
                        image_ocr.recognized_text = excluded.recognized_text
                        THEN image_ocr.translation ELSE excluded.translation END
                """,
                (lines, result.text, translation, item_id, image_hash),
            )
            if not cursor.rowcount:
                return False
            self._refresh_item_search_index(item_id, _now_ts())
            return True

    def get_ocr(self, item_id: str):
        from core.local_ocr import Recognition, TextLine

        with self._lock:
            row = self._conn.execute(
                'SELECT lines_json, translation FROM image_ocr WHERE item_id = ?', (item_id,)
            ).fetchone()
        if row is None:
            return None
        return Recognition(tuple(TextLine(**line) for line in json.loads(row[0]))), row[1]

    def _refresh_item_search_index(self, item_id: str, updated_at: int) -> None:
        item = self.get_item(item_id)
        if not item:
            return
        analysis_text = self._collect_analysis_text(item_id)
        search_text = self._compose_search_text(
            item_type=item["type"],
            category_name=item["category_name"],
            content=item.get("text_content") or item.get("content") or "",
            note_text=item.get("note") or "",
            source_kind=item.get("source_kind") or "",
            analysis_text=analysis_text,
            html_content=item.get("html_content") or "",
        )
        if item['type'] == 'image':
            ocr = self._conn.execute(
                'SELECT recognized_text, translation FROM image_ocr WHERE item_id = ? AND image_hash = ?',
                (item_id, item['item_hash']),
            ).fetchone()
            if ocr:
                search_text = '\n'.join((search_text, *ocr))
        self._write_search_index(item_id=item_id, search_text=search_text, updated_at=updated_at)

    def _collect_analysis_text(self, item_id: str) -> str:
        rows = self._conn.execute(
            """
            SELECT result_text, result_json, status, error_text, requested_model, actual_model
            FROM analysis_results
            WHERE item_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (item_id,),
        ).fetchall()
        parts: list[str] = []
        for row in rows:
            if row["result_text"]:
                parts.append(row["result_text"])
            payload = self._load_json(row["result_json"])
            json_parts = [
                payload.get("title", ""),
                payload.get("summary", ""),
                payload.get("suggested_category", ""),
                payload.get("content_kind", ""),
                payload.get("importance", ""),
                payload.get("note_suggestion", ""),
                payload.get("next_action", ""),
                payload.get("entity_summary", ""),
                " ".join(payload.get("tags", []) or []),
                " ".join(payload.get("searchable_keywords", []) or []),
                " ".join(payload.get("key_points", []) or []),
            ]
            parts.extend(str(part) for part in json_parts if part)
            parts.extend(
                str(part)
                for part in [
                    row["status"],
                    row["error_text"],
                    row["requested_model"],
                    row["actual_model"],
                ]
                if part
            )
        return "\n".join(parts)

    def _get_asset_row(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT asset_path, thumb_path FROM item_assets WHERE item_id = ?",
                (item_id,),
            ).fetchone()
        return dict(row) if row else None

    def _safe_unlink(self, path: str | None) -> None:
        if not path:
            return
        try:
            target = Path(path)
            if target.exists():
                target.unlink()
        except OSError:
            pass

    def _path_size(self, path: Path) -> int:
        try:
            return path.stat().st_size if path.exists() else 0
        except OSError:
            return 0

    def _directory_size(self, path: Path) -> int:
        if not path.exists():
            return 0
        total = 0
        for child in path.rglob("*"):
            try:
                if child.is_file():
                    total += child.stat().st_size
            except OSError:
                continue
        return total

    def _image_to_png_bytes(self, image: QImage) -> bytes:
        qbuffer = None
        try:
            from PyQt6.QtCore import QBuffer, QByteArray, QIODevice

            data = QByteArray()
            qbuffer = QBuffer(data)
            qbuffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(qbuffer, "PNG")
            return bytes(data)
        finally:
            if qbuffer is not None and qbuffer.isOpen():
                qbuffer.close()

    def _write_thumbnail(self, image: QImage, thumb_path: Path, max_size: int = 360) -> None:
        if image.isNull():
            return
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        scaled = image.scaled(
            max_size,
            max_size,
            aspectRatioMode=Qt.AspectRatioMode.KeepAspectRatio,
            transformMode=Qt.TransformationMode.SmoothTransformation,
        )
        scaled.save(str(thumb_path), "PNG")
