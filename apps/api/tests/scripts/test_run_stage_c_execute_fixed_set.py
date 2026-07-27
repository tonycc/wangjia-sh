from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import run_stage_c_execute_fixed_set as fixed_set
from scripts.run_q3_shadow_pilot import PilotCase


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
