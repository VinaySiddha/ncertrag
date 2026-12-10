"""Model-agnostic LLM Router supporting Cloud APIs, Local Ollama, and offline fallback."""

from __future__ import annotations

import json
from typing import TypeVar

import httpx
from pydantic import BaseModel

from ncert_platform.core.config import get_settings

T = TypeVar("T", bound=BaseModel)


class LLMRouter:
    """Routes structured JSON generation to configured Cloud LLM or Local Ollama."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[T],
    ) -> tuple[T | None, str]:
        """Attempt Cloud -> Ollama -> None (caller falls back to deterministic template)."""
        if self.settings.cloud_llm_api_key:
            if self.settings.cloud_llm_provider == "gemini":
                parsed = await self._call_gemini(system_prompt, user_prompt, schema_model)
                if parsed is not None:
                    return parsed, f"gemini:{self.settings.cloud_llm_model}"
            elif self.settings.cloud_llm_provider == "openai":
                parsed = await self._call_openai(system_prompt, user_prompt, schema_model)
                if parsed is not None:
                    return parsed, f"openai:{self.settings.cloud_llm_model}"

        parsed = await self._call_ollama(system_prompt, user_prompt, schema_model)
        if parsed is not None:
            return parsed, f"ollama:{self.settings.ollama_small_model}"

        return None, "deterministic_template"

    async def _call_gemini(
        self, system_prompt: str, user_prompt: str, schema_model: type[T]
    ) -> T | None:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.cloud_llm_model}:generateContent?key={self.settings.cloud_llm_api_key}"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.3,
            },
        }
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return schema_model.model_validate_json(text)
        except Exception:
            return None
        return None

    async def _call_openai(
        self, system_prompt: str, user_prompt: str, schema_model: type[T]
    ) -> T | None:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.settings.cloud_llm_api_key}"}
        payload = {
            "model": self.settings.cloud_llm_model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
        }
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    text = resp.json()["choices"][0]["message"]["content"]
                    return schema_model.model_validate_json(text)
        except Exception:
            return None
        return None

    async def _call_ollama(
        self, system_prompt: str, user_prompt: str, schema_model: type[T]
    ) -> T | None:
        url = f"{self.settings.ollama_base_url.rstrip('/')}/api/generate"
        payload = {
            "model": self.settings.ollama_small_model,
            "system": system_prompt,
            "prompt": user_prompt,
            "format": "json",
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    raw = resp.json().get("response", "")
                    if raw:
                        return schema_model.model_validate(json.loads(raw))
        except Exception:
            return None
        return None
