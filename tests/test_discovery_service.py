import json
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QSettings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from core.app_settings import AppSettings
from core.clipboard_store import ClipboardStore
from discovery.service import DiscoveryService, parse_question, rank, save_task_settings, task_settings


def test_filter_recognizes_relative_time_type_and_quoted_term():
    filters = parse_question('请找昨天包含「进度」的图片', today=date(2026, 12, 14))
    assert (filters.text, filters.item_type) == ('进度', 'image')
    assert datetime.fromtimestamp(filters.start) == datetime(2026, 12, 13)
    assert datetime.fromtimestamp(filters.end) == datetime(2026, 12, 14)


def test_local_search_filters_an_isolated_history_and_finds_notes(tmp_path):
    store = ClipboardStore(tmp_path / "history.sqlite")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("discovery.service.chat", lambda *args, **kwargs: pytest.fail("离线检索触发外发"))
        try:
            recent = store.save_text_item("本周的内容", created_at=100_000)
            store.update_item_note(recent["id"], "项目进度")
            store.save_text_item("旧项目进度", created_at=42)
            store.save_text_item("无关内容", created_at=100_000)
            service = DiscoveryService(SimpleNamespace(store=store))
            items = service.search("项目进度", item_type="text", start=90_000, end=110_000)
            assert [item["id"] for item in items] == [recent["id"]]
        finally:
            store.close()


def test_ai_ranking_sends_ten_bounded_candidates_and_accepts_only_valid_ids(monkeypatch):
    monkeypatch.setattr("discovery.service.task_settings", lambda task: {})
    items = [{"id": str(i), "type": "text", "content_preview": "堆" * 1000} for i in range(12)]
    items.insert(0, {"id": "excluded", "type": "text", "metadata": {"excluded": True}})

    def fake_chat(config, message, **kwargs):
        candidates = json.loads(message)["candidates"]
        assert [item["id"] for item in candidates] == [str(i) for i in range(10)]
        assert all(len(item["snippet"]) <= 240 for item in candidates)
        return '{"answer":"匹配内容", "ids":["4", "missing", "10", {"id":"2"}, "4", "2"]}'

    monkeypatch.setattr("discovery.service.chat", fake_chat)
    assert rank("找进度", items) == ("匹配内容", ["4", "2"])


def test_classification_uses_original_memory_analysis_settings(tmp_path, monkeypatch):
    path = str(tmp_path / "fake.ini")
    monkeypatch.setattr(AppSettings, "settings", lambda: QSettings(path, QSettings.Format.IniFormat))
    AppSettings.save_memory_analysis_settings({"model": "existing-classifier", "force_tool_choice": False})
    assert task_settings("classify")["model"] == "existing-classifier"
    save_task_settings("classify", {"model": "replacement-classifier"})
    assert AppSettings.load_memory_analysis_settings()["model"] == "replacement-classifier"
    assert AppSettings.load_memory_analysis_settings()["force_tool_choice"] is False


def test_local_gateway_defaults_keep_general_provider_key_separate(tmp_path, monkeypatch):
    settings = QSettings(str(tmp_path / 'gateway.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    settings.setValue('llm/api_key', 'unrelated')
    AppSettings.ensure_defaults()
    for name in ('query', 'translate', 'classify'):
        cfg = task_settings(name)
        assert cfg['api_base'] == 'http://127.0.0.1:3425/v1/chat/completions'
        assert cfg['model'] == 'nv/z-ai/glm-5.3-flash'
        assert not cfg['resolved_api_key']
    settings.setValue('memory_analysis/api_base', 'http://localhost:9999/v1/chat/completions')
    assert task_settings('classify')['api_base'].startswith('http://localhost:9999/')
