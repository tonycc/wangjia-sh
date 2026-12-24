from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.storage import StorageBackendError, StorageDownload, StorageObjectNotFoundError
from app.core.storage_signing import sign_storage_url
from app.main import app


class FakeStreamingBody:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 65536):
        yield self.data

    def close(self) -> None:
        self.closed = True


class FakeStorage:
    def open_object(self, path: str) -> StorageDownload:
        if path == "missing.webp":
            raise StorageObjectNotFoundError(path)
        if path == "backend-error.webp":
            raise StorageBackendError(path)
        body = FakeStreamingBody(b"private-image")
        return StorageDownload(body=body, content_type="image/webp", content_length=13)


def _signed(path: str) -> str:
    settings = get_settings()
    return sign_storage_url(
        f"http://testserver{path}",
        settings.jwt_secret_key,
        settings.storage_url_expire_seconds,
    ).removeprefix("http://testserver")


def test_storage_proxy_reads_signed_urls_and_maps_backend_errors(monkeypatch) -> None:
    monkeypatch.setattr("app.main.build_storage", lambda _settings: FakeStorage(), raising=False)
    client = TestClient(app)

    response = client.get(_signed("/storage/renders/scene.webp"))

    assert response.status_code == 200
    assert response.content == b"private-image"
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["content-length"] == "13"
    assert client.get(_signed("/storage/missing.webp")).status_code == 404
    assert client.get(_signed("/storage/backend-error.webp")).status_code == 502
    assert client.get(_signed("/storage/%2E%2E/secret")).status_code == 404


def test_storage_proxy_rejects_unsigned_request(monkeypatch) -> None:
    monkeypatch.setattr("app.main.build_storage", lambda _settings: FakeStorage(), raising=False)
    client = TestClient(app)
    assert client.get("/storage/renders/scene.webp").status_code == 403


def test_storage_proxy_rejects_tampered_signature(monkeypatch) -> None:
    monkeypatch.setattr("app.main.build_storage", lambda _settings: FakeStorage(), raising=False)
    client = TestClient(app)
    url = _signed("/storage/renders/scene.webp")
    tampered = url.replace(url[-8:], "deadbeef")
    assert client.get(tampered).status_code == 403


def test_storage_proxy_rejects_expired_signature(monkeypatch) -> None:
    monkeypatch.setattr("app.main.build_storage", lambda _settings: FakeStorage(), raising=False)
    settings = get_settings()
    expired_url = sign_storage_url(
        "http://testserver/storage/renders/scene.webp",
        settings.jwt_secret_key,
        -901,
    ).removeprefix("http://testserver")
    client = TestClient(app)
    assert client.get(expired_url).status_code == 403
