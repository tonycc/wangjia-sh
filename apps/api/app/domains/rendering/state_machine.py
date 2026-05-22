from app.domains.rendering.schemas import RenderJobStatus

TERMINAL_RENDER_JOB_STATUSES = frozenset(
    {
        RenderJobStatus.SUCCEEDED,
        RenderJobStatus.FAILED,
        RenderJobStatus.EXPIRED,
    }
)

ACTIVE_RENDER_JOB_STATUSES = frozenset(
    status for status in RenderJobStatus if status not in TERMINAL_RENDER_JOB_STATUSES
)

ALLOWED_RENDER_JOB_TRANSITIONS = frozenset(
    {
        (RenderJobStatus.CREATED, RenderJobStatus.PLAN_RESOLVED),
        (RenderJobStatus.PLAN_RESOLVED, RenderJobStatus.STRUCTURE_READY),
        (RenderJobStatus.STRUCTURE_READY, RenderJobStatus.QUEUED),
        (RenderJobStatus.STRUCTURE_READY, RenderJobStatus.RENDERING),
        (RenderJobStatus.QUEUED, RenderJobStatus.RENDERING),
        (RenderJobStatus.RENDERING, RenderJobStatus.PARTIAL_READY),
        (RenderJobStatus.RENDERING, RenderJobStatus.SUCCEEDED),
        (RenderJobStatus.RENDERING, RenderJobStatus.FAILED),
        (RenderJobStatus.PARTIAL_READY, RenderJobStatus.RENDERING),
        (RenderJobStatus.PARTIAL_READY, RenderJobStatus.SUCCEEDED),
        (RenderJobStatus.PARTIAL_READY, RenderJobStatus.FAILED),
        (RenderJobStatus.FAILED, RenderJobStatus.RENDERING),
    }
    | {(status, RenderJobStatus.EXPIRED) for status in ACTIVE_RENDER_JOB_STATUSES}
)


class InvalidRenderJobStatusTransitionError(Exception):
    pass


def can_transition_render_job(
    current: RenderJobStatus,
    target: RenderJobStatus,
) -> bool:
    return (current, target) in ALLOWED_RENDER_JOB_TRANSITIONS


def ensure_render_job_transition_allowed(
    current: RenderJobStatus,
    target: RenderJobStatus,
) -> None:
    if not can_transition_render_job(current, target):
        raise InvalidRenderJobStatusTransitionError(f"{current.value} -> {target.value}")
