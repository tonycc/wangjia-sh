import hashlib
import json
from pathlib import Path

from app.domains.rendering.visual_quality import (
    VISUAL_QUALITY_DIMENSIONS,
    VisualQualityDimensionV1,
    VisualQualityObservationV1,
    canonical_visual_quality_observation,
    visual_quality_raw_response_hash,
)
from app.domains.rendering.visual_quality_calibration import (
    REQUIRED_VISUAL_QUALITY_SCENARIOS,
    build_visual_quality_calibration_summary,
)
from tests.eval.eval_schema_helpers import load_schema, validate

REPOSITORY_ROOT = Path(__file__).parents[5]
MANIFEST_PATH = REPOSITORY_ROOT / (
    "apps/api/eval/manifests/render-visual-quality-calibration-v1.json"
)


def test_committed_visual_quality_calibration_manifest_reports_real_gaps() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    validate(manifest, load_schema("visual-quality-calibration-manifest-v1"))

    summary = build_visual_quality_calibration_summary(
        manifest,
        repository_root=REPOSITORY_ROOT,
    )

    validate(summary, load_schema("visual-quality-calibration-summary-v1"))
    assert summary["case_count"] == 1
    assert summary["threshold_calibration_ready"] is False
    assert summary["missing_scenarios"] == [
        "dark_style_guard",
        "frosted_window_guard",
        "intentional_crop_guard",
        "natural_blue_sky_guard",
    ]
    assert all(
        item["prediction_count"] == 0
        for item in summary["dimension_metrics"].values()
    )


def test_calibration_summary_counts_false_and_missed_failures(tmp_path: Path) -> None:
    image = b"visual-quality-calibration-image"
    (tmp_path / "image.bin").write_bytes(image)
    raw_response = {"result": "stored"}
    dimensions = []
    for index, name in enumerate(VISUAL_QUALITY_DIMENSIONS):
        predicted = "FAIL" if index % 2 == 0 else "PASS"
        human = "PASS" if index == 0 else "FAIL"
        dimensions.append(
            VisualQualityDimensionV1(
                name=name,
                score=0.5,
                confidence=0.8,
                decision=predicted,
                human_review=human,
            )
        )
    observation = VisualQualityObservationV1(
        image_content_hash=hashlib.sha256(image).hexdigest(),
        camera_hash="b" * 64,
        evaluator_version="model-evaluator-v1",
        source="model",
        source_attempt_id="attempt-1",
        raw_response_hash=visual_quality_raw_response_hash(raw_response),
        dimensions=tuple(dimensions),
    )
    (tmp_path / "annotation.json").write_text(
        json.dumps(canonical_visual_quality_observation(observation)),
        encoding="utf-8",
    )
    manifest = {
        "schema_version": "visual-quality-calibration-manifest-v1",
        "required_scenarios": list(REQUIRED_VISUAL_QUALITY_SCENARIOS),
        "cases": [
            {
                "case_id": "synthetic-complete",
                "evidence_kind": "synthetic",
                "split": "calibration",
                "image_path": "image.bin",
                "annotation_path": "annotation.json",
                "scenarios": list(REQUIRED_VISUAL_QUALITY_SCENARIOS),
            }
        ],
    }

    summary = build_visual_quality_calibration_summary(
        manifest,
        repository_root=tmp_path,
    )

    assert summary["threshold_calibration_ready"] is True
    first = summary["dimension_metrics"][VISUAL_QUALITY_DIMENSIONS[0]]
    second = summary["dimension_metrics"][VISUAL_QUALITY_DIMENSIONS[1]]
    assert first["false_fail"] == 1
    assert second["missed_fail"] == 1
