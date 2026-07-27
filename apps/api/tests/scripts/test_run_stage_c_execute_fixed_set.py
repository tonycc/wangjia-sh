from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import run_stage_c_execute_fixed_set as fixed_set
from scripts.run_q3_shadow_pilot import PilotCase
from tests.eval.eval_schema_helpers import load_schema, validate


def _write_json(path: Path, document: dict) -> None:
    path.write_text(
        json.dumps(document, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ready_holdout_documents(tmp_path: Path) -> tuple[Path, Path, Path, dict]:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text('{"frozen":"manifest"}\n', encoding="utf-8")
    snapshot = {
        "config_version": "render-config-v1",
        "recovery": {
            "mode": "execute",
            "quality_admission_record_hash": "1" * 64,
            "quality_policy_hash": "2" * 64,
            "quality_model_config_hash": "3" * 64,
            "primary_model_config_hash": "4" * 64,
            "repair_model_config_hash": "5" * 64,
            "backup_model_config_hash": None,
            "policy_hash": "6" * 64,
        },
    }
    summary = {
        "schema_version": fixed_set.READY_CALIBRATION_SUMMARY_SCHEMA,
        "eval_set": fixed_set.EVAL_SET,
        "run_label": "stage-c-calibration-v2",
        "split": "calibration",
        "calibration_verdict": fixed_set.READY_FOR_HOLDOUT,
        "frozen_inputs": {
            "annotations_sha256": "a" * 64,
            "reveal_map_sha256": "b" * 64,
            "bindings_sha256": "c" * 64,
            "manifest_sha256": _sha256(manifest_path),
        },
    }
    summary_path = tmp_path / "summary.json"
    _write_json(summary_path, summary)
    freeze = {
        "schema_version": fixed_set.CALIBRATION_FREEZE_SCHEMA,
        "eval_set": fixed_set.EVAL_SET,
        "calibration_run_label": summary["run_label"],
        "decision": fixed_set.READY_FOR_HOLDOUT,
        "summary_schema_version": fixed_set.READY_CALIBRATION_SUMMARY_SCHEMA,
        "summary_sha256": _sha256(summary_path),
        "annotations_sha256": "a" * 64,
        "reveal_map_sha256": "b" * 64,
        "bindings_sha256": "c" * 64,
        "manifest_sha256": _sha256(manifest_path),
        "renderer_config_snapshot_hash": fixed_set.renderer_config_snapshot_hash(snapshot),
        "config_hashes": fixed_set._config_hashes_from_snapshot(snapshot),
        "approved_by": ["lead-01", "release-02"],
        "approved_at": "2026-07-27T12:00:00Z",
    }
    freeze_path = tmp_path / "freeze.json"
    _write_json(freeze_path, freeze)
    return manifest_path, summary_path, freeze_path, snapshot


def _stage_case(*, output_index: int = 0) -> fixed_set.StageCCase:
    return fixed_set.StageCCase(
        case=PilotCase(
            case_id="gen-fam00-living-midwall-s",
            output_index=output_index,
            fixture_path=Path("fixture.json"),
            style_code="log_wood",
            room_type="living_room",
        ),
        split="calibration",
        strata={"space_type": "living_room", "style": "log_wood"},
    )


def _candidate(*, suffix: str, variant: str = "ai_primary") -> fixed_set.CandidatePanel:
    return fixed_set.CandidatePanel(
        render_asset_id=f"asset-{suffix}",
        status="selected" if variant == "ai_primary" else "rejected",
        variant=variant,
        provider_request_id=f"provider-{suffix}",
        object_path=f"renders/internal-{suffix}.png",
        image_url=f"https://assets.example.test/internal-{suffix}.png",
        mime_type="image/png",
        image_bytes=f"image-{suffix}".encode(),
    )


def test_stage_c_manifest_expands_to_frozen_fifty_four_outputs() -> None:
    _, cases = fixed_set._read_stage_c_cases(fixed_set.DEFAULT_MANIFEST)
    calibration = fixed_set._select_split_cases(cases, "calibration")
    holdout = fixed_set._select_split_cases(cases, "holdout")

    assert len(cases) == 54
    assert len({(item.case.case_id, item.case.output_index) for item in cases}) == 54
    assert {item.split for item in cases} == {"calibration", "holdout"}
    assert len(calibration) == 39
    assert len(holdout) == 15
    assert {item.split for item in calibration} == {"calibration"}
    assert {item.split for item in holdout} == {"holdout"}


def test_stage_c_manifest_rejects_the_wrong_schema(tmp_path: Path) -> None:
    manifest = tmp_path / "wrong.json"
    manifest.write_text('{"schema_version":"wrong"}', encoding="utf-8")

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="schema_version"):
        fixed_set._read_stage_c_cases(manifest)


@pytest.mark.parametrize(
    ("execute", "mode", "recovery_mode", "no_isolate", "split"),
    [
        (False, "real", "execute", True, "calibration"),
        (True, "fake", "execute", True, "calibration"),
        (True, "real", "plan_only", True, "calibration"),
        (True, "real", "execute", False, "calibration"),
        (True, "real", "execute", True, None),
    ],
)
def test_stage_c_execute_gate_rejects_any_missing_explicit_approval(
    execute: bool, mode: str, recovery_mode: str, no_isolate: bool, split: str | None
) -> None:
    with pytest.raises(fixed_set.StageCFixedSetRunError):
        fixed_set._validate_execute_gate(
            execute=execute,
            mode=mode,
            recovery_mode=recovery_mode,
            no_isolate=no_isolate,
            split=split,
        )


def test_holdout_gate_requires_both_frozen_calibration_artifacts() -> None:
    with pytest.raises(fixed_set.StageCFixedSetRunError, match="calibration-summary"):
        fixed_set._validate_execute_gate(
            execute=True,
            mode="real",
            recovery_mode="execute",
            no_isolate=True,
            split="holdout",
        )


def test_calibration_gate_rejects_holdout_only_artifacts(tmp_path: Path) -> None:
    with pytest.raises(fixed_set.StageCFixedSetRunError, match="不接受"):
        fixed_set._validate_execute_gate(
            execute=True,
            mode="real",
            recovery_mode="execute",
            no_isolate=True,
            split="calibration",
            calibration_summary_path=tmp_path / "summary.json",
            calibration_freeze_path=tmp_path / "freeze.json",
        )


def test_holdout_gate_accepts_ready_dual_approval_and_freezes_runtime(
    tmp_path: Path,
) -> None:
    manifest_path, summary_path, freeze_path, snapshot = _ready_holdout_documents(
        tmp_path
    )

    freeze = fixed_set._validate_execute_gate(
        execute=True,
        mode="real",
        recovery_mode="execute",
        no_isolate=True,
        split="holdout",
        manifest_path=manifest_path,
        calibration_summary_path=summary_path,
        calibration_freeze_path=freeze_path,
    )

    assert freeze is not None
    validate(freeze, load_schema("stage-c-recovery-calibration-freeze-v1"))
    fixed_set._validate_runtime_freeze(freeze, snapshot)


def test_holdout_gate_rejects_extend_summary_before_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest_path, summary_path, freeze_path, _ = _ready_holdout_documents(tmp_path)
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["schema_version"] = "stage-c-recovery-calibration-summary-v1"
    summary["calibration_verdict"] = "EXTEND"
    _write_json(summary_path, summary)
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    freeze["summary_sha256"] = _sha256(summary_path)
    _write_json(freeze_path, freeze)
    monkeypatch.setattr(
        fixed_set,
        "SessionLocal",
        lambda: pytest.fail("EXTEND summary 不得进入数据库或供应商层"),
    )

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="尚未正式批准"):
        fixed_set.run_fixed_set(
            manifest_path=manifest_path,
            output_dir=tmp_path / "run",
            source_tenant_id="tenant-eval",
            label="holdout",
            execute=True,
            mode="real",
            recovery_mode="execute",
            no_isolate=True,
            split="holdout",
            calibration_summary_path=summary_path,
            calibration_freeze_path=freeze_path,
        )


