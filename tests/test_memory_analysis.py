import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.memory_analysis import MemoryAnalysisClient  # noqa: E402


class FakeResponse:
    status_code = 200
    text = "{}"

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class MemoryAnalysisClientTests(unittest.TestCase):
    def setUp(self):
        consent = patch('core.memory_analysis.model_requests_enabled', return_value=True)
        consent.start()
        self.addCleanup(consent.stop)
        logger_patch = patch("core.memory_analysis.AIBridge.get_logger")
        logger_patch.start()
        self.addCleanup(logger_patch.stop)

    def _settings(self):
        return {
            "enabled": True,
            "auto_analyze_text": True,
            "api_key": "local-key",
            "resolved_api_key": "local-key",
            "api_base": "http://127.0.0.1:6335/v1/chat/completions",
            "model": "gpt-5.4-mini",
            "temperature": 0.2,
            "timeout": 45,
            "max_tokens": 768,
            "max_tokens_enabled": True,
            "enable_thinking": False,
            "force_tool_choice": True,
        }

    @patch("core.memory_analysis.AppSettings.load_memory_analysis_settings")
    @patch("core.memory_analysis.requests.post")
    def test_tool_call_result_records_requested_and_actual_model(self, post_mock, settings_mock):
        settings_mock.return_value = self._settings()
        arguments = {
            "title": "本地模型接口事实",
            "summary": "记录本地 OpenAI-compatible 接口的可用模型和实际返回模型。",
            "tags": ["LLM", "模型探测"],
            "suggested_category": "配置/账号",
            "content_kind": "config",
            "importance": "high",
            "confidence": 0.92,
            "note_suggestion": "后续调用时记录 requested_model 和 actual_model。",
            "searchable_keywords": ["gpt-5.4-mini", "tool_choice"],
            "should_favorite": True,
            "should_pin": False,
            "is_todo": False,
            "key_points": ["不要只信 /v1/models", "实际模型可能回退"],
            "next_action": "在分析结果中保存模型事实。",
            "entity_summary": "本地 LLM API 配置",
        }
        post_mock.return_value = FakeResponse(
            {
                "model": "gpt-5.4-mini-2026-03-17",
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {
                                        "name": MemoryAnalysisClient.TOOL_NAME,
                                        "arguments": json.dumps(arguments, ensure_ascii=False),
                                    },
                                }
                            ]
                        }
                    }
                ],
            }
        )

        client = MemoryAnalysisClient()
        result = client.analyze_text_item(
            {
                "id": "item-1",
                "type": "text",
                "text_content": "请求模型和实际返回模型可能不一致，需要记录。",
                "category_name": "配置/账号",
            }
        )

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.requested_model, "gpt-5.4-mini")
        self.assertEqual(result.actual_model, "gpt-5.4-mini-2026-03-17")
        self.assertTrue(result.tool_calls_supported)
        self.assertEqual(result.analysis_json["title"], "本地模型接口事实")
        self.assertTrue(result.analysis_json["should_favorite"])

        sent_payload = post_mock.call_args.kwargs["json"]
        self.assertEqual(sent_payload["model"], "gpt-5.4-mini")
        self.assertEqual(
            sent_payload["tool_choice"]["function"]["name"],
            MemoryAnalysisClient.TOOL_NAME,
        )

    @patch("core.memory_analysis.AppSettings.load_memory_analysis_settings")
    @patch("core.memory_analysis.requests.post")
    @patch("core.memory_analysis.AIBridge.get_logger")
    def test_logs_exclude_text_title_and_remote_error_body(self, logger, post_mock, settings_mock):
        settings_mock.return_value = self._settings()
        client = MemoryAnalysisClient()
        item = {"id": "test", "type": "text", "text_content": "合成输入隐私样本"}
        post_mock.return_value = FakeResponse({"choices": [{"message": {
            "content": json.dumps({"title": "合成标题隐私样本", "should_favorite": "false"}),
        }}]})
        result = client.analyze_text_item(item)
        self.assertEqual(result.status, "ok")
        self.assertIs(result.analysis_json["should_favorite"], False)

        failed = FakeResponse({})
        failed.status_code = 500
        failed.text = "合成错误正文隐私样本"
        post_mock.return_value = failed
        result = client.analyze_text_item(item)
        self.assertEqual(result.status, "error")
        self.assertIn("500", result.error_text)
        for secret in (item["text_content"], "合成标题隐私样本", failed.text):
            self.assertNotIn(secret, repr(logger.return_value.mock_calls))
            self.assertNotIn(secret, result.error_text)

    @patch("core.memory_analysis.AppSettings.load_memory_analysis_settings")
    @patch("core.memory_analysis.requests.post")
    def test_unknown_tool_name_cannot_supply_organization_result(self, post_mock, settings_mock):
        settings_mock.return_value = self._settings()
        post_mock.return_value = FakeResponse({"choices": [{"message": {"tool_calls": [
            {"function": {"name": "unknown", "arguments": '{"should_favorite": true}'}},
        ]}}]})
        result = MemoryAnalysisClient().analyze_text_item({"id": "test", "text_content": "测试"})
        self.assertEqual(result.status, "error")
        self.assertEqual(result.analysis_json, {})

    @patch("core.memory_analysis.AppSettings.load_memory_analysis_settings")
    def test_missing_api_key_returns_structured_error(self, settings_mock):
        settings = self._settings()
        settings["resolved_api_key"] = ""
        settings_mock.return_value = settings

        result = MemoryAnalysisClient().analyze_text_item(
            {"id": "item-2", "type": "text", "text_content": "hello"}
        )

        self.assertEqual(result.status, "missing_api_key")
        self.assertIn("API Key", result.error_text)


if __name__ == "__main__":
    unittest.main()
