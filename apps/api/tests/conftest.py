import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def isolate_test_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AI_INTERIOR_DAILY_FREE_QUOTA", "1")
    monkeypatch.setenv("AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND", "noop")
    monkeypatch.setenv("AI_INTERIOR_ADMIN_API_TOKEN", "local-admin-token")
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()
