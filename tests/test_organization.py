import os
import sys
from pathlib import Path
from queue import Queue
from threading import Event
from time import monotonic, sleep

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PyQt6.QtCore import QMimeData, QObject, QSettings, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QCheckBox, QLabel

from core.app_settings import AppSettings
from core.capture_policy import CLOUD_FORMAT
from core.clipboard_mgr import ClipboardManager
from core.clipboard_store import ClipboardStore
from core.memory_analysis import MemoryAnalysisClient, MemoryAnalysisResult


class Clipboard(QObject):
    dataChanged = pyqtSignal()

    def mimeData(self):
        return self.mime

    def image(self):
        return self.mime.imageData()


class Model:
    def __init__(self):
        self.calls = Queue()
        self.results = Queue()
        self.stop = Event()

    def analyze_text_item(self, item):
        self.calls.put(item["id"])
        while not self.stop.is_set():
            if not self.results.empty():
                status = self.results.get()
                if isinstance(status, Exception):
                    raise status
                return MemoryAnalysisResult(
                    "other-id" if status == "wrong-id" else item["id"],
                    "mock", "model", "model", True, status, "", 0, "",
                    {"suggested_category": "待办", "should_favorite": True},
                )
            self.stop.wait(0.005)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(AppSettings, "settings", lambda: QSettings(ini, QSettings.Format.IniFormat))
    AppSettings.settings().setValue("memory_analysis/api_key", "unused")
    monkeypatch.setattr(MemoryAnalysisClient, "__init__", lambda self: None)
    clipboard = Clipboard()
    model = Model()
    db = tmp_path / "history.db"
    manager = ClipboardManager(clipboard, ClipboardStore(db), model, enable_native_polling=False)
    try:
        yield app, manager, model, clipboard, db
    finally:
        model.stop.set()
        manager.close()
        app.processEvents()


def wait_for(app, condition):
    deadline = monotonic() + 2
    while monotonic() < deadline:
        app.processEvents()
        if condition():
            return
        sleep(0.005)
    assert condition()


def test_queue_is_bounded_and_pause_controls_dispatch(setup):
    app, manager, model, _, _ = setup
    items = [manager.store.save_text_item(f"样本文字 {i}")["id"] for i in range(42)]
    manager.set_organization_paused(True)
    accepted = [item for item in items if manager.request_item_analysis(item, force=True)]
    assert 1 < len(accepted) < len(items)
    assert model.calls.empty()
    assert not manager.request_item_analysis(accepted[0], force=True)
    manager.set_organization_paused(False)
    assert model.calls.get(timeout=2) == accepted[0]
    manager.set_organization_paused(True)
    model.results.put("ok")
    wait_for(app, lambda: manager.store.get_item(accepted[0])["analysis_status"] == "ok")
    assert model.calls.empty()
    manager.set_organization_paused(False)
    assert model.calls.get(timeout=2) == accepted[1]


def test_worker_exception_can_be_retried(setup):
    app, manager, model, _, _ = setup
    item_id = manager.store.save_text_item("重试样本")["id"]
    assert manager.request_item_analysis(item_id, force=True)
    model.results.put(ValueError("仅用于测试"))
    wait_for(app, lambda: manager.store.get_item(item_id)["analysis_status"] == "error")
    assert manager.retry_organization_failures() == 1
    assert model.calls.get(timeout=2) == item_id
    assert model.calls.get(timeout=2) == item_id
    model.results.put("ok")
    wait_for(app, lambda: manager.store.get_item(item_id)["analysis_status"] == "ok")


@pytest.mark.parametrize("auto_category,auto_favorite,suggest_favorite", [(False, True, False), (True, False, True)])
def test_independent_switches(setup, auto_category, auto_favorite, suggest_favorite):
    app, manager, model, _, _ = setup
    settings = AppSettings.settings()
    settings.setValue("organization/auto_category", auto_category)
    settings.setValue("organization/auto_favorite", auto_favorite)
    settings.setValue("organization/suggest_favorite", suggest_favorite)
    item_id = manager.store.save_text_item("开关样本")["id"]
    assert manager.request_item_analysis(item_id, force=True)
    model.results.put("ok")
    wait_for(app, lambda: manager.store.get_item(item_id)["analysis_status"] == "ok")
    item = manager.store.get_item(item_id)
    assert item["category_name"] == ("待办" if auto_category else "文本")
    assert item["is_favorite"] is auto_favorite
    assert item["analysis_should_favorite"] is suggest_favorite
    assert item["analysis_suggested_category"] == "待办"


