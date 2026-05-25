import sys

import pytest

from app.core.config import get_settings


class FakeBoto3Client:
    def __init__(self) -> None:
        self.put_calls: list[dict] = []

    def put_object(self, **kwargs) -> None:
        self.put_calls.append(kwargs)

    def generate_presigned_url(self, ClientMethod: str, Params: dict, ExpiresIn: int) -> str:
        return f"https://signed.test/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"


class FakeBoto3Module:
    def client(self, *args, **kwargs) -> FakeBoto3Client:
        return FakeBoto3Client()


@pytest.fixture(autouse=True)
def isolate_test_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "boto3", FakeBoto3Module())
    monkeypatch.setenv("AI_INTERIOR_DAILY_FREE_QUOTA", "1")
    monkeypatch.setenv("AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND", "celery")
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()
