"""渲染视觉质量离线观察契约，不参与在线选图或状态机裁决。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.domains.rendering.quality_report import canonical_json_sha256

VISUAL_QUALITY_OBSERVATION_SCHEMA_VERSION = "visual-quality-observation-v1"
VISUAL_QUALITY_DIMENSIONS = (
    "window_naturalness",
    "surface_material_consistency",
    "input_composition_quality",
    "camera_adherence",
    "lighting_quality",
)
VisualQualityDimensionName = Literal[
    "window_naturalness",
    "surface_material_consistency",
    "input_composition_quality",
    "camera_adherence",
    "lighting_quality",
]
VisualQualityDecision = Literal["PASS", "FAIL", "UNKNOWN"]
VisualQualitySource = Literal["deterministic", "model", "human"]


class VisualQualityObservationError(ValueError):
    pass


def _ratio(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise VisualQualityObservationError(f"{name} 必须在 [0, 1] 范围内")


def _sha256(value: str, name: str) -> None:
    if len(value) != 64:
        raise VisualQualityObservationError(f"{name} 必须是 64 位小写 SHA-256")
    try:
        int(value, 16)
    except ValueError as exc:
        raise VisualQualityObservationError(f"{name} 必须是 64 位小写 SHA-256") from exc
    if value != value.lower():
        raise VisualQualityObservationError(f"{name} 必须是 64 位小写 SHA-256")


@dataclass(frozen=True)
class VisualQualityRegionV1:
    label: str
    bbox: tuple[float, float, float, float]

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise VisualQualityObservationError("region.label 不能为空")
        if len(self.bbox) != 4:
            raise VisualQualityObservationError("region.bbox 必须包含四个归一化坐标")
        for value in self.bbox:
            _ratio(value, "region.bbox")
        x1, y1, x2, y2 = self.bbox
        if x1 >= x2 or y1 >= y2:
            raise VisualQualityObservationError("region.bbox 必须满足 x1 < x2 且 y1 < y2")


@dataclass(frozen=True)
class VisualQualityDimensionV1:
    name: VisualQualityDimensionName
    score: float | None
    confidence: float
    decision: VisualQualityDecision
    regions: tuple[VisualQualityRegionV1, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    human_review: VisualQualityDecision | None = None

    def __post_init__(self) -> None:
        if self.name not in VISUAL_QUALITY_DIMENSIONS:
            raise VisualQualityObservationError(f"未知视觉质量维度: {self.name}")
        if self.score is not None:
            _ratio(self.score, "dimension.score")
        _ratio(self.confidence, "dimension.confidence")
        if self.decision not in ("PASS", "FAIL", "UNKNOWN"):
            raise VisualQualityObservationError("dimension.decision 越界")
        if self.human_review not in (None, "PASS", "FAIL", "UNKNOWN"):
            raise VisualQualityObservationError("dimension.human_review 越界")
        if any(not ref.strip() for ref in self.evidence_refs):
            raise VisualQualityObservationError("dimension.evidence_refs 不能包含空值")


@dataclass(frozen=True)
class VisualQualityObservationV1:
    image_content_hash: str
    camera_hash: str | None
    evaluator_version: str
    source: VisualQualitySource
    dimensions: tuple[VisualQualityDimensionV1, ...]
    source_attempt_id: str | None = None
    raw_response_hash: str | None = None
    schema_version: str = VISUAL_QUALITY_OBSERVATION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != VISUAL_QUALITY_OBSERVATION_SCHEMA_VERSION:
            raise VisualQualityObservationError("视觉质量观察契约版本不受支持")
        _sha256(self.image_content_hash, "image_content_hash")
        if self.camera_hash is not None:
            _sha256(self.camera_hash, "camera_hash")
        if not self.evaluator_version.strip():
            raise VisualQualityObservationError("evaluator_version 不能为空")
        if self.source not in ("deterministic", "model", "human"):
            raise VisualQualityObservationError("source 越界")
        names = [item.name for item in self.dimensions]
        if sorted(names) != sorted(VISUAL_QUALITY_DIMENSIONS):
            raise VisualQualityObservationError("必须且只能记录五个视觉质量维度")
        if self.source == "model":
            if not self.source_attempt_id or not self.raw_response_hash:
                raise VisualQualityObservationError(
                    "模型观察必须记录 source_attempt_id 与 raw_response_hash"
                )
            _sha256(self.raw_response_hash, "raw_response_hash")


def visual_quality_raw_response_hash(payload: dict[str, Any]) -> str:
    """保存原始模型响应时使用；同一响应可在不再次调用模型的情况下重解析。"""
    return canonical_json_sha256(payload)


def parse_visual_quality_observation(
    payload: dict[str, Any],
) -> VisualQualityObservationV1:
    """将持久化 JSON 重建为强校验契约，供离线校准重复解析。"""

    expected_keys = {
        "schema_version",
        "image_content_hash",
        "camera_hash",
        "evaluator_version",
        "source",
        "source_attempt_id",
        "raw_response_hash",
        "dimensions",
    }
    if set(payload) != expected_keys:
        raise VisualQualityObservationError("视觉质量观察字段集合不匹配")
    raw_dimensions = payload.get("dimensions")
    if not isinstance(raw_dimensions, list):
        raise VisualQualityObservationError("dimensions 必须是数组")
    dimensions: list[VisualQualityDimensionV1] = []
    for raw_dimension in raw_dimensions:
        if not isinstance(raw_dimension, dict):
            raise VisualQualityObservationError("dimension 必须是对象")
        expected_dimension_keys = {
            "name",
            "score",
            "confidence",
            "decision",
            "regions",
            "evidence_refs",
            "human_review",
        }
        if set(raw_dimension) != expected_dimension_keys:
            raise VisualQualityObservationError("dimension 字段集合不匹配")
        raw_regions = raw_dimension.get("regions")
        raw_evidence_refs = raw_dimension.get("evidence_refs")
        if not isinstance(raw_regions, list) or not isinstance(raw_evidence_refs, list):
            raise VisualQualityObservationError("regions 与 evidence_refs 必须是数组")
        regions: list[VisualQualityRegionV1] = []
        for raw_region in raw_regions:
            if not isinstance(raw_region, dict) or set(raw_region) != {"label", "bbox"}:
                raise VisualQualityObservationError("region 字段集合不匹配")
            bbox = raw_region.get("bbox")
            if not isinstance(bbox, list) or len(bbox) != 4:
                raise VisualQualityObservationError("region.bbox 必须包含四个坐标")
            regions.append(
                VisualQualityRegionV1(
                    label=str(raw_region.get("label", "")),
                    bbox=tuple(bbox),  # type: ignore[arg-type]
                )
            )
        if not all(isinstance(ref, str) for ref in raw_evidence_refs):
            raise VisualQualityObservationError("evidence_refs 必须是字符串数组")
        dimensions.append(
            VisualQualityDimensionV1(
                name=raw_dimension.get("name"),  # type: ignore[arg-type]
                score=raw_dimension.get("score"),  # type: ignore[arg-type]
                confidence=raw_dimension.get("confidence"),  # type: ignore[arg-type]
                decision=raw_dimension.get("decision"),  # type: ignore[arg-type]
                regions=tuple(regions),
                evidence_refs=tuple(raw_evidence_refs),
                human_review=raw_dimension.get("human_review"),  # type: ignore[arg-type]
            )
        )
    return VisualQualityObservationV1(
        schema_version=payload.get("schema_version"),  # type: ignore[arg-type]
        image_content_hash=payload.get("image_content_hash"),  # type: ignore[arg-type]
        camera_hash=payload.get("camera_hash"),  # type: ignore[arg-type]
        evaluator_version=payload.get("evaluator_version"),  # type: ignore[arg-type]
        source=payload.get("source"),  # type: ignore[arg-type]
        source_attempt_id=payload.get("source_attempt_id"),  # type: ignore[arg-type]
        raw_response_hash=payload.get("raw_response_hash"),  # type: ignore[arg-type]
        dimensions=tuple(dimensions),
    )


def canonical_visual_quality_observation(
    observation: VisualQualityObservationV1,
) -> dict[str, Any]:
    dimensions = sorted(observation.dimensions, key=lambda item: item.name)
    return {
        "schema_version": observation.schema_version,
        "image_content_hash": observation.image_content_hash,
        "camera_hash": observation.camera_hash,
        "evaluator_version": observation.evaluator_version,
        "source": observation.source,
        "source_attempt_id": observation.source_attempt_id,
        "raw_response_hash": observation.raw_response_hash,
        "dimensions": [
            {
                "name": item.name,
                "score": round(item.score, 6) if item.score is not None else None,
                "confidence": round(item.confidence, 6),
                "decision": item.decision,
                "regions": [
                    {
                        "label": region.label,
                        "bbox": [round(value, 6) for value in region.bbox],
                    }
                    for region in sorted_regions(item.regions)
                ],
                "evidence_refs": sorted(item.evidence_refs),
                "human_review": item.human_review,
            }
            for item in dimensions
        ],
    }


def sorted_regions(
    regions: tuple[VisualQualityRegionV1, ...],
) -> list[VisualQualityRegionV1]:
    return sorted(regions, key=lambda region: (region.label, region.bbox))


def compute_visual_quality_observation_hash(
    observation: VisualQualityObservationV1,
) -> str:
    return canonical_json_sha256(canonical_visual_quality_observation(observation))
