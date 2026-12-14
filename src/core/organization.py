from __future__ import annotations

from dataclasses import dataclass, field
from queue import SimpleQueue
from threading import Event, Thread
from time import monotonic, perf_counter
from typing import Any

from core.app_settings import AppSettings
from core.clipboard_store import ClipboardStore
from core.memory_analysis import MemoryAnalysisResult


PENDING_LIMIT = 20
JOB_TTL_SECONDS = 600
OPTIONS = {"auto_category": False, "suggest_favorite": True, "auto_favorite": False}


def organization_options() -> dict[str, bool]:
    settings = AppSettings.settings()
    return {name: settings.value(f"organization/{name}", default, type=bool)
            for name, default in OPTIONS.items()}


def mark_item(store: ClipboardStore, item: dict[str, Any], flag: str) -> None:
    item.setdefault("metadata", {})[flag] = True
    if isinstance(store, ClipboardStore):
        with store._lock, store._conn:
            store._conn.execute(
                "UPDATE items SET metadata_json = json_set(metadata_json, ?, json('true')) WHERE id = ?",
                (f"$.{flag}", item["id"]),
            )


def history_candidates(store: ClipboardStore) -> list[str]:
    with store._lock:
        rows = store._conn.execute(
            """
            SELECT i.id FROM items i
            WHERE i.item_type = 'text' AND i.source_kind <> 'voice_temporary'
              AND COALESCE(json_extract(i.metadata_json, '$.excluded'), 0) = 0
              AND NOT EXISTS (
                SELECT 1 FROM analysis_results a WHERE a.item_id = i.id AND a.analysis_type = 'memory_text'
              )
            ORDER BY i.created_at DESC, i.id DESC LIMIT ?
            """,
            (2 * PENDING_LIMIT + 1,),
        ).fetchall()
    return [row["id"] for row in rows]


@dataclass
class OrganizationChange:
    item_id: str
    original_category: str = ""
    applied_category: str = ""
    auto_favorited: bool = False


@dataclass(eq=False)
class OrganizationJob:
    item_id: str
    signature: str
    force: bool
    expires_at: float = field(default_factory=lambda: monotonic() + JOB_TTL_SECONDS)
    cancelled: Event = field(default_factory=Event)

    def expired(self) -> bool:
        return self.cancelled.is_set() or monotonic() >= self.expires_at


class OrganizationQueue:
    def __init__(self, analyze, deliver):
        self.paused = False
        self.closed = False
        self.pending: dict[str, OrganizationJob] = {}
        self.failed: dict[str, None] = {}
        self.running: OrganizationJob | None = None
        self._analyze = analyze
        self._deliver = deliver
        self._work = SimpleQueue()
        self._worker = None

    def enqueue(self, job: OrganizationJob) -> bool:
        if self.closed or len(self.pending) >= PENDING_LIMIT or job.item_id in self.pending:
            return False
        if self.running and self.running.item_id == job.item_id:
            return False
        self.pending[job.item_id] = job
        self.failed.pop(job.item_id, None)
        return True

    def start(self, job: OrganizationJob, item: dict[str, Any]) -> None:
        self.running = job
        if self._worker is None:
            self._worker = Thread(target=self._run, name="ClipboardOrganization", daemon=True)
            self._worker.start()
        self._work.put((job, item))

    def invalidate(self, item_id: str | None = None) -> None:
        if self.running and (item_id is None or self.running.item_id == item_id):
            self.running.cancelled.set()
        if item_id is None:
            self.pending.clear()
            self.failed.clear()
        else:
            self.pending.pop(item_id, None)
            self.failed.pop(item_id, None)

    def remember_failure(self, item_id: str) -> None:
        if len(self.failed) >= PENDING_LIMIT:
            self.failed.pop(next(iter(self.failed)))
        self.failed[item_id] = None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.invalidate()
        if self._worker is not None:
            self._work.put(None)

    def _run(self) -> None:
        while (entry := self._work.get()) is not None:
            job, item = entry
            result = None
            if not job.expired():
                started = perf_counter()
                try:
                    result = self._analyze(item)
                    if not isinstance(result, MemoryAnalysisResult):
                        raise ValueError("invalid analysis result")
                except Exception:
                    result = MemoryAnalysisResult(
                        job.item_id, "", "", "", False, "error", "整理请求执行失败", 0, "", {},
                    )
                result.duration_ms = max(result.duration_ms, int((perf_counter() - started) * 1000))
            try:
                self._deliver((job, result))
            except RuntimeError:
                return
