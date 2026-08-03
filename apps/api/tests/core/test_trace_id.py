import json
from types import SimpleNamespace
from uuid import UUID

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import log_event, trace_context
from app.main import app
from app.workers import tasks as worker_tasks


def test_trace_id_header_is_echoed_when_provided() -> None:
    client = TestClient(app)

    response = client.get("/healthz", headers={"X-Trace-Id": "trace-manual-001"})

    assert response.status_code == 200
    assert response.headers["X-Trace-Id"] == "trace-manual-001"


def test_trace_id_header_is_generated_when_missing() -> None:
    client = TestClient(app)

    response = client.get("/healthz")

    assert response.status_code == 200
    generated_trace_id = response.headers["X-Trace-Id"]
    UUID(generated_trace_id)


def test_internal_metrics_returns_process_health_and_counters() -> None:
    client = TestClient(app)
    client.get("/healthz")

    response = client.get("/internal/metrics")

    assert response.status_code == 200
    payload = response.json()
    assert payload["process"]["healthy"] is True
    assert payload["process"]["uptime_seconds"] >= 0
    assert payload["http"]["requests_total"] >= 1
    assert payload["worker"]["jobs_total"] >= 0
    assert "render" in payload["queues"]


def test_log_event_outputs_json_with_trace_context(caplog) -> None:
    caplog.set_level("INFO", logger="app.observability")

    with trace_context("trace-log-001"):
        log_event(
            "render.stage.start",
            render_job_id="job-001",
            user_id="user-001",
            duration_ms=12,
            error_code=None,
            stage="mock-render",
        )

    payload = json.loads(caplog.records[-1].message)
    assert payload["trace_id"] == "trace-log-001"
    assert payload["render_job_id"] == "job-001"
    assert payload["user_id"] == "user-001"
    assert payload["event"] == "render.stage.start"
    assert payload["duration_ms"] == 12
    assert payload["error_code"] is None
    assert payload["stage"] == "mock-render"


def test_worker_task_logs_start_and_finish_events(monkeypatch) -> None:
    events: list[dict] = []

    class FakeSession:
        def get(self, _model, _job_id: str):
            return SimpleNamespace(
                tenant_id="tenant-1",
                renderer_config_snapshot_json={
                    "version": "render-config-v1",
                    "model": {"config_id": "model-1"},
                    "control_map_style": "solid",
                    "furniture_control_style": "semantic_footprint_v1",
                    "render_mode": "edit",
                    "size_contract": {
                        "logical_viewport": [960, 1280],
                        "provider_input": [960, 1280],
                        "requested_output": [960, 1280],
                        "resize_policy_version": "resize-policy-v1",
                    },
                },
            )

        def close(self) -> None:
            return None

    class FakePipeline:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs

        def run(self, job_id: str) -> None:
            assert job_id == "job-001"

    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(worker_tasks, "RenderPipeline", FakePipeline)
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: None)
    monkeypatch.setattr(
        worker_tasks,
        "get_render_job_tenant_id",
        lambda db_session, job_id: "tenant-1",
    )
    monkeypatch.setattr(
        worker_tasks,
        "build_renderer_from_frozen_snapshot",
        lambda db_session, tenant_id, snapshot: None,
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda db_session, tenant_id=None: Settings(),
    )
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda settings: None)
    monkeypatch.setattr(
        worker_tasks,
        "log_event",
        lambda event, **kwargs: events.append({"event": event, **kwargs}),
    )

    worker_tasks.process_render_job.run("job-001")

    assert [event["event"] for event in events] == [
        "worker.render_job.start",
        "worker.render_job.finish",
    ]
    assert {event["render_job_id"] for event in events} == {"job-001"}
    assert events[1]["duration_ms"] >= 0