def test_forced_retry_respects_manual_category_and_unfavorite(setup):
    app, manager, model, _, _ = setup
    settings = AppSettings.settings()
    settings.setValue("organization/auto_category", True)
    settings.setValue("organization/auto_favorite", True)
    item_id = manager.store.save_text_item("人工样本")["id"]
    assert manager.request_item_analysis(item_id, force=True)
    assert model.calls.get(timeout=2) == item_id
    manager.update_item_category(item_id, "文本")
    manager.set_item_favorite(item_id, False)
    model.results.put("ok")
    wait_for(app, lambda: manager.store.get_item(item_id)["analysis_status"] == "ok")
    assert manager.request_item_analysis(item_id, force=True)
    model.results.put("ok")
    wait_for(app, lambda: manager.organization_status()["running"] == 0)
    item = manager.store.get_item(item_id)
    assert item["category_name"] == "文本"
    assert not item["is_favorite"]


def test_clear_invalidates_running_result_even_for_surviving_item(setup):
    app, manager, model, _, _ = setup
    item_id = manager.store.save_text_item("过期任务样本")["id"]
    manager.set_item_pinned(item_id, True)
    assert manager.request_item_analysis(item_id, force=True)
    assert model.calls.get(timeout=2) == item_id
    assert manager.clear_items_by_scope("non_favorite") == 0
    assert not manager.request_item_analysis(item_id, force=True)
    model.results.put("ok")
    wait_for(app, lambda: manager.organization_status()["running"] == 0)
    assert manager.store.get_item(item_id)["analysis_status"] == ""


def test_cloud_flag_on_duplicate_blocks_running_result_and_future_manual_analysis(setup):
    app, manager, model, clipboard, db = setup
    clipboard.mime = QMimeData()
    clipboard.mime.setText("同一份仅本地样本")
    item_id = manager.capture_current_clipboard()["id"]
    assert manager.request_item_analysis(item_id, force=True)
    assert model.calls.get(timeout=2) == item_id
    clipboard.mime.setData(CLOUD_FORMAT, bytes(4))
    manager.capture_current_clipboard()
    model.results.put("ok")
    assert not manager.request_item_analysis(item_id, force=True)
    wait_for(app, lambda: manager.organization_status()["running"] == 0)
    assert manager.store.get_item(item_id)["analysis_status"] == ""
    reopened = ClipboardManager(Clipboard(), ClipboardStore(db), model, enable_native_polling=False)
    try:
        assert not reopened.request_item_analysis(item_id, force=True)
    finally:
        reopened.close()


def test_dialog_is_non_modal_and_persists_switches(setup):
    from ui.organization import OrganizationDialog

    _, manager, _, _, _ = setup
    dialog = OrganizationDialog(manager)
    try:
        assert not dialog.isModal()
        for name in ("auto_category", "auto_favorite"):
            checkbox = dialog.findChild(QCheckBox, name)
            assert not checkbox.isChecked()
            checkbox.setChecked(True)
            assert AppSettings.settings().value(f"organization/{name}", type=bool)
    finally:
        dialog.close()


