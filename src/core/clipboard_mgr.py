from __future__ import annotations

import hashlib
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QObject, QBuffer, QByteArray, QIODevice, QTimer, pyqtSignal
from PyQt6.QtGui import QImage

from core.app_settings import AppSettings
from core.capture_policy import CLOUD_FORMAT, HISTORY_FORMAT, MONITOR_EXCLUSION_FORMAT, CapturePolicy
from core.clipboard_store import ClipboardStore
from core.memory_analysis import MemoryAnalysisClient, MemoryAnalysisResult
from core.organization import (
    PENDING_LIMIT, OrganizationChange, OrganizationJob, OrganizationQueue, history_candidates,
    mark_item, organization_options,
)


class ClipboardManager(QObject):
    """剪贴板事件协调层，负责把 Qt 剪贴板事件写入持久化 Store。"""

    analysis_ready = pyqtSignal(object)
    organization_changed = pyqtSignal()
    CLIPBOARD_POLL_INTERVAL_MS = 500
    DEFERRED_CAPTURE_DELAYS_MS = (80, 250, 750)

    def __init__(
        self,
        q_clipboard,
        store: ClipboardStore | None = None,
        analysis_client: MemoryAnalysisClient | None = None,
        clipboard_sequence_provider: Callable[[], int | None] | None = None,
        enable_native_polling: bool | None = None,
    ):
        super().__init__()
        self.q_clip = q_clipboard
        self.store = store or ClipboardStore()
        self.analysis_client = analysis_client or MemoryAnalysisClient()
        self._callback = None
        self._capture_suspended = 0
        self._capture_paused = False
        self._capture_policy = CapturePolicy()
        self._capture_generation = 0
        self._ignored_clipboard_sequence: int | None = None
        self._local_only_clipboard_sequence: int | None = None
        self._last_signature = None
        self._organization = OrganizationQueue(self.analysis_client.analyze_text_item, self.analysis_ready.emit)
        self._organization_changes: dict[str, OrganizationChange] = {}
        self._latest_organization_id = ""
        self._clipboard_sequence_provider = (
            clipboard_sequence_provider or self._default_clipboard_sequence_provider
        )
        self._last_clipboard_sequence = self._read_clipboard_sequence()
        self._poll_timer: QTimer | None = None

        self.q_clip.dataChanged.connect(self._on_clipboard_changed)
        self.analysis_ready.connect(self._apply_analysis_result)
        self._start_native_polling(enable_native_polling)

    def set_callback(self, callback):
        """注册 UI 回调，用于通知新增、清空、更新、删除等事件。"""
        self._callback = callback

    def set_capture_paused(self, paused: bool) -> None:
        if self._capture_paused == paused:
            return
        self._capture_paused = paused
        self._ignore_current_clipboard()

    def set_excluded_processes(self, processes: list[str]) -> None:
        self._capture_policy = CapturePolicy(processes)

    def capture_current_clipboard(self) -> object | None:
        """启动时主动读取一次系统当前剪贴板，补齐启动前已复制的内容。"""
        self._sync_clipboard_sequence()
        item = self._capture_clipboard_snapshot()
        self._schedule_deferred_capture()
        return item

    def get_history(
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
    ) -> list[dict[str, Any]]:
        return self.store.list_items(
            query=query,
            category_id=category_id,
            item_type=item_type,
            favorite_only=favorite_only,
            pinned_only=pinned_only,
            common_only=common_only,
            limit=limit,
            offset=offset,
        )

    def list_categories(self) -> list[dict[str, Any]]:
        return self.store.list_categories()

    @contextmanager
    def suspend_capture(self):
        sequence = self._read_clipboard_sequence()
        self._capture_generation += 1
        self._capture_suspended += 1
        try:
            yield
        finally:
            self._capture_suspended -= 1
            current = self._read_clipboard_sequence()
            if current is not None and current != sequence:
                self._last_clipboard_sequence = current
                self._ignored_clipboard_sequence = current

    def copy_item_to_clipboard(self, item: dict[str, Any]) -> None:
        self._last_signature = item.get("signature")
        with self.suspend_capture():
            if item["type"] == "image":
                image = item.get("image") or QImage(item.get("asset_path", ""))
                if not image.isNull():
                    self.q_clip.setImage(image)
            else:
                self.q_clip.setText(item.get("text_content") or item.get("content") or "")
        self._sync_clipboard_sequence()

    def add_ai_result(self, text: str, source_item_id: str | None = None):
        if not text or not text.strip():
            return None
        item = self.store.save_text_item(
            text,
            source_kind="ai_result",
            source_item_id=source_item_id,
        )
        self._last_signature = item.get("signature")
        self._notify("add", item)
        self._maybe_schedule_analysis(item, force=False)
        return item

    def request_item_analysis(self, item_id: str, force: bool = False) -> bool:
        item = self.store.get_item(item_id)
        if not item or item.get("type") != "text":
            return False
        return self._maybe_schedule_analysis(item, force=force)

    def update_item_category(self, item_id: str, category_name: str):
        item = self.store.update_item_category(item_id, category_name)
        self._notify("update", item)
        return item

    def update_item_note(self, item_id: str, note_text: str):
        item = self.store.update_item_note(item_id, note_text)
        self._notify("update", item)
        return item

    def set_item_favorite(self, item_id: str, enabled: bool):
        item = self.store.set_item_favorite(item_id, enabled)
        mark_item(self.store, item, "organization_manual_favorite")
        self._notify("update", item)
        return item

    def set_item_pinned(self, item_id: str, enabled: bool):
        item = self.store.set_item_pinned(item_id, enabled)
        self._notify("update", item)
        return item

    def delete_item(self, item_id: str) -> None:
        self._organization.invalidate(item_id)
        self.store.delete_item(item_id)
        self.organization_changed.emit()
        self._notify("delete", {"id": item_id})

    def clear_history(self) -> None:
        self._organization.invalidate()
        self.organization_changed.emit()
        self.store.clear_all_items()
        self._last_signature = None
        self._notify("clear")

    def data_summary(self) -> dict[str, Any]:
        return self.store.data_summary()

    def clear_items_by_scope(self, scope: str, *, older_than_days: int = 30) -> int:
        self._organization.invalidate()
        self.organization_changed.emit()
        deleted = self.store.clear_items_by_scope(scope, older_than_days=older_than_days)
        self._last_signature = None
        self._notify("clear")
        return deleted

    def start_retention(self, settings):
        import sqlite3
        from core.retention import POLICIES, current_policy

        timer = QTimer(self)

        def cleanup():
            if self._organization.closed:
                timer.stop()
                return
            timer.setInterval(15 * 60 * 1000)
            policy = POLICIES[current_policy(settings)][1]
            if not policy:
                return
            try:
                removed = self.store.prune_history(**policy)
            except (sqlite3.Error, OSError):
                self._set_status_message('历史清理未完成，稍后自动重试。')
                return
            if removed:
                for key in removed:
                    self._organization.invalidate(key)
                self._last_signature = None
                self.organization_changed.emit()
                self._notify('delete', {'id': removed[0]})
                self._set_status_message(f'按保留设置清理了 {len(removed)} 条历史。')
                if len(removed) == 100:
                    timer.setInterval(500)

        timer.timeout.connect(cleanup)
        timer.start(15000)
        return timer

    def create_data_backup(self, output_path: Path) -> Path:
        return self.store.create_backup(output_path)

    def close(self) -> None:
        if self._organization.closed:
            return
        self._organization.close()
        self._capture_generation += 1
        if self._poll_timer is not None:
            self._poll_timer.stop()
        self.store.close()

    def _on_clipboard_changed(self) -> None:
        """Qt 剪贴板发生变化时自动入库。"""
        self._sync_clipboard_sequence()
        self._capture_clipboard_snapshot()
        self._schedule_deferred_capture()

    def _start_native_polling(self, enable_native_polling: bool | None) -> None:
        should_poll = enable_native_polling
        if should_poll is None:
            should_poll = sys.platform == "win32"
        if not should_poll or self._last_clipboard_sequence is None:
            return

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self.CLIPBOARD_POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._poll_clipboard_sequence)
        self._poll_timer.start()

    def _poll_clipboard_sequence(self) -> None:
        current = self._read_clipboard_sequence()
        if current is None:
            return

        if self._last_clipboard_sequence is None:
            self._last_clipboard_sequence = current
            return

        if current == self._last_clipboard_sequence:
            return

        self._last_clipboard_sequence = current
        self._capture_clipboard_snapshot()
        self._schedule_deferred_capture()

    def _ignore_current_clipboard(self) -> None:
        self._capture_generation += 1
        current = self._read_clipboard_sequence()
        if current is not None:
            self._last_clipboard_sequence = current
            self._ignored_clipboard_sequence = current

    def _sync_clipboard_sequence(self) -> None:
        current = self._read_clipboard_sequence()
        if current is not None:
            self._last_clipboard_sequence = current

    def _read_clipboard_sequence(self) -> int | None:
        try:
            value = self._clipboard_sequence_provider()
        except (AttributeError, OSError, RuntimeError, ValueError):
            return None
        return int(value) if value is not None else None

    @staticmethod
    def _default_clipboard_sequence_provider() -> int | None:
        if sys.platform != "win32":
            return None

        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.GetClipboardSequenceNumber.restype = ctypes.c_uint
            return int(user32.GetClipboardSequenceNumber()) or None
        except (AttributeError, OSError, RuntimeError, ValueError):
            return None

    @staticmethod
    def _default_clipboard_owner_provider() -> str | None:
        if sys.platform != "win32":
            return None

        try:
            import ctypes
            from ctypes import wintypes

            user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
            user32.GetClipboardOwner.restype = wintypes.HWND
            user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.QueryFullProcessImageNameW.argtypes = (
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
            )
            kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            kernel32.CloseHandle.restype = wintypes.BOOL

            hwnd = user32.GetClipboardOwner()
            pid = wintypes.DWORD()
            if not hwnd or not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
                return None
            process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not process:
                return None
            try:
                size = wintypes.DWORD(32768)
                path = ctypes.create_unicode_buffer(size.value)
                if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                    return Path(path.value).name
            finally:
                kernel32.CloseHandle(process)
        except (AttributeError, OSError, RuntimeError, ValueError):
            return None
        return None

    @staticmethod
    def _clipboard_policy_formats(mime_data) -> dict[str, bytes]:
        names = set(mime_data.formats())
        formats = {}
        for name in (MONITOR_EXCLUSION_FORMAT, HISTORY_FORMAT, CLOUD_FORMAT):
            qt_name = f'application/x-qt-windows-mime;value="{name}"'
            mime_name = qt_name if qt_name in names else name
            if mime_name in names:
                formats[name] = b"" if name == MONITOR_EXCLUSION_FORMAT else bytes(mime_data.data(mime_name))
        return formats

    def _schedule_deferred_capture(self) -> None:
        self._capture_generation += 1
        if self._capture_paused or self._capture_suspended:
            return
        generation = self._capture_generation
        sequence = self._last_clipboard_sequence
        for delay_ms in self.DEFERRED_CAPTURE_DELAYS_MS:
            QTimer.singleShot(delay_ms, lambda: self._capture_deferred_clipboard_snapshot(generation, sequence))

    def _capture_deferred_clipboard_snapshot(
        self, generation: int | None = None, sequence: int | None = None,
    ) -> None:
        if generation is not None and generation != self._capture_generation:
            return
        if sequence is not None and sequence != self._read_clipboard_sequence():
            return
        self._capture_clipboard_snapshot()

    def _capture_clipboard_snapshot(self) -> object | None:
        if self._organization.closed or self._capture_paused or self._capture_suspended:
            return None
        sequence = self._read_clipboard_sequence()
        if sequence is not None and sequence == self._ignored_clipboard_sequence:
            return None
        generation = self._capture_generation

        owner_process = self._default_clipboard_owner_provider()
        if self._capture_policy.excludes_owner(owner_process):
            self._ignored_clipboard_sequence = sequence
            return None

        try:
            mime_data = self.q_clip.mimeData()
            if mime_data is None:
                return None
            formats = self._clipboard_policy_formats(mime_data)
        except (RuntimeError, TypeError):
            return None

        decision = self._capture_policy.decide(owner_process, formats)
        if not decision.capture:
            self._ignored_clipboard_sequence = sequence
            return None
        if not decision.allow_auto_analysis:
            self._local_only_clipboard_sequence = sequence
        allow_auto_analysis = decision.allow_auto_analysis and (
            sequence is None or sequence != self._local_only_clipboard_sequence
        )

        try:
            has_image = mime_data.hasImage()
        except (RuntimeError, TypeError):
            has_image = False

        if has_image:
            try:
                image = self.q_clip.image()
            except (RuntimeError, TypeError):
                image = QImage()
            if not image.isNull():
                if self._snapshot_is_current(sequence, generation):
                    return self._record_image(QImage(image), allow_auto_analysis=allow_auto_analysis)
                return None

        try:
            has_text = mime_data.hasText()
        except (RuntimeError, TypeError):
            has_text = False

        if has_text:
            try:
                text = mime_data.text()
            except (RuntimeError, TypeError):
                text = ""
            if text and text.strip():
                try:
                    has_html = mime_data.hasHtml()
                except (RuntimeError, TypeError):
                    has_html = False
                if has_html:
                    try:
                        html = mime_data.html()
                    except (RuntimeError, TypeError):
                        html = ""
                else:
                    html = ""
                if self._snapshot_is_current(sequence, generation):
                    return self._record_text(text, html, allow_auto_analysis=allow_auto_analysis)

        return None

    def _snapshot_is_current(self, sequence: int | None, generation: int) -> bool:
        return generation == self._capture_generation and (
            sequence is None or sequence == self._read_clipboard_sequence()
        )

    def _record_text(self, text: str, html: str, *, allow_auto_analysis: bool):
        signature = self._hash_text(text)
        if signature == self._last_signature:
            if not allow_auto_analysis and isinstance(self.store, ClipboardStore):
                existing = self.store.find_item_by_hash(signature, item_type="text")
                if existing:
                    self._mark_local_only(existing)
            return None

        item = self.store.save_text_item(text, html_content=html, source_kind="clipboard")
        self._last_signature = item.get("signature") or signature
        if not allow_auto_analysis:
            self._mark_local_only(item)
        self._notify("add", item)
        if allow_auto_analysis:
            self._maybe_schedule_analysis(item, force=False)
        return item

    def _record_image(self, image: QImage, *, allow_auto_analysis: bool = True):
        signature = self._hash_image(image)
        if signature == self._last_signature:
            if not allow_auto_analysis and isinstance(self.store, ClipboardStore):
                existing = self.store.find_item_by_hash(signature, item_type="image")
                if existing:
                    self._mark_local_only(existing)
            return None

        item = self.store.save_image_item(image, source_kind="clipboard")
        self._last_signature = item.get("signature") or signature
        if not allow_auto_analysis:
            self._mark_local_only(item)
        self._notify("add", item)
        return item

    def _mark_local_only(self, item: dict[str, Any]) -> None:
        if not (item.get("metadata") or {}).get("excluded"):
            mark_item(self.store, item, "excluded")
            self._organization.invalidate(str(item["id"]))
            self.organization_changed.emit()

    def organization_status(self) -> dict[str, int | bool]:
        queue = self._organization
        return {"paused": queue.paused, "pending": len(queue.pending),
                "running": int(queue.running is not None), "failed": len(queue.failed),
                "can_undo": bool(self._organization_changes)}

    def queue_organization_history(self) -> int:
        queue = self._organization
        available = PENDING_LIMIT - len(queue.pending) - int(queue.running is not None)
        if queue.closed or available <= 0:
            return 0
        count = 0
        for item_id in history_candidates(self.store):
            if self.request_item_analysis(item_id, force=True):
                count += 1
                if count == available:
                    break
        return count

    def undo_last_organization(self) -> bool:
        if self._organization.closed:
            return False
        while self._organization_changes:
            item_id = next(reversed(self._organization_changes))
            change = self._organization_changes.pop(item_id)
            item = self.store.get_item(item_id)
            if not item:
                continue
            restored = None
            if (change.applied_category and item.get("category_name") == change.applied_category
                    and not self.store._resolve_category_from_override(item["item_hash"])):
                restored = self.store.update_item_category(
                    item_id, change.original_category, source="user", reason="用户撤销模型自动分类",
                )
            if (change.auto_favorited and item.get("is_favorite")
                    and not (item.get("metadata") or {}).get("organization_manual_favorite")):
                restored = self.set_item_favorite(item_id, False)
            elif restored:
                self._notify("update", restored)
            if restored:
                self.organization_changed.emit()
                return True
        self.organization_changed.emit()
        return False

    def latest_organization_suggestion(self) -> tuple[str, bool]:
        if self._organization.closed or not self._latest_organization_id:
            return "", False
        item = self.store.get_item(self._latest_organization_id)
        if not item or item["analysis_status"] != "ok" or item["metadata"].get("excluded"):
            return "", False
        category = str(item["analysis_suggested_category"])[:60]
        favorite = item["analysis_should_favorite"] and organization_options()["suggest_favorite"]
        return category, favorite

    def set_organization_paused(self, paused: bool) -> None:
        self._organization.paused = paused
        self._pump_organization()

    def cancel_organization_tasks(self) -> None:
        self._organization.invalidate()
        self.organization_changed.emit()

    def retry_organization_failures(self) -> int:
        return sum(self.request_item_analysis(item_id, force=True)
                   for item_id in tuple(self._organization.failed))

    def _analysis_block_reason(self, item: dict[str, Any], force: bool) -> str:
        if (item.get("metadata") or {}).get("excluded"):
            return "该条目仅限本地保存。"
        if item.get("type") != "text" or item.get("source_kind") == "voice_temporary":
            return "该条目不支持记忆分析。"
        cfg = AppSettings.load_memory_analysis_settings()
        if not cfg["enabled"]:
            return "记忆分析已关闭，请先在 LLM 设置中启用。"
        if not cfg.get('key_optional') and not str(cfg.get("resolved_api_key") or "").strip():
            return "未配置记忆分析 API Key。"
        if not force and (not cfg["auto_analyze_text"] or item.get("analysis_status") == "ok"):
            return "该条目未启用自动分析或已完成分析。"
        return ""

    def _maybe_schedule_analysis(self, item: dict[str, Any], force: bool = False) -> bool:
        reason = self._analysis_block_reason(item, force)
        if reason:
            if force:
                self._set_status_message(reason)
            return False
        job = OrganizationJob(str(item["id"]), item.get("signature", ""), force)
        if not self._organization.enqueue(job):
            if force:
                self._set_status_message("队列已满或该条目已在队列中。")
            return False
        self._pump_organization()
        return True

    def _pump_organization(self) -> None:
        queue = self._organization
        while queue.pending and not (queue.closed or queue.paused or queue.running):
            item_id = next(iter(queue.pending))
            job = queue.pending.pop(item_id)
            if job.expired():
                continue
            item = self.store.get_item(item_id)
            if item and item.get("signature", "") == job.signature and not self._analysis_block_reason(item, job.force):
                queue.start(job, item)
        self.organization_changed.emit()

    def _apply_analysis_result(self, completion) -> None:
        job, result = completion
        queue = self._organization
        if queue.running is not job:
            return
        queue.running = None
        if queue.closed:
            return
        try:
            if job.expired() or result is None:
                return
            if result.item_id != job.item_id:
                result = MemoryAnalysisResult(
                    job.item_id, "", "", "", False, "error", "结果与当前条目不匹配", 0, "", {},
                )
            item = self.store.get_item(job.item_id)
            if not item or item.get("signature", "") != job.signature:
                return
            if self._analysis_block_reason(item, job.force):
                return
            self._save_organization_result(item, result)
        finally:
            self._pump_organization()

    def _save_organization_result(self, item: dict[str, Any], result) -> None:
        item_id = str(item["id"])
        options = organization_options()
        suggestion = dict(result.analysis_json)
        wants_favorite = suggestion.get("should_favorite") is True
        if not options["suggest_favorite"]:
            suggestion["should_favorite"] = False
        if result.status == "ok":
            change = self._organization_changes.get(item_id) or OrganizationChange(item_id)
            category = suggestion.get("suggested_category")
            if (options["auto_category"] and isinstance(category, str)
                    and item.get("category_name") in {"文本", "未分类", "其他"}
                    and category != item.get("category_name")
                    and self.store.get_category_by_name(category)
                    and not self.store._resolve_category_from_override(item["item_hash"])):
                self.store.update_item_category(item_id, category, source="model", reason="模型自动分类")
                change.original_category = change.original_category or item["category_name"]
                change.applied_category = category
            if (options["auto_favorite"] and wants_favorite and not item.get("is_favorite")
                    and not (item.get("metadata") or {}).get("organization_manual_favorite")):
                self.store.set_item_favorite(item_id, True)
                change.auto_favorited = True
            if change.applied_category or change.auto_favorited:
                self._organization_changes.pop(item_id, None)
                self._organization_changes[item_id] = change
                if len(self._organization_changes) > PENDING_LIMIT:
                    self._organization_changes.pop(next(iter(self._organization_changes)))
        saved = self.store.save_analysis_result(
            item_id,
            analysis_type="memory_text",
            provider=result.provider,
            requested_model=result.requested_model,
            actual_model=result.actual_model,
            tool_calls_supported=result.tool_calls_supported,
            status=result.status,
            error_text=result.error_text,
            duration_ms=result.duration_ms,
            result_text=result.result_text,
            result_json=suggestion,
        )
        if result.status == "ok":
            self._latest_organization_id = item_id
        else:
            self._organization.remember_failure(item_id)
        self._notify("update", saved)
        self._set_status_message("记忆整理完成。" if result.status == "ok" else f"记忆分析失败：{result.error_text}")

    def _set_status_message(self, text: str) -> None:
        if not self._callback:
            return
        try:
            self._callback("status", {"message": text})
        except TypeError:
            pass

    def _notify(self, event, item=None) -> None:
        if not self._callback:
            return

        try:
            self._callback(event, item)
        except TypeError:
            if item is not None:
                self._callback(item)

    def _hash_text(self, text: str) -> str:
        return hashlib.sha256((text or "").encode("utf-8")).hexdigest()

    def _hash_image(self, image: QImage) -> str:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        buffer.close()
        return hashlib.sha256(bytes(data)).hexdigest()
