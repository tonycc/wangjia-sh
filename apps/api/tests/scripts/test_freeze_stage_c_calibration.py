from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import freeze_stage_c_calibration as calibration_freeze
from scripts import run_stage_c_execute_fixed_set as fixed_set
from tests.eval.eval_schema_helpers import load_schema, validate

API_ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = API_ROOT / "eval/policies/d6c-controlled-manual-review-v1.json"


def _write_json(path: Path, document: dict) -> None:
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _documents(tmp_path: Path) -> dict[str, Path | dict[str, str]]:
    paths = {
        "annotations_sha256": tmp_path / "annotations.json",
        "reveal_map_sha256": tmp_path / "reveal.json",
        "bindings_sha256": tmp_path / "bindings.json",
        "manifest_sha256": tmp_path / "manifest.json",
    }
    for name, path in paths.items():
        _write_json(path, {"frozen_artifact": name})

    profile = tmp_path / "profile.json"
    profile.write_bytes(PROFILE_PATH.read_bytes())
    renderer = tmp_path / "renderer.json"
    snapshot = {
        "config_version": "render-config-v1",
        "recovery": {
            "quality_admission_record_hash": "1" * 64,
            "quality_policy_hash": "2" * 64,
            "quality_model_config_hash": "3" * 64,
            "primary_model_config_hash": "4" * 64,
            "repair_model_config_hash": "5" * 64,
            "backup_model_config_hash": None,
            "policy_hash": "6" * 64,
        },
    }
    _write_json(renderer, snapshot)
    frozen_inputs = {name: _sha256(path) for name, path in paths.items()}
    frozen_inputs.update(
        {
            "admission_profile_sha256": _sha256(profile),
            "output_count": 39,
            "panel_count": 39,
        }
    )
    summary = tmp_path / "summary.json"
    _write_json(
        summary,
        {
            "schema_version": "stage-c-recovery-calibration-summary-v2",
            "eval_set": "stage-c-recovery-execute-v1",
            "run_label": "stage-c-calibration-v2",
            "split": "calibration",
            "calibration_verdict": "READY_FOR_HOLDOUT",
            "frozen_inputs": frozen_inputs,
            "blockers": [],
        },
    )
    expected_hashes = {
        "summary_sha256": _sha256(summary),
        "admission_profile_sha256": _sha256(profile),
        **{name: _sha256(path) for name, path in paths.items()},
        "renderer_snapshot_file_sha256": _sha256(renderer),
    }
    return {
        "summary": summary,
        "profile": profile,
        "renderer": renderer,
        "snapshot": snapshot,
        "expected_hashes": expected_hashes,
        **paths,
    }


def _write_freeze(tmp_path: Path, **overrides: object) -> dict:
    documents = _documents(tmp_path)
    arguments: dict[str, object] = {
        "summary_path": documents["summary"],
        "profile_path": documents["profile"],
        "annotations_path": documents["annotations_sha256"],
        "reveal_map_path": documents["reveal_map_sha256"],
        "bindings_path": documents["bindings_sha256"],
        "manifest_path": documents["manifest_sha256"],
        "renderer_snapshot_path": documents["renderer"],
        "expected_hashes": documents["expected_hashes"],
        "approved_by": ["lead-01", "release-02"],
        "approved_at": "2026-07-28T12:00:00Z",
        "output_path": tmp_path / "out/freeze.json",
    }
    arguments.update(overrides)
    return calibration_freeze.write_calibration_freeze(**arguments)