def test_history_batch_is_opt_in_bounded_and_excludes_local_only(setup):
    app, manager, model, clipboard, _ = setup
    clipboard.mime = QMimeData()
    clipboard.mime.setText("禁止回填的测试内容")
    clipboard.mime.setData(CLOUD_FORMAT, bytes(4))
    local = manager.capture_current_clipboard()
    assert local["metadata"]["excluded"]
    visible_ids = {manager.store.save_text_item(f"积累样本 {i}")["id"] for i in range(23)}
    assert model.calls.empty()
    manager.set_organization_paused(True)
    count = manager.queue_organization_history()
    assert 0 < count < len(visible_ids)
    assert manager.organization_status()["pending"] == count
    manager.cancel_organization_tasks()
    assert manager.organization_status()["pending"] == 0
    manager.set_organization_paused(False)
    assert manager.queue_organization_history() == count
    seen = set()
    for _ in range(count):
        wait_for(app, lambda: not model.calls.empty())
        seen.add(model.calls.get_nowait())
        model.results.put("ok")
    wait_for(app, lambda: manager.organization_status()["running"] == 0)
    assert len(seen) == count
    assert seen <= visible_ids
    assert manager.queue_organization_history() == len(visible_ids) - count


def test_undo_restores_auto_category_and_preserves_later_manual_favorite(setup):
    app, manager, model, _, _ = setup
    settings = AppSettings.settings()
    settings.setValue("organization/auto_category", True)
    settings.setValue("organization/auto_favorite", True)
    item_id = manager.store.save_text_item("撤销样本")["id"]
    assert manager.request_item_analysis(item_id, force=True)
    model.results.put("ok")
    wait_for(app, lambda: manager.store.get_item(item_id)["analysis_status"] == "ok")
    manager.set_item_favorite(item_id, True)
    assert manager.undo_last_organization()
    item = manager.store.get_item(item_id)
    assert item["category_name"] == "文本"
    assert item["is_favorite"]
    assert not manager.undo_last_organization()


def test_unknown_result_id_cannot_write_and_queue_can_retry(setup):
    app, manager, model, _, _ = setup
    item = manager.store.save_text_item("模型结果身份样本")
    assert manager.request_item_analysis(item["id"], force=True)
    model.results.put("wrong-id")
    wait_for(app, lambda: manager.organization_status()["running"] == 0)
    assert manager.store.get_item(item["id"])["analysis_status"] != "ok"
    assert manager.retry_organization_failures() == 1


def test_cloud_excluded_image_is_marked_for_ai_candidate_filter(setup):
    _, manager, _, clipboard, _ = setup
    clipboard.mime = QMimeData()
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFF)
    clipboard.mime.setImageData(image)
    clipboard.mime.setData(CLOUD_FORMAT, bytes(4))
    item = manager.capture_current_clipboard()
    assert item["type"] == "image"
    assert manager.store.get_item(item["id"])["metadata"]["excluded"]


def test_dialog_displays_and_can_hide_recent_favorite_suggestion(setup):
    from ui.organization import OrganizationDialog

    app, manager, model, _, _ = setup
    item = manager.store.save_text_item("展示建议样本")
    assert manager.request_item_analysis(item["id"], force=True)
    model.results.put("ok")
    wait_for(app, lambda: manager.store.get_item(item["id"])["analysis_status"] == "ok")
    dialog = OrganizationDialog(manager)
    try:
        label = dialog.findChild(QLabel, "latest_suggestion")
        assert "待办" in label.text()
        assert "建议收藏" in label.text()
        dialog.findChild(QCheckBox, "suggest_favorite").setChecked(False)
        assert "建议收藏" not in label.text()
    finally:
        dialog.close()


def test_tray_queue_reopens_with_current_settings(setup):
    from ui.tray import TrayController
    app, manager, *_ = setup
    tray = TrayController(app)
    assert hasattr(tray, 'bind_organization')
    tray.bind_organization(manager)
    tray.organization_action.trigger()
    window = tray.organization_dialog
    assert window.isVisible()
    tray.organization_action.trigger()
    assert tray.organization_dialog is window
    window._pause.click()
    assert manager.organization_status()['paused']
    window.close()
    AppSettings.settings().setValue('organization/auto_category', True)
    tray.organization_action.trigger()
    new = tray.organization_dialog
    assert new.findChild(QCheckBox, 'auto_category').isChecked()
    new._pause.click()
    assert not manager.organization_status()['paused']
    new.close()
    assert tray.organization_dialog is None
