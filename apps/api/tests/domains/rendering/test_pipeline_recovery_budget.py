from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from app.domains.rendering import candidate_first_execute, candidate_orchestrator
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.recovery_contracts import (
    RECOVERY_MODE_EXECUTE,
    RecoveryPolicyV1,
)
from app.integrations.ai_render.base import AiRenderResult


def _hash(letter: str) -> str:
    return letter * 64


def _model(price: object) -> dict[str, object]:
    return {"unit_price": price}


def test_pipeline_wires_frozen_action_costs_and_generation_deadline(
    monkeypatch,
) -> None:
    started_at = datetime(2026, 7, 28, 8, 0, tzinfo=UTC)
    deadline_inputs: dict[str, object] = {}
    execute_inputs: dict[str, object] = {}

    def fake_deadline_check(*, started_at, deadline_seconds):
        deadline_inputs.update(
            started_at=started_at,
            deadline_seconds=deadline_seconds,
        )
        return False

    def fake_execute(**kwargs):
        execute_inputs.update(kwargs)
        assert kwargs["recovery_deadline_exceeded"]() is False
        return SimpleNamespace(
            outcome="selected",
            selected_candidate_id="candidate-a",
        )

    monkeypatch.setattr(
        "app.domains.rendering.recovery_budget.recovery_deadline_exceeded",
        fake_deadline_check,
    )
    monkeypatch.setattr(
        candidate_orchestrator,
        "CandidateOrchestrator",
        lambda *args, **kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(
        candidate_first_execute,
        "run_candidate_first_execute",
        fake_execute,
    )

    renderer_snapshot = {
        "model": _model({"per_image": "1.00", "currency": "CNY"}),
        "repair_model": _model({"per_image": "0.50"}),
        "backup_model": _model({"per_image": "2.00"}),
        "quality_vlm": {"model": _model({"per_image": "0.10"})},
    }
    scene = SimpleNamespace(
        render_job=SimpleNamespace(
            tenant_id="tenant-d6a",
            renderer_config_snapshot_json=renderer_snapshot,
        )
    )
    generation_attempt = SimpleNamespace(started_at=started_at)
    result = AiRenderResult(
        image_url="https://assets.test/a.png",
        image_bytes=b"a",
        width=100,
        height=100,
        provider_request_id="provider-a",
    )
    pipeline = SimpleNamespace(
        db_session=object(),
        backup_renderer=object(),
        _store_generation_candidate=lambda *args, **kwargs: "candidate-a",
        _run_candidate_quality_sync=lambda *args, **kwargs: None,
        _evaluate_candidate_verdict=lambda *args, **kwargs: SimpleNamespace(),
        _build_candidate_repair_region=lambda *args, **kwargs: None,
        _evaluate_candidate_after_sync=lambda *args, **kwargs: SimpleNamespace(),
        _run_paid_repair=lambda *args, **kwargs: "candidate-b",
        _run_paid_regenerate=lambda *args, **kwargs: "candidate-a2",
        _compare_candidates_ab=lambda *args, **kwargs: SimpleNamespace(),
        _select_winning_candidate=lambda *args, **kwargs: "selected-url",
    )
    policy = RecoveryPolicyV1(
        mode=RECOVERY_MODE_EXECUTE,
        max_total_cost_fen=500,
        deadline_seconds=300,
        quality_admission_decision="GO",
        quality_admission_record_hash=_hash("1"),
        quality_policy_hash=_hash("2"),
        quality_model_config_hash=_hash("3"),
        primary_model_config_hash=_hash("4"),
        repair_model_config_hash=_hash("5"),
        backup_model_config_hash=_hash("6"),
    )

    selected = RenderPipeline._finalize_scene_candidate_first(
        pipeline,
        scene,
        "claim-token",
        result.image_url,
        result,
        asset_quality_context=None,
        generation_attempt=generation_attempt,
        generation_result=result,
        policy=(policy, _hash("p")),
    )

    assert selected == "selected-url"
    assert execute_inputs["generation_cost_fen"] == 120
    assert execute_inputs["repair_cost_fen"] == 70
    assert execute_inputs["backup_cost_fen"] == 220
    assert execute_inputs["budget_remaining_fen"] == 500
    assert execute_inputs["backup_available"] is True
    assert deadline_inputs == {
        "started_at": started_at,
        "deadline_seconds": 300,
    }
