import pytest

from app.domains.rendering.schemas import RenderJobStatus
from app.domains.rendering.state_machine import (
    InvalidRenderJobStatusTransitionError,
    can_transition_render_job,
    ensure_render_job_transition_allowed,
)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (RenderJobStatus.CREATED, RenderJobStatus.PLAN_RESOLVED),
        (RenderJobStatus.PLAN_RESOLVED, RenderJobStatus.STRUCTURE_READY),
        (RenderJobStatus.STRUCTURE_READY, RenderJobStatus.QUEUED),
        (RenderJobStatus.QUEUED, RenderJobStatus.RENDERING),
        (RenderJobStatus.RENDERING, RenderJobStatus.PARTIAL_READY),
        (RenderJobStatus.RENDERING, RenderJobStatus.SUCCEEDED),
        (RenderJobStatus.RENDERING, RenderJobStatus.FAILED),
        (RenderJobStatus.PARTIAL_READY, RenderJobStatus.SUCCEEDED),
        (RenderJobStatus.PARTIAL_READY, RenderJobStatus.FAILED),
        (RenderJobStatus.CREATED, RenderJobStatus.EXPIRED),
        (RenderJobStatus.PLAN_RESOLVED, RenderJobStatus.EXPIRED),
        (RenderJobStatus.STRUCTURE_READY, RenderJobStatus.EXPIRED),
        (RenderJobStatus.QUEUED, RenderJobStatus.EXPIRED),
        (RenderJobStatus.RENDERING, RenderJobStatus.EXPIRED),
        (RenderJobStatus.PARTIAL_READY, RenderJobStatus.EXPIRED),
    ],
)
def test_render_job_status_allows_defined_transitions(
    current: RenderJobStatus,
    target: RenderJobStatus,
) -> None:
    assert can_transition_render_job(current, target) is True
    ensure_render_job_transition_allowed(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (RenderJobStatus.SUCCEEDED, RenderJobStatus.RENDERING),
        (RenderJobStatus.FAILED, RenderJobStatus.SUCCEEDED),
        (RenderJobStatus.EXPIRED, RenderJobStatus.RENDERING),
        (RenderJobStatus.CREATED, RenderJobStatus.SUCCEEDED),
    ],
)
def test_render_job_status_rejects_invalid_transitions(
    current: RenderJobStatus,
    target: RenderJobStatus,
) -> None:
    assert can_transition_render_job(current, target) is False

    with pytest.raises(InvalidRenderJobStatusTransitionError):
        ensure_render_job_transition_allowed(current, target)
