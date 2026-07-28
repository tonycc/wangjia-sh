from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import d6c_admission_readiness as readiness

API_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = API_ROOT / "eval/manifests/stage-c-recovery-execute-v1.json"
ADMISSION_PROFILE = (
    API_ROOT / "eval/policies/d6c-controlled-manual-review-v1.json"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_input_documents(tmp_path: Path) -> tuple[Path, Path]:
    inputs = tmp_path / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    calibration_summary = inputs / "calibration-summary.json"
    calibration_summary.write_text(
        json.dumps(
            {
                "schema_version": "stage-c-recovery-calibration-summary-v1",
                "calibration_verdict": "EXTEND",
                "frozen_inputs": {"output_count": 39},
                "coverage": {
                    "missing_required_problem_groups": ["camera_perspective_drift"],
                    "local_repair_candidate_count": 0,
                },
                "operations": {"cost": {"unknown_cost_attempts": 1}},
                "blockers": ["holdout_not_run"],
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    conservative_replay = inputs / "conservative-replay.json"
    conservative_replay.write_text(
        json.dumps(
            {
                "schema_version": "stage-c-recovery-conservative-replay-v1",
                "internal_rehearsal_gate": {
                    "scope": "internal_rehearsal_only",
                    "verdict": "PASS",
                    "ready_for_holdout": False,
                    "stage_c_admission_decision": "EXTEND",
                },
                "policy": {
                    "recommendation_scope": "operational_disposition_only",
                },
                "recommendation_counts": {
                    "AUTO_ACCEPT_PRIMARY": 8,
                    "MANUAL_REVIEW": 31,
                    "STABLE_FAILURE": 0,
                },
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return calibration_summary, conservative_replay


def _write_report(tmp_path: Path, **overrides: object) -> dict:
    calibration_summary, conservative_replay = _write_input_documents(tmp_path)
    arguments: dict[str, object] = {
        "manifest_path": MANIFEST,
        "calibration_summary_path": calibration_summary,
        "conservative_replay_path": conservative_replay,
        "admission_profile_path": ADMISSION_PROFILE,
        "expected_manifest_sha256": _sha256(MANIFEST),
        "expected_calibration_summary_sha256": _sha256(calibration_summary),
        "expected_conservative_replay_sha256": _sha256(conservative_replay),
        "expected_admission_profile_sha256": _sha256(ADMISSION_PROFILE),
        "output_path": tmp_path / "evidence/readiness.json",
    }
    arguments.update(overrides)
    return readiness.write_readiness_report(**arguments)


def test_blocked_evidence_stops_before_any_paid_run(tmp_path: Path) -> None:
    report = _write_report(tmp_path)

    assert report["schema_version"] == readiness.READINESS_SCHEMA
    assert report["conclusion"] == "BLOCKED_BEFORE_PAID_RUN"
    assert report["execution_effect"] == {
        "provider_calls_made": 0,
        "paid_outputs_generated": 0,
        "supplier_cost_cny": 0,
        "images_generated": 0,
    }
    assert report["fixed_set"]["case_count"] == 18
    assert report["fixed_set"]["output_count"] == 54
    assert report["fixed_set"]["split_output_counts"] == {
        "calibration": 39,
        "holdout": 15,
    }
    assert report["current_calibration"]["verdict"] == "EXTEND"
    assert report["conservative_replay"]["scope"] == "internal_rehearsal_only"
    assert report["authorization"]["d6b_authorization_reusable"] is False
    assert {
        "fixed_set_below_design_minimum",
        "current_calibration_not_ready_for_holdout",
        "required_problem_group_coverage_incomplete",
        "local_repair_evidence_missing",
        "cost_evidence_incomplete",
        "public_production_thresholds_unproven",
        "holdout_freeze_missing",
        "fresh_external_authorization_required",
    } <= set(report["blockers"])
    assert "calibration_summary_v2_scorer_missing" not in report["blockers"]
    assert "production_policy_freeze_missing" not in report["blockers"]
    assert "production_threshold_profile_missing" not in report["blockers"]
    assert "paid_cost_envelope_unfrozen" not in report["blockers"]
    assert report["authorization"]["paid_cost_envelope_frozen"] is True
    assert report["controlled_admission_profile"]["release_tier"] == (
        "controlled_manual_review"
    )


def test_current_fixed_set_cannot_prove_recommended_thresholds() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    metrics = readiness._manifest_metrics(manifest)
    bounds = metrics["perfect_pass_one_sided_95pct_wilson_lower_bounds"]

    assert bounds["calibration"] < readiness.RECOMMENDED_SUCCESS_THRESHOLD
    assert bounds["holdout"] < readiness.RECOMMENDED_SUCCESS_THRESHOLD
    assert bounds["fixed_set_total"] < readiness.RECOMMENDED_PROTECTION_THRESHOLD
    assert (
        bounds["design_minimum_outputs"]
        >= readiness.RECOMMENDED_PROTECTION_THRESHOLD
    )


def test_hash_drift_fails_before_creating_output_directory(tmp_path: Path) -> None:
    output = tmp_path / "must-not-exist/readiness.json"

    with pytest.raises(readiness.D6CReadinessError, match="manifest hash 漂移"):
        _write_report(
            tmp_path,
            expected_manifest_sha256="0" * 64,
            output_path=output,
        )

    assert not output.parent.exists()


def test_existing_report_is_never_overwritten(tmp_path: Path) -> None:
    output = tmp_path / "readiness.json"
    output.write_text('{"existing":true}\n', encoding="utf-8")

    with pytest.raises(readiness.D6CReadinessError, match="拒绝覆盖"):
        _write_report(tmp_path, output_path=output)

    assert output.read_text(encoding="utf-8") == '{"existing":true}\n'


def test_readiness_report_is_deterministic(tmp_path: Path) -> None:
    first = _write_report(tmp_path, output_path=tmp_path / "first.json")
    second = _write_report(tmp_path, output_path=tmp_path / "second.json")

    assert first == second
    assert (tmp_path / "first.json").read_bytes() == (
        tmp_path / "second.json"
    ).read_bytes()


def test_cli_entrypoint_runs_without_provider_dependencies(tmp_path: Path) -> None:
    output = tmp_path / "cli/readiness.json"
    calibration_summary, conservative_replay = _write_input_documents(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(API_ROOT / "scripts/d6c_admission_readiness.py"),
            "--manifest",
            str(MANIFEST),
            "--calibration-summary",
            str(calibration_summary),
            "--conservative-replay",
            str(conservative_replay),
            "--admission-profile",
            str(ADMISSION_PROFILE),
            "--expected-manifest-sha256",
            _sha256(MANIFEST),
            "--expected-calibration-summary-sha256",
            _sha256(calibration_summary),
            "--expected-conservative-replay-sha256",
            _sha256(conservative_replay),
            "--expected-admission-profile-sha256",
            _sha256(ADMISSION_PROFILE),
            "--out",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["conclusion"] == (
        "BLOCKED_BEFORE_PAID_RUN"
    )
