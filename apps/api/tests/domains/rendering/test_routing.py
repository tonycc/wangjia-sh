from __future__ import annotations

import pytest

from app.core.config import Settings
from app.domains.rendering.routing import (
    RenderPipelineRoute,
    RenderPipelineUnavailableError,
    is_recoverable_pbr_failure,
    resolve_new_job_render_pipeline,
)


def test_default_new_job_route_is_ai() -> None:
    assert resolve_new_job_render_pipeline(Settings()) is RenderPipelineRoute.AI


def test_pbr_route_requires_deployment_capability() -> None:
    with pytest.raises(RenderPipelineUnavailableError, match="pbr_base_pipeline_enabled"):
        resolve_new_job_render_pipeline(Settings(render_pipeline="pbr"))


def test_pbr_route_is_available_when_deployment_capability_is_enabled() -> None:
    settings = Settings(render_pipeline="pbr", pbr_base_pipeline_enabled=True)

    assert resolve_new_job_render_pipeline(settings) is RenderPipelineRoute.PBR


@pytest.mark.parametrize(
    "code",
    ["pre_render_gate_failed", "timeout", "quality_gate_failed", "unsupported"],
)
def test_only_explicit_pbr_operational_failures_are_recoverable(code: str) -> None:
    assert is_recoverable_pbr_failure(code) is True


@pytest.mark.parametrize(
    "code",
    [
        "fencing_failed",
        "attempt_create_conflict",
        "input_hash_mismatch",
        "output_package_hash_mismatch",
        "unknown_failure",
    ],
)
def test_integrity_and_unknown_pbr_failures_are_not_recoverable(code: str) -> None:
    assert is_recoverable_pbr_failure(code) is False
