import pytest

from app.core.config import Settings
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import (
    RecoveryConfigError,
    build_recovery_policy_snapshot,
)
from app.domains.rendering.recovery_contracts import canonical_recovery_sha256


def _hash(letter: str) -> str:
    return letter * 64


def _model(protocol: str = "ali_multimodal") -> dict[str, object]:
    return {
        "config_id": f"{protocol}-model",
        "protocol": protocol,
        "model": "wan2.7-image-pro",
        "params": {"unit_price": {"per_image": 1}},
        "unit_price": {"per_image": 1},
    }


def _quality_vlm() -> dict[str, object]:
    return {
        "config_version": "quality-vlm-config-v1",
        "policy_version": "q3-semantic-shadow-v3",
        "status": "ready",
        "model": {
            "config_id": "quality-model",
            "protocol": "ali_multimodal",
            "model": "qwen3.6-flash",
            "params": {"unit_price": {"per_image": 1}},
            "unit_price": {"per_image": 1},
        },
        "capabilities": {
            "supports_multi_image": True,
            "supports_structured_json": True,
            "max_images": 4,
            "max_pixels_per_image": 1048576,
            "region": "cn-beijing",
        },
    }


def _execute_settings(
    *,
    quality_vlm: dict[str, object],
    **updates: object,
) -> Settings:
    quality_policy_hash = canonical_recovery_sha256(
        {
            "config_version": quality_vlm["config_version"],
            "policy_version": quality_vlm["policy_version"],
            "capabilities": quality_vlm["capabilities"],
        }
    )
    quality_model_hash = canonical_recovery_sha256(quality_vlm["model"])
    values: dict[str, object] = {
        "render_quality_q3_mode": "enforce",
        "render_recovery_mode": "execute",
        "render_recovery_max_total_cost_fen": 100,
        "render_recovery_deadline_seconds": 60,
        "render_recovery_quality_admission_decision": "GO",
        "render_recovery_quality_admission_record_hash": _hash("a"),
        "render_recovery_quality_policy_hash": quality_policy_hash,
        "render_recovery_quality_model_config_hash": quality_model_hash,
    }
    values.update(updates)
    return Settings(**values)


def test_default_off_policy_is_frozen_without_execute_preflight() -> None:
    quality_vlm = {"status": "disabled"}
    snapshot = build_recovery_policy_snapshot(
        Settings(),
        primary_model=_model("openai_images"),
        repair_model=None,
        backup_model=None,
        quality_vlm=quality_vlm,
    )
    assert snapshot["mode"] == "off"
    assert len(snapshot["policy_hash"]) == 64


def test_execute_preflight_requires_matching_quality_evidence() -> None:
    quality_vlm = _quality_vlm()
    settings = _execute_settings(quality_vlm=quality_vlm)
    snapshot = build_recovery_policy_snapshot(
        settings,
        primary_model=_model(),
        repair_model=_model(),
        backup_model=None,
        quality_vlm=quality_vlm,
    )
    assert snapshot["mode"] == "execute"

    mismatched = _execute_settings(
        quality_vlm=quality_vlm,
        render_recovery_quality_model_config_hash=_hash("f"),
    )
    with pytest.raises(RecoveryConfigError) as error:
        build_recovery_policy_snapshot(
            mismatched,
            primary_model=_model(),
            repair_model=_model(),
            backup_model=None,
                quality_vlm=quality_vlm,
        )
    assert error.value.error_code == error_codes.SYSTEM_RECOVERY_POLICY_INVALID


def test_execute_with_q3_shadow_does_not_require_quality_admission() -> None:
    snapshot = build_recovery_policy_snapshot(
        Settings(
            render_quality_q3_mode="shadow",
            render_recovery_mode="execute",
            render_recovery_max_total_cost_fen=100,
            render_recovery_deadline_seconds=60,
        ),
        primary_model=_model(),
        repair_model=_model(),
        backup_model=None,
        quality_vlm={"status": "disabled"},
    )

    assert snapshot["mode"] == "execute"
    assert snapshot["q3_required"] is False


def test_execute_preflight_rejects_mask_seed() -> None:
    quality_vlm = _quality_vlm()
    settings = _execute_settings(quality_vlm=quality_vlm)
    repair = _model()
    repair["params"] = {"extra_parameters": {"seed": 1}}
    with pytest.raises(RecoveryConfigError) as mask_seed_error:
        build_recovery_policy_snapshot(
            settings,
            primary_model=_model(),
            repair_model=repair,
            backup_model=None,
            quality_vlm=quality_vlm,
        )
    assert mask_seed_error.value.error_code == error_codes.CAPABILITY_RECOVERY_ACTION_UNSUPPORTED


def test_execute_preflight_rejects_token_price_without_usage_bound() -> None:
    quality_vlm = _quality_vlm()
    settings = _execute_settings(quality_vlm=quality_vlm)
    primary = _model()
    primary["unit_price"] = {"per_input_token": "0.0001"}

    with pytest.raises(RecoveryConfigError) as error:
        build_recovery_policy_snapshot(
            settings,
            primary_model=primary,
            repair_model=_model(),
            backup_model=None,
            quality_vlm=quality_vlm,
        )

    assert error.value.error_code == error_codes.SYSTEM_RECOVERY_POLICY_INVALID


def test_execute_preflight_accepts_token_price_with_frozen_call_cap() -> None:
    quality_vlm = _quality_vlm()
    quality_model = quality_vlm["model"]
    assert isinstance(quality_model, dict)
    quality_model["unit_price"] = {
        "currency": "CNY",
        "per_input_token": "0.0000012",
        "per_output_token": "0.0000072",
        "pricing_version": "test-token-v1",
    }
    params = quality_model["params"]
    assert isinstance(params, dict)
    params.update(
        {
            "unit_price": quality_model["unit_price"],
            "max_call_cost_fen": 100,
        }
    )
    settings = _execute_settings(quality_vlm=quality_vlm)

    snapshot = build_recovery_policy_snapshot(
        settings,
        primary_model=_model(),
        repair_model=_model(),
        backup_model=None,
        quality_vlm=quality_vlm,
    )

    assert snapshot["mode"] == "execute"