@pytest.mark.parametrize(
    "approved_by",
    [["lead-01"], ["lead-01", "lead-01"], ["lead-01", "release 02"]],
)
def test_holdout_gate_rejects_missing_or_duplicate_approvers(
    tmp_path: Path,
    approved_by: list[str],
) -> None:
    manifest_path, summary_path, freeze_path, _ = _ready_holdout_documents(tmp_path)
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    freeze["approved_by"] = approved_by
    _write_json(freeze_path, freeze)

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="两个不同 alias"):
        fixed_set._validate_execute_gate(
            execute=True,
            mode="real",
            recovery_mode="execute",
            no_isolate=True,
            split="holdout",
            manifest_path=manifest_path,
            calibration_summary_path=summary_path,
            calibration_freeze_path=freeze_path,
        )


def test_holdout_gate_rejects_manifest_or_runtime_config_drift(tmp_path: Path) -> None:
    manifest_path, summary_path, freeze_path, snapshot = _ready_holdout_documents(
        tmp_path
    )
    manifest_path.write_text('{"frozen":"changed"}\n', encoding="utf-8")
    with pytest.raises(fixed_set.StageCFixedSetRunError, match="manifest SHA-256"):
        fixed_set._validate_execute_gate(
            execute=True,
            mode="real",
            recovery_mode="execute",
            no_isolate=True,
            split="holdout",
            manifest_path=manifest_path,
            calibration_summary_path=summary_path,
            calibration_freeze_path=freeze_path,
        )

    manifest_path, summary_path, freeze_path, snapshot = _ready_holdout_documents(
        tmp_path
    )
    freeze = fixed_set._validate_execute_gate(
        execute=True,
        mode="real",
        recovery_mode="execute",
        no_isolate=True,
        split="holdout",
        manifest_path=manifest_path,
        calibration_summary_path=summary_path,
        calibration_freeze_path=freeze_path,
    )
    snapshot["recovery"]["quality_policy_hash"] = "f" * 64
    with pytest.raises(fixed_set.StageCFixedSetRunError, match="snapshot"):
        fixed_set._validate_runtime_freeze(freeze, snapshot)


