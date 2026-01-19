import os
from typing import Any

import httpx


class AIClientError(RuntimeError):
    pass


class AIClient:
    def explain(self, context: dict[str, Any]) -> tuple[str, str]:
        raise NotImplementedError


class MockAIClient(AIClient):
    def explain(self, context: dict[str, Any]) -> tuple[str, str]:
        amount = context.get("amount_match", "unknown")
        date_gap = context.get("date_distance_days", "unknown")
        return (
            "Based on the deterministic match signals, the amount match is "
            f"{amount} and the date gap is {date_gap} days. "
            "This suggests a reasonable candidate for reconciliation.",
            "medium",
        )


class OpenAIClient(AIClient):
    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._model = model

    def explain(self, context: dict[str, Any]) -> tuple[str, str]:
        prompt = (
            "Explain why this invoice likely matches this bank transaction. "
            "Use 2-6 sentences and add a short confidence label.\n\n"
            f"Context: {context}"
        )
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
        try:
            response = httpx.post(
                f"{self._base_url}/chat/completions",
                json=payload,
                headers=headers,
                timeout=10,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return content.strip(), "ai"
        except Exception as exc:  # pragma: no cover - fallback handles this
            raise AIClientError(str(exc)) from exc


def get_ai_client() -> AIClient:
    provider = os.getenv("AI_PROVIDER", "mock").lower()
    if provider == "openai":
        api_key = os.getenv("AI_API_KEY")
        if not api_key:
            raise AIClientError("AI_API_KEY is required for OpenAI provider.")
        base_url = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
        model = os.getenv("AI_MODEL", "gpt-4o-mini")
        return OpenAIClient(api_key, base_url, model)
    return MockAIClient()
