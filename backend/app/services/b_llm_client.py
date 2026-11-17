"""B-owned model client. Uses httpx only; no new dependency is introduced.

Any failure is raised as PlannerError so C's execute_run marks the run failed.
B never retries, writes business state, or publishes versions.
"""
from __future__ import annotations

import json
import os
from typing import Any

import httpx

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_TIMEOUT_SECONDS = 45.0


class PlannerError(RuntimeError):
    """B-side failure with a clear reason; C owns status publication."""


class DeepSeekClient:
    """Minimal OpenAI-compatible chat client with JSON output."""

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 timeout: float | None = None, base_url: str | None = None):
        self.api_key = (api_key if api_key is not None else os.getenv("DEEPSEEK_API_KEY", "")).strip()
        self.model = (model or os.getenv("DEEPSEEK_MODEL") or DEFAULT_MODEL).strip()
        self.timeout = float(timeout if timeout is not None
                             else os.getenv("B_LLM_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)
        self.base_url = (base_url or os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")

    def chat_json(self, system: str, user: str) -> dict[str, Any]:
        if not self.api_key:
            raise PlannerError("未配置 DEEPSEEK_API_KEY，无法调用真实模型")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "temperature": 0.2,
            "max_tokens": 6000,
            "stream": False,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=httpx.Timeout(self.timeout, connect=5.0),
            )
        except httpx.HTTPError as error:
            raise PlannerError(f"模型服务连接失败：{type(error).__name__}") from error
        if response.status_code != 200:
            raise PlannerError(f"模型服务返回 HTTP {response.status_code}")
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise PlannerError("模型返回格式错误，无法解析为 JSON") from error
        if not isinstance(parsed, dict):
            raise PlannerError("模型返回格式错误，顶层应为对象")
        return parsed

    def chat_text(self, system: str, user: str) -> str:
        """Free-text completion (no JSON envelope), used for interpretation."""
        if not self.api_key:
            raise PlannerError("未配置 DEEPSEEK_API_KEY，无法调用真实模型")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.3,
            "max_tokens": 2000,
            "stream": False,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=httpx.Timeout(self.timeout, connect=5.0),
            )
        except httpx.HTTPError as error:
            raise PlannerError(f"模型服务连接失败：{type(error).__name__}") from error
        if response.status_code != 200:
            raise PlannerError(f"模型服务返回 HTTP {response.status_code}")
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise PlannerError("模型返回格式错误，无法解析为文本") from error
        if not isinstance(content, str) or not content.strip():
            raise PlannerError("模型返回空解读")
        return content.strip()
