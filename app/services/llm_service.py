from __future__ import annotations

import json

import httpx

from app.core.config import settings


class LLMUnavailableError(RuntimeError):
    pass


class GeminiService:
    def __init__(self) -> None:
        self.api_key = settings.GEMINI_API_KEY
        self.model = settings.GEMINI_MODEL

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def _url(self) -> str:
        return (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )

    async def generate_json(self, prompt: str) -> dict:
        if not self.enabled:
            raise LLMUnavailableError("Gemini API key is not configured")

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }

        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(self._url(), json=payload)
            response.raise_for_status()
            data = response.json()

        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, json.JSONDecodeError) as exc:
            raise LLMUnavailableError("Gemini returned an invalid JSON payload") from exc

    async def generate_text(self, prompt: str) -> str:
        if not self.enabled:
            raise LLMUnavailableError("Gemini API key is not configured")

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }

        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(self._url(), json=payload)
            response.raise_for_status()
            data = response.json()

        try:
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (KeyError, IndexError) as exc:
            raise LLMUnavailableError("Gemini returned an invalid text payload") from exc
