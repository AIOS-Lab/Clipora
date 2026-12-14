import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from PyQt6.QtCore import QSettings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from core.app_settings import AppSettings
from discovery import translate_text
from discovery.service import chat, list_models, save_task_settings, task_settings


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    ini = str(tmp_path / "fake.ini")
    monkeypatch.setattr(AppSettings, "settings", lambda: QSettings(ini, QSettings.Format.IniFormat))
    AppSettings.settings().setValue('privacy/model_requests', True)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, status=200):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            calls.append(self.path)
            self.reply({"data": [{"id": "nv/test"}, {"id": "manual"}]})

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, payload["model"]))
            if payload["model"] == "bad":
                self.reply({"error": self.headers["Authorization"]}, 403)
                return
            content = '["hello", "world"]' if payload["model"] == "translator" else "OK"
            self.reply({"choices": [{"message": {"content": content}}]})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls
        finally:
            server.shutdown()
            worker.join()


def test_task_settings_refresh_test_and_translate_use_real_loopback_requests(gateway):
    base, calls = gateway
    save_task_settings("query", {"api_base": base, "api_key": "fixture", "model": "nv/test"})
    save_task_settings("translate", {"api_base": base, "api_key": "fixture", "model": "translator"})
    assert list_models(task_settings("query")) == ["manual", "nv/test"]
    assert chat(task_settings("query"), "只回复 OK") == "OK"
    assert translate_text("一\r\n\r\n二\n") == "hello\r\n\r\nworld\n"
    assert calls == ["/v1/models", ("/v1/chat/completions", "nv/test"), ("/v1/chat/completions", "translator")]


def test_http_error_does_not_include_credentials_or_response(gateway):
    base, _ = gateway
    save_task_settings("translate", {"api_base": base, "api_key": "fixture", "model": "bad"})
    with pytest.raises(RuntimeError, match="HTTP 403") as error:
        translate_text("一")
    assert "fixture" not in str(error.value)
    assert error.value.__cause__ is None


def test_dialog_queries_only_after_click_and_retains_local_result_on_http_error(gateway):
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QPushButton

    from discovery import AssistantDialog

    class Manager:
        def get_history(self, **kwargs):
            return [{"id": "entry-1", "type": "text", "content_preview": "合成结果"}]

    base, calls = gateway
    save_task_settings("query", {"api_base": base, "api_key": "fixture", "model": "bad"})
    app = QApplication.instance() or QApplication([])
    dialog = AssistantDialog(Manager())
    buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
    buttons["本地检索"].click()
    app.processEvents()
    assert calls == []
    assert dialog.results.count() == 1
    dialog.question.setText("找合成结果")
    buttons["发送问题与最多 10 条候选片段"].click()
    for _ in range(100):
        if "HTTP 403" in dialog.status.text():
            break
        QTest.qWait(20)
    assert "HTTP 403" in dialog.status.text()
    assert dialog.results.item(0).text() == "合成结果"
    assert calls == [("/v1/chat/completions", "bad")]
    dialog.close()


def test_no_model_connections_without_consent(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from core.ai_bridge import AIBridge
    from core.memory_analysis import MemoryAnalysisClient
    settings = QSettings(str(tmp_path / 'offline.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(AppSettings, 'settings', lambda: settings)
    logger = Mock()
    monkeypatch.setattr(AIBridge, 'get_logger', lambda *args: logger)
    request = Mock(side_effect=AssertionError('已关闭模型请求'))
    monkeypatch.setattr('requests.sessions.Session.request', request)
    settings.setValue('llm/api_key', 'fixture')
    settings.setValue('memory_analysis/enabled', True)
    AppSettings.ensure_defaults()
    for state in (None, False):
        if state is False:
            settings.setValue('privacy/model_requests', False)
        with pytest.raises(RuntimeError, match='智能服务已关闭'):
            list_models(task_settings('query'))
        with pytest.raises(RuntimeError, match='智能服务已关闭'):
            chat(task_settings('translate'), '合成内容')
        assert '智能服务已关闭' in AIBridge().rewrite_text('合成内容')
        result = MemoryAnalysisClient().analyze_text_item({'id': '1', 'content': '合成内容'})
        assert '智能服务已关闭' in result.error_text
        request.assert_not_called()


def test_rewrite_uses_explicit_key_and_keeps_content_out_of_logs(monkeypatch, gateway):
    from unittest.mock import Mock
    from core.ai_bridge import AIBridge
    base, calls = gateway
    settings = AppSettings.settings()
    settings.setValue('privacy/model_requests', True)
    settings.setValue('llm/api_base', base + '/chat/completions')
    settings.setValue('llm/model', 'bad')
    monkeypatch.setenv('SILICONFLOW_API_KEY', 'ambient-test-value')
    logger = Mock()
    monkeypatch.setattr(AIBridge, 'get_logger', lambda *args: logger)
    monkeypatch.setattr(AIBridge, 'get_log_path', lambda *args: 'test.log')
    assert not AIBridge._load_config()['api_key']
    settings.setValue('llm/api_key', 'fixture')
    assert '403' in AIBridge().rewrite_text('合成私密片段')
    assert calls == [('/v1/chat/completions', 'bad')]
    assert '合成私密片段' not in str(logger.mock_calls)
    assert 'fixture' not in str(logger.mock_calls)
