from fastapi.testclient import TestClient

from app.main import app


def test_healthz_returns_ok_status() -> None:
    client = TestClient(app)

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_readyz_returns_ready_when_dependencies_are_available(monkeypatch) -> None:
    monkeypatch.setattr("app.main.check_readiness", lambda: None, raising=False)
    client = TestClient(app)

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "service": "ai-interior-api"}
    assert "/readyz" not in client.get("/openapi.json").json()["paths"]


def test_readyz_returns_not_ready_when_a_dependency_is_unavailable(monkeypatch) -> None:
    def fail_readiness_check() -> None:
        raise RuntimeError("dependency unavailable")

    monkeypatch.setattr("app.main.check_readiness", fail_readiness_check, raising=False)
    client = TestClient(app)

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