def test_ready_summary_generates_freeze_accepted_by_holdout_gate(
    tmp_path: Path,
) -> None:
    documents = _documents(tmp_path)
    output = tmp_path / "freeze.json"
    freeze = calibration_freeze.write_calibration_freeze(
        summary_path=documents["summary"],
        profile_path=documents["profile"],
        annotations_path=documents["annotations_sha256"],
        reveal_map_path=documents["reveal_map_sha256"],
        bindings_path=documents["bindings_sha256"],
        manifest_path=documents["manifest_sha256"],
        renderer_snapshot_path=documents["renderer"],
        expected_hashes=documents["expected_hashes"],
        approved_by=["lead-01", "release-02"],
        approved_at="2026-07-28T12:00:00Z",
        output_path=output,
    )

    validate(freeze, load_schema("stage-c-recovery-calibration-freeze-v1"))
    assert freeze["approved_by"] == ["lead-01", "release-02"]
    assert freeze["renderer_config_snapshot_hash"] == (
        fixed_set.renderer_config_snapshot_hash(documents["snapshot"])
    )
    accepted = fixed_set._validate_holdout_freeze(
        summary_path=documents["summary"],
        freeze_path=output,
        manifest_path=documents["manifest_sha256"],
    )
    fixed_set._validate_runtime_freeze(accepted, documents["snapshot"])


def test_non_ready_summary_is_rejected_without_output(tmp_path: Path) -> None:
    documents = _documents(tmp_path)
    summary_path = documents["summary"]
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["calibration_verdict"] = "EXTEND"
    summary["blockers"] = ["quality_threshold_not_met"]
    _write_json(summary_path, summary)
    expected = dict(documents["expected_hashes"])
    expected["summary_sha256"] = _sha256(summary_path)
    output = tmp_path / "out/freeze.json"

    with pytest.raises(
        calibration_freeze.StageCCalibrationFreezeError,
        match="未达到 READY_FOR_HOLDOUT",
    ):
        calibration_freeze.write_calibration_freeze(
            summary_path=summary_path,
            profile_path=documents["profile"],
            annotations_path=documents["annotations_sha256"],
            reveal_map_path=documents["reveal_map_sha256"],
            bindings_path=documents["bindings_sha256"],
            manifest_path=documents["manifest_sha256"],
            renderer_snapshot_path=documents["renderer"],
            expected_hashes=expected,
            approved_by=["lead-01", "release-02"],
            approved_at="2026-07-28T12:00:00Z",
            output_path=output,
        )

    assert not output.exists()


def test_hash_drift_fails_before_creating_output_directory(tmp_path: Path) -> None:
    documents = _documents(tmp_path)
    expected = dict(documents["expected_hashes"])
    expected["manifest_sha256"] = "0" * 64
    output = tmp_path / "must-not-exist/freeze.json"

    with pytest.raises(
        calibration_freeze.StageCCalibrationFreezeError,
        match="manifest_sha256 hash 漂移",
    ):
        calibration_freeze.write_calibration_freeze(
            summary_path=documents["summary"],
            profile_path=documents["profile"],
            annotations_path=documents["annotations_sha256"],
            reveal_map_path=documents["reveal_map_sha256"],
            bindings_path=documents["bindings_sha256"],
            manifest_path=documents["manifest_sha256"],
            renderer_snapshot_path=documents["renderer"],
            expected_hashes=expected,
            approved_by=["lead-01", "release-02"],
            approved_at="2026-07-28T12:00:00Z",
            output_path=output,
        )

    assert not output.parent.exists()


@pytest.mark.parametrize(
    ("approved_by", "approved_at"),
    [
        (["lead-01", "lead-01"], "2026-07-28T12:00:00Z"),
        (["lead 01", "release-02"], "2026-07-28T12:00:00Z"),
        (["lead-01", "release-02"], "2026-07-28 12:00:00"),
    ],
)
def test_freeze_requires_distinct_aliases_and_utc_time(
    tmp_path: Path,
    approved_by: list[str],
    approved_at: str,
) -> None:
    with pytest.raises(calibration_freeze.StageCCalibrationFreezeError):
        _write_freeze(
            tmp_path,
            approved_by=approved_by,
            approved_at=approved_at,
        )


def test_existing_freeze_is_never_overwritten(tmp_path: Path) -> None:
    output = tmp_path / "freeze.json"
    output.write_text('{"existing":true}\n', encoding="utf-8")

    with pytest.raises(
        calibration_freeze.StageCCalibrationFreezeError,
        match="拒绝覆盖",
    ):
        _write_freeze(tmp_path, output_path=output)

    assert output.read_text(encoding="utf-8") == '{"existing":true}\n'
