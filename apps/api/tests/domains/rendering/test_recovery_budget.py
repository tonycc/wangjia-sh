from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.domains.rendering.recovery_budget import (
    RecoveryBudgetError,
    frozen_call_cost_fen,
    quality_model_from_renderer_snapshot,
    recovery_action_costs,
    recovery_deadline_exceeded,
)


def _model(price: object) -> dict:
    return {"unit_price": price}


@pytest.mark.parametrize(
    ("price", "expected_fen"),
    [
        ("0.01", 1),
        (0.0101, 2),
        ({"per_image": 1}, 100),
        ({"per_image": "0.10", "currency": "CNY"}, 10),
    ],
)
def test_frozen_call_cost_rounds_up_to_fen(
    price: object,
    expected_fen: int,
) -> None:
    assert frozen_call_cost_fen(_model(price), role="primary") == expected_fen


@pytest.mark.parametrize(
    "price",
    [
        None,
        0,
        -1,
        True,
        {"per_input_token": "0.01"},
        {"per_image": 1, "currency": "USD"},
        {"per_image": 1, "currency": "CNY", "tax": 0.06},
    ],
)
def test_frozen_call_cost_fails_closed_for_ambiguous_price(price: object) -> None:
    with pytest.raises(RecoveryBudgetError):
        frozen_call_cost_fen(_model(price), role="primary")


def test_action_cost_includes_two_quality_calls_per_candidate() -> None:
    costs = recovery_action_costs(
        primary_model=_model({"per_image": "1.00"}),
        repair_model=_model({"per_image": "0.50"}),
        backup_model=_model({"per_image": "2.00"}),
        quality_model=_model({"per_image": "0.10"}),
    )

    assert costs.generation_fen == 120
    assert costs.repair_fen == 70
    assert costs.backup_fen == 220
    assert costs.quality_vlm_fen_per_candidate == 20


def test_deadline_uses_initial_generation_start_and_accepts_naive_sqlite_time() -> None:
    started_at = datetime(2026, 7, 28, 0, 0)

    assert not recovery_deadline_exceeded(
        started_at=started_at,
        deadline_seconds=60,
        now=datetime(2026, 7, 28, 0, 0, 59, tzinfo=UTC),
    )
    assert recovery_deadline_exceeded(
        started_at=started_at,
        deadline_seconds=60,
        now=datetime(2026, 7, 28, 0, 1, tzinfo=UTC),
    )


def test_deadline_rejects_missing_anchor() -> None:
    with pytest.raises(RecoveryBudgetError):
        recovery_deadline_exceeded(started_at=None, deadline_seconds=60)


def test_quality_model_is_read_from_frozen_renderer_snapshot() -> None:
    model = _model({"per_image": "0.1"})
    assert quality_model_from_renderer_snapshot(
        {"quality_vlm": {"model": model}}
    ) is model

    with pytest.raises(RecoveryBudgetError):
        quality_model_from_renderer_snapshot({"quality_vlm": {}})
