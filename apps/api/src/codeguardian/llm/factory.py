from __future__ import annotations

from codeguardian.core.config import Settings
from codeguardian.db.session import Database
from codeguardian.llm.providers import FakeLLMClient, GeminiClient, LLMProvider
from codeguardian.llm.service import LLMService


def build_provider(settings: Settings) -> LLMProvider | None:
    provider = settings.llm_provider
    if provider == "gemini":
        return GeminiClient(settings.gemini_api_key or "", settings.env)
    if provider == "fake":
        return FakeLLMClient()
    return None


def build_llm(
    settings: Settings, db: Database, provider: LLMProvider | None = None
) -> LLMService | None:
    provider = provider or build_provider(settings)
    return LLMService(provider, db, settings) if provider is not None else None