def test_stage_c_blind_package_hides_internal_candidate_identity(tmp_path: Path) -> None:
    outputs = [
        fixed_set.FixedSetOutput(
            stage_case=_stage_case(),
            scene_id="scene-internal",
            scene_status="SUCCEEDED",
            candidates=(
                _candidate(suffix="primary"),
                _candidate(suffix="repair", variant="ai_repaired"),
            ),
        ),
        fixed_set.FixedSetOutput(
            stage_case=_stage_case(output_index=1),
            scene_id="scene-single",
            scene_status="SUCCEEDED",
            candidates=(_candidate(suffix="single"),),
        ),
    ]

    bindings_path, blind_path, reveal_path = fixed_set._write_run_package(
        output_dir=tmp_path / "run",
        run_label="C9 execute",
        tenant_id="tenant-eval",
        split="calibration",
        outputs=outputs,
    )

    bindings = json.loads(bindings_path.read_text(encoding="utf-8"))
    blind = json.loads(blind_path.read_text(encoding="utf-8"))
    reveal = json.loads(reveal_path.read_text(encoding="utf-8"))
    assert len(bindings["bindings"]) == 2
    assert bindings["split"] == "calibration"
    assert blind["split"] == "calibration"
    assert reveal["split"] == "calibration"
    assert [len(record["panels"]) for record in blind["records"]] == [2, 1]
    panel_ids = [
        panel["panel_id"] for record in blind["records"] for panel in record["panels"]
    ]
    assert len(panel_ids) == len(set(panel_ids))
    assert all(re.fullmatch(r"panel-[a-z0-9]{6}", panel_id) for panel_id in panel_ids)
    blind_serialized = json.dumps(blind, sort_keys=True)
    for forbidden in ("asset-", "provider-", "internal-", "image_url", "object_path", "action"):
        assert forbidden not in blind_serialized
    assert reveal["records"][0]["panels"][1]["action"] == "LOCAL_BBOX_REPAIR"
    for record in blind["records"]:
        for panel in record["panels"]:
            assert (blind_path.parent / panel["image_file"]).is_file()


def test_stage_c_blind_package_refuses_to_mix_with_an_existing_run(tmp_path: Path) -> None:
    output_dir = tmp_path / "run"
    output_dir.mkdir()
    (output_dir / "old.txt").write_text("stale", encoding="utf-8")

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="必须为空"):
        fixed_set._write_run_package(
            output_dir=output_dir,
            run_label="run",
            tenant_id="tenant-eval",
            split="calibration",
            outputs=[],
        )


def test_stage_c_package_rejects_too_many_panels_before_writing(tmp_path: Path) -> None:
    output = fixed_set.FixedSetOutput(
        stage_case=_stage_case(),
        scene_id="scene-internal",
        scene_status="SUCCEEDED",
        candidates=tuple(_candidate(suffix=str(index)) for index in range(4)),
    )

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="panel 数"):
        fixed_set._validate_output_records([output])


def test_stage_c_output_rejects_a_scene_without_candidates() -> None:
    class EmptySession:
        def scalars(self, _: object) -> list[object]:
            return []

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="缺少 candidate"):
        fixed_set._output_for_scene(
            EmptySession(),
            stage_case=_stage_case(),
            scene=SimpleNamespace(id="scene-empty"),
            storage=object(),
        )


def test_stage_c_existing_output_dir_stops_before_opening_a_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output_dir = tmp_path / "run"
    output_dir.mkdir()
    (output_dir / "old.txt").write_text("stale", encoding="utf-8")
    monkeypatch.setattr(
        fixed_set,
        "SessionLocal",
        lambda: pytest.fail("旧 run 目录不得进入数据库或供应商层"),
    )

    with pytest.raises(fixed_set.StageCFixedSetRunError, match="必须为空"):
        fixed_set.run_fixed_set(
            manifest_path=fixed_set.DEFAULT_MANIFEST,
            output_dir=output_dir,
            source_tenant_id="tenant-eval",
            label="fixed-set",
            execute=True,
            mode="real",
            recovery_mode="execute",
            no_isolate=True,
            split="calibration",
        )
