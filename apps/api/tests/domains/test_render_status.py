from app.domains.rendering.schemas import RenderJobStatus


def test_render_job_status_values_are_stable_and_ordered() -> None:
    assert [status.value for status in RenderJobStatus] == [
        "CREATED",
        "PLAN_RESOLVED",
        "STRUCTURE_READY",
        "QUEUED",
        "RENDERING",
        "PARTIAL_READY",
        "SUCCEEDED",
        "FAILED",
        "EXPIRED",
    ]
