import pytest

from app.domains.rendering.quality_gate import (
    QUALITY_MODE_ENFORCE,
    QUALITY_MODE_OFF,
    QUALITY_MODE_SHADOW,
    QualityGateConfigError,
    build_quality_gate_snapshot,
    quality_gate_modes_from_renderer_snapshot,
)


def test_new_snapshot_keeps_q0_q1_enforced() -> None:
    snapshot = build_quality_gate_snapshot(
        q2_mode=QUALITY_MODE_OFF,
        q3_mode=QUALITY_MODE_SHADOW,
    )

    assert snapshot == {
        "config_version": "quality-gate-v1",
        "q0_mode": QUALITY_MODE_ENFORCE,
        "q1_mode": QUALITY_MODE_ENFORCE,
        "q2_mode": QUALITY_MODE_OFF,
        "q3_mode": QUALITY_MODE_SHADOW,
    }


def test_legacy_renderer_snapshot_preserves_all_enforce_behavior() -> None:
    modes = quality_gate_modes_from_renderer_snapshot({"version": "render-config-v1"})

    assert modes.q0 == QUALITY_MODE_ENFORCE
    assert modes.q1 == QUALITY_MODE_ENFORCE
    assert modes.q2 == QUALITY_MODE_ENFORCE
    assert modes.q3 == QUALITY_MODE_ENFORCE


def test_invalid_frozen_gate_fails_closed() -> None:
    with pytest.raises(QualityGateConfigError):
        quality_gate_modes_from_renderer_snapshot(
            {
                "quality_gate": {
                    "config_version": "quality-gate-v1",
                    "q0_mode": "off",
                    "q1_mode": "enforce",
                    "q2_mode": "shadow",
                    "q3_mode": "shadow",
                }
            }
        )
