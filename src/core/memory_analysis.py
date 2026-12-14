from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

import requests

from core.model_privacy import DISABLED_MESSAGE, model_requests_enabled

from core.app_settings import AppSettings
from core.ai_bridge import AIBridge


class _AnalysisError(Exception):
    pass


def _strip_code_fences(text: str) -> str:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else ""
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    return cleaned.strip()


def _load_json_object(text: str) -> dict[str, Any]:
    cleaned = _strip_code_fences(text)
    try:
        loaded = json.loads(cleaned)
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _normalize_tags(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    tags: list[str] = []
    for tag in value:
        if tag is None:
            continue
        clean = str(tag).strip()
        if clean and clean not in tags:
            tags.append(clean)
    return tags


def _normalize_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


@dataclass
class MemoryAnalysisResult:
    item_id: str
    provider: str
    requested_model: str
    actual_model: str
    tool_calls_supported: bool
    status: str
    error_text: str
    duration_ms: int
    result_text: str
    analysis_json: dict[str, Any]


class MemoryAnalysisClient:
    """本地 LLM 记忆分析客户端。"""

    PROVIDER_NAME = "local_openai_compatible"
    TOOL_NAME = "record_clipboard_analysis"
    TOOL_DESCRIPTION = "将一条剪贴板内容整理为结构化记忆记录"

    ANALYSIS_SYSTEM_PROMPT = (
        "你是智能剪贴板记忆本的分析器。你的任务是把单条剪贴板内容整理成可检索、可归类、"
        "可回顾的记忆记录。你必须严格输出结构化结果，不要输出解释、前言或客套话。"
        "请优先判断内容类型、标题、摘要、标签、建议分类、重要性，以及是否适合作为收藏或置顶。"
        "如果内容明显是链接、代码、Prompt、待办、配置/账号、笔记、任务信息，请据实识别。"
    )

    def analyze_text_item(self, item: dict[str, Any]) -> MemoryAnalysisResult:
        if (item.get("metadata") or {}).get("excluded") or item.get("source_kind") == "voice_temporary":
            return self._error_result(item, "该条目仅限本地保存", "local_only")
        cfg = AppSettings.load_memory_analysis_settings()
        resolved_api_key = cfg["resolved_api_key"]
        if not cfg["enabled"]:
            return self._error_result(item, "记忆分析已关闭", "disabled")
        if not resolved_api_key and not cfg.get('key_optional'):
            return self._error_result(item, "未配置记忆分析 API Key", "missing_api_key")

        text = str(item.get("text_content") or item.get("content") or "").strip()
        if not text:
            return self._error_result(item, "文本为空，跳过分析", "empty_text")

        request_id = uuid.uuid4().hex[:8]
        started_at = time.perf_counter()
        payload = self._build_payload(item=item, cfg=cfg, text=text)

        logger = AIBridge.get_logger()
        logger.info("request_id=%s | memory_analysis_start | input_len=%s", request_id, len(text))

        try:
            response = self._post_chat_completion(
                payload,
                api_base=cfg["api_base"],
                api_key=resolved_api_key,
                timeout=cfg["timeout"],
                request_id=request_id,
            )
            elapsed_ms = int((time.perf_counter() - started_at) * 1000)
            message = response.get("choices", [{}])[0].get("message", {})
            actual_model = str(response.get("model") or message.get("model") or cfg["model"])
            tool_calls = message.get("tool_calls") or []
            structured = self._parse_message_payload(message)
            if not structured:
                raise _AnalysisError("模型未返回可解析的结构化分析结果")

            normalized = self._normalize_analysis_json(structured, item=item, text=text)
            result_text = self._format_result_text(normalized)
            logger.info(
                "request_id=%s | memory_analysis_success | tool_calls=%s | elapsed_ms=%s",
                request_id, bool(tool_calls), elapsed_ms,
            )
            return MemoryAnalysisResult(
                item_id=str(item["id"]),
                provider=self.PROVIDER_NAME,
                requested_model=str(cfg["model"]),
                actual_model=actual_model,
                tool_calls_supported=bool(tool_calls),
                status="ok",
                error_text="",
                duration_ms=elapsed_ms,
                result_text=result_text,
                analysis_json=normalized,
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started_at) * 1000)
            logger.warning(
                "request_id=%s | memory_analysis_error | elapsed_ms=%s",
                request_id, elapsed_ms,
            )
            error_text = str(exc) if isinstance(exc, _AnalysisError) else "模型请求失败，请检查连接或配置"
            return self._error_result(
                item,
                error_text,
                "error",
                requested_model=str(cfg["model"]),
                duration_ms=elapsed_ms,
            )

    def _build_payload(self, *, item: dict[str, Any], cfg: dict[str, Any], text: str) -> dict[str, Any]:
        user_payload = {
            "item_id": item.get("id", ""),
            "item_type": item.get("type", "text"),
            "source_kind": item.get("source_kind", "clipboard"),
            "category_name": item.get("category_name", ""),
            "note": item.get("note", ""),
            "content_preview": item.get("content_preview", ""),
            "text_content": text,
            "html_content": item.get("html_content", ""),
            "existing_analysis": item.get("analysis_json") or {},
        }
        messages = [
            {"role": "system", "content": self.ANALYSIS_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "请根据以下剪贴板内容，返回适合记忆本使用的结构化分析结果。\n"
                    "要求：\n"
                    "1. 标题要短，适合列表展示。\n"
                    "2. 摘要要能帮助以后翻找时快速判断价值。\n"
                    "3. 标签最多 8 个，尽量具体。\n"
                    "4. 建议分类必须是可操作的中文分类名。\n"
                    "5. 如果内容像待办、账号配置、代码、链接、Prompt 或笔记，请直接识别。\n"
                    "6. 只通过工具调用返回结构化数据，不要输出自然语言解释。\n\n"
                    f"剪贴板数据：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"
                ),
            },
        ]
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "stream": False,
            "temperature": cfg["temperature"],
        }
        if cfg["max_tokens_enabled"]:
            payload["max_tokens"] = cfg["max_tokens"]
        if cfg["enable_thinking"]:
            payload["enable_thinking"] = True
        if cfg["force_tool_choice"]:
            payload["tools"] = [self._build_tool_schema()]
            payload["tool_choice"] = {
                "type": "function",
                "function": {"name": self.TOOL_NAME},
            }
        return payload

    def _build_tool_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.TOOL_NAME,
                "description": self.TOOL_DESCRIPTION,
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "title": {"type": "string"},
                        "summary": {"type": "string"},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "suggested_category": {"type": "string"},
                        "content_kind": {"type": "string"},
                        "importance": {"type": "string"},
                        "confidence": {"type": "number"},
                        "note_suggestion": {"type": "string"},
                        "searchable_keywords": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "should_favorite": {"type": "boolean"},
                        "should_pin": {"type": "boolean"},
                        "is_todo": {"type": "boolean"},
                        "key_points": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "next_action": {"type": "string"},
                        "entity_summary": {"type": "string"},
                    },
                    "required": [
                        "title",
                        "summary",
                        "tags",
                        "suggested_category",
                        "content_kind",
                        "importance",
                        "confidence",
                        "note_suggestion",
                        "searchable_keywords",
                        "should_favorite",
                        "should_pin",
                        "is_todo",
                        "key_points",
                        "next_action",
                        "entity_summary",
                    ],
                },
            },
        }

    def _post_chat_completion(
        self,
        payload: dict[str, Any],
        *,
        api_base: str,
        api_key: str,
        timeout: int,
        request_id: str,
    ) -> dict[str, Any]:
        if not model_requests_enabled():
            raise _AnalysisError(DISABLED_MESSAGE)
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers['Authorization'] = f'Bearer {api_key}'
        response = requests.post(
            api_base,
            json=payload,
            headers=headers,
            timeout=(10, max(timeout, 30)),
        )
        if response.status_code != 200:
            raise _AnalysisError(f"HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise _AnalysisError("模型接口未返回有效 JSON") from None

    def _parse_message_payload(self, message: dict[str, Any]) -> dict[str, Any]:
        tool_calls = message.get("tool_calls") or []
        if tool_calls:
            for tool_call in tool_calls:
                function = tool_call.get("function") or tool_call
                if function.get("name") != self.TOOL_NAME:
                    continue
                parsed = _load_json_object(function.get("arguments") or "")
                if parsed:
                    return parsed
            return {}

        content = str(message.get("content") or "").strip()
        if not content:
            return {}
        return _load_json_object(content)

    def _normalize_analysis_json(
        self,
        payload: dict[str, Any],
        *,
        item: dict[str, Any],
        text: str,
    ) -> dict[str, Any]:
        title = str(payload.get("title", "") or "").strip() or self._derive_title(text)
        summary = str(payload.get("summary", "") or "").strip()
        tags = _normalize_tags(payload.get("tags"))
        keywords = _normalize_list(payload.get("searchable_keywords"))
        key_points = _normalize_list(payload.get("key_points"))
        suggested_category = str(payload.get("suggested_category", "") or "").strip() or "其他"
        content_kind = str(payload.get("content_kind", "") or "").strip() or "other"
        importance = str(payload.get("importance", "") or "").strip() or "normal"
        note_suggestion = str(payload.get("note_suggestion", "") or "").strip()
        next_action = str(payload.get("next_action", "") or "").strip()
        entity_summary = str(payload.get("entity_summary", "") or "").strip()
        confidence = payload.get("confidence", 0.5)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))

        normalized = {
            "title": title,
            "summary": summary,
            "tags": tags,
            "suggested_category": suggested_category,
            "content_kind": content_kind,
            "importance": importance,
            "confidence": confidence,
            "note_suggestion": note_suggestion,
            "searchable_keywords": keywords,
            "should_favorite": payload.get("should_favorite") is True,
            "should_pin": payload.get("should_pin") is True,
            "is_todo": payload.get("is_todo") is True,
            "key_points": key_points,
            "next_action": next_action,
            "entity_summary": entity_summary,
            "item_type": item.get("type", "text"),
            "source_kind": item.get("source_kind", "clipboard"),
            "content_preview": item.get("content_preview", ""),
        }
        return normalized

    def _format_result_text(self, analysis_json: dict[str, Any]) -> str:
        tags = "、".join(analysis_json.get("tags", [])) or "无"
        key_points = analysis_json.get("key_points", [])
        if key_points:
            key_points_text = "；".join(key_points[:3])
        else:
            key_points_text = "无"
        parts = [
            f"标题：{analysis_json.get('title', '')}",
            f"摘要：{analysis_json.get('summary', '')}",
            f"标签：{tags}",
            f"建议分类：{analysis_json.get('suggested_category', '')}",
            f"重要性：{analysis_json.get('importance', '')}",
            f"下一步：{analysis_json.get('next_action', '') or '无'}",
            f"要点：{key_points_text}",
        ]
        return "\n".join(parts)

    def _derive_title(self, text: str) -> str:
        compact = " ".join((text or "").split())
        if len(compact) <= 24:
            return compact or "未命名"
        return compact[:24].rstrip() + "…"

    def _error_result(
        self,
        item: dict[str, Any],
        error_text: str,
        status: str,
        *,
        requested_model: str = "",
        duration_ms: int = 0,
    ) -> MemoryAnalysisResult:
        return MemoryAnalysisResult(
            item_id=str(item.get("id", "")),
            provider=self.PROVIDER_NAME,
            requested_model=requested_model,
            actual_model="",
            tool_calls_supported=False,
            status=status,
            error_text=error_text,
            duration_ms=duration_ms,
            result_text="",
            analysis_json={},
        )
