from fastapi.testclient import TestClient

from app.core.storage import StorageBackendError, StorageDownload, StorageObjectNotFoundError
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


def test_storage_proxy_reads_private_objects_and_maps_backend_errors(monkeypatch) -> None:
    monkeypatch.setattr("app.main.build_storage", lambda _settings: FakeStorage(), raising=False)
    client = TestClient(app)

    response = client.get("/storage/renders/scene.webp")

    assert response.status_code == 200
    assert response.content == b"private-image"
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["content-length"] == "13"
    assert client.get("/storage/missing.webp").status_code == 404
    assert client.get("/storage/backend-error.webp").status_code == 502
    assert client.get("/storage/%2E%2E/secret").status_code == 404
