"""Keep the test suite hermetic: never call a live LLM configured in a local .env."""

import pytest


@pytest.fixture(autouse=True)
def _no_live_llm(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "false")
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    from app.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
