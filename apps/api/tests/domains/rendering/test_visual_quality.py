import hashlib
import json
from pathlib import Path

import pytest

from app.domains.rendering.visual_quality import (
    VISUAL_QUALITY_DIMENSIONS,
    VisualQualityDimensionV1,
    VisualQualityObservationError,
    VisualQualityObservationV1,
    VisualQualityRegionV1,
    canonical_visual_quality_observation,
    compute_visual_quality_observation_hash,
    parse_visual_quality_observation,
    visual_quality_raw_response_hash,
)
from tests.eval.eval_schema_helpers import load_schema, validate

IMAGE_HASH = "a" * 64
CAMERA_HASH = "b" * 64
ANNOTATION_PATH = Path(__file__).parents[3] / (
    "eval/annotations/render-visual-quality-2026-09-14.json"
)
ASSET_PATH = Path(__file__).parents[5] / (
    "docs/design/specs/assets/2026-09-14-render-visual-quality/living-dining-current.png"
)


def _dimensions() -> tuple[VisualQualityDimensionV1, ...]:
    return tuple(
        VisualQualityDimensionV1(
            name=name,
            score=0.8,
            confidence=0.9,
            decision="PASS",
            regions=(VisualQualityRegionV1(label="main", bbox=(0.1, 0.2, 0.8, 0.9)),),
            evidence_refs=("effect-image",),
        )
        for name in VISUAL_QUALITY_DIMENSIONS
    )


def _observation(**overrides: object) -> VisualQualityObservationV1:
    values: dict[str, object] = {
        "image_content_hash": IMAGE_HASH,
        "camera_hash": CAMERA_HASH,
        "evaluator_version": "visual-quality-offline-v1",
        "source": "deterministic",
        "dimensions": _dimensions(),
    }
    values.update(overrides)
    return VisualQualityObservationV1(**values)  # type: ignore[arg-type]


def test_visual_quality_observation_is_independent_versioned_contract() -> None:
    document = canonical_visual_quality_observation(_observation())

    validate(document, load_schema("visual-quality-observation-v1"))
    assert [item["name"] for item in document["dimensions"]] == sorted(
        VISUAL_QUALITY_DIMENSIONS
    )
    assert "input_composition_quality" in {
        item["name"] for item in document["dimensions"]
    }
    assert "camera_adherence" in {item["name"] for item in document["dimensions"]}


def test_observation_hash_is_stable_for_dimension_and_evidence_order() -> None:
    original = _observation()
    reordered = _observation(
        dimensions=tuple(
            VisualQualityDimensionV1(
                **{
                    **item.__dict__,
                    "evidence_refs": tuple(reversed(item.evidence_refs)),
                    "regions": tuple(reversed(item.regions)),
                }
            )
            for item in reversed(original.dimensions)
        )
    )
    assert compute_visual_quality_observation_hash(original) == (
        compute_visual_quality_observation_hash(reordered)
    )


def test_canonical_observation_can_be_reparsed_without_hash_drift() -> None:
    original = _observation()
    parsed = parse_visual_quality_observation(
        canonical_visual_quality_observation(original)
    )

    assert compute_visual_quality_observation_hash(parsed) == (
        compute_visual_quality_observation_hash(original)
    )

def test_model_observation_records_attempt_and_raw_response_for_reparse() -> None:
    raw = {"dimensions": [{"name": "window_naturalness", "score": 0.7}]}
    observation = _observation(
        source="model",
        source_attempt_id="quality-attempt-01",
        raw_response_hash=visual_quality_raw_response_hash(raw),
    )

    assert canonical_visual_quality_observation(observation)["raw_response_hash"] == (
        visual_quality_raw_response_hash(raw)
    )
    with pytest.raises(VisualQualityObservationError, match="模型观察必须记录"):
        _observation(source="model")


def test_observation_rejects_missing_dimension_and_invalid_region() -> None:
    with pytest.raises(VisualQualityObservationError, match="五个视觉质量维度"):
        _observation(dimensions=_dimensions()[:-1])
    with pytest.raises(VisualQualityObservationError, match="x1 < x2"):
        VisualQualityRegionV1(label="bad", bbox=(0.8, 0.1, 0.2, 0.9))


def test_missing_camera_evidence_can_be_recorded_without_inventing_hash_or_score() -> None:
    dimensions = tuple(
        VisualQualityDimensionV1(
            **({**item.__dict__, "score": None, "confidence": 0, "decision": "UNKNOWN"}
               if item.name == "camera_adherence" else item.__dict__)
        )
        for item in _dimensions()
    )
    observation = _observation(camera_hash=None, dimensions=dimensions, source="human")

    document = canonical_visual_quality_observation(observation)
    validate(document, load_schema("visual-quality-observation-v1"))
    camera_dimension = next(
        item for item in document["dimensions"] if item["name"] == "camera_adherence"
    )
    assert document["camera_hash"] is None
    assert camera_dimension["score"] is None


def test_current_human_annotation_matches_saved_image_and_schema() -> None:
    annotation = json.loads(ANNOTATION_PATH.read_text(encoding="utf-8"))

    validate(annotation, load_schema("visual-quality-observation-v1"))
    assert annotation["image_content_hash"] == hashlib.sha256(
        ASSET_PATH.read_bytes()
    ).hexdigest()
    assert annotation["camera_hash"] is None
    assert next(
        item for item in annotation["dimensions"] if item["name"] == "camera_adherence"
    )["decision"] == "UNKNOWN"
