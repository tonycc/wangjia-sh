"""Q3 semantic-quality report contract (Stage B2 / Task B2.1).

Provider JSON is parsed strictly. Missing, malformed, or unknown fields are not
evidence of a render failure; the later adapter records those conditions as UNKNOWN.
This module has no provider, database, worker, or selected-asset behavior.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.error_codes import (
    QUALITY_STRUCTURE_CAMERA_COMPOSITION_DRIFT,
    QUALITY_STRUCTURE_FURNITURE_MISSING,
    QUALITY_STRUCTURE_FURNITURE_POSITION_DRIFT,
    QUALITY_STRUCTURE_OPENING_MISSING,
    QUALITY_STRUCTURE_OPENING_POSITION_DRIFT,
    QUALITY_STRUCTURE_OPENING_UNEXPECTED,
    QUALITY_STRUCTURE_ROOM_TYPE_MISMATCH,
    QUALITY_STRUCTURE_SEVERE_DRIFT,
    QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER,
)
from app.domains.rendering.quality_report import canonical_json_sha256

SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION = "semantic-quality-report-v1"
SEMANTIC_DECISIONS = frozenset({"PASS", "FAIL", "UNKNOWN"})
UNKNOWN_REASONS = frozenset(
    {"insufficient_evidence", "low_confidence", "provider_unavailable", "response_invalid"}
)
SEVERITIES = frozenset({"info", "warning", "error"})
SEMANTIC_ISSUE_CODES = frozenset(
    {
        QUALITY_STRUCTURE_ROOM_TYPE_MISMATCH,
        QUALITY_STRUCTURE_OPENING_MISSING,
        QUALITY_STRUCTURE_OPENING_UNEXPECTED,
        QUALITY_STRUCTURE_OPENING_POSITION_DRIFT,
        QUALITY_STRUCTURE_FURNITURE_MISSING,
        QUALITY_STRUCTURE_FURNITURE_POSITION_DRIFT,
        QUALITY_STRUCTURE_CAMERA_COMPOSITION_DRIFT,
        QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER,
        QUALITY_STRUCTURE_SEVERE_DRIFT,
    }
)


class SemanticQualityReportValidationError(ValueError):
    """Provider output does not satisfy the frozen Q3 v1 report contract."""


def _validate_ratio(value: float, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise SemanticQualityReportValidationError(f"{field_name} must be within [0, 1]")


def _validate_bool(value: bool, field_name: str) -> None:
    if not isinstance(value, bool):
        raise SemanticQualityReportValidationError(f"{field_name} must be boolean")


def _validate_bbox(bbox: tuple[float, float, float, float], field_name: str) -> None:
    if len(bbox) != 4:
        raise SemanticQualityReportValidationError(f"{field_name} must be [x1, y1, x2, y2]")
    x1, y1, x2, y2 = bbox
    for value in bbox:
        _validate_ratio(value, field_name)
    if x1 >= x2 or y1 >= y2:
        raise SemanticQualityReportValidationError(f"{field_name} must satisfy x1 < x2 and y1 < y2")


@dataclass(frozen=True)
class SemanticQualityIssueV1:
    """An object-level Q3 issue; observed_bbox is normalized image space."""

    code: str
    severity: str
    confidence: float
    expected_id: str | None = None
    observed_bbox: tuple[float, float, float, float] | None = None
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.code not in SEMANTIC_ISSUE_CODES:
            raise SemanticQualityReportValidationError(f"issue.code is invalid: {self.code!r}")
        if self.severity not in SEVERITIES:
            raise SemanticQualityReportValidationError(
                f"issue.severity is invalid: {self.severity!r}"
            )
        _validate_ratio(self.confidence, "issue.confidence")
        if self.expected_id is not None and (
            not isinstance(self.expected_id, str) or not self.expected_id.strip()
        ):
            raise SemanticQualityReportValidationError("issue.expected_id cannot be empty")
        if self.observed_bbox is not None:
            _validate_bbox(self.observed_bbox, "issue.observed_bbox")
        if any(not isinstance(ref, str) or not ref.strip() for ref in self.evidence_refs):
            raise SemanticQualityReportValidationError(
                "issue.evidence_refs must contain non-empty strings"
            )


@dataclass(frozen=True)
class SemanticQualityReportV1:
    """A strictly parsed provider response.

    source_attempt_id is intentionally outside provider JSON. Hashing receives it
    explicitly, which keeps same-attempt reparse stable without promising that two
    nondeterministic provider calls represent the same report.
    """

    room_type_match: bool
    visible_opening_recall: float
    unexpected_opening_count: int
    opening_position_match: bool
    core_furniture_recall: float
    furniture_position_match: bool
    camera_composition_match: bool
    wireframe_or_placeholder_detected: bool
    severe_structure_drift: bool
    aesthetic_score: float
    confidence: float
    issues: tuple[SemanticQualityIssueV1, ...]
    decision: str
    unknown_reason: str | None = None
    schema_version: str = SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION:
            raise SemanticQualityReportValidationError(
                f"schema_version must be {SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION!r}"
            )
        for field_name in (
            "room_type_match",
            "opening_position_match",
            "furniture_position_match",
            "camera_composition_match",
            "wireframe_or_placeholder_detected",
            "severe_structure_drift",
        ):
            _validate_bool(getattr(self, field_name), field_name)
        _validate_ratio(self.visible_opening_recall, "visible_opening_recall")
        _validate_ratio(self.core_furniture_recall, "core_furniture_recall")
        _validate_ratio(self.aesthetic_score, "aesthetic_score")
        _validate_ratio(self.confidence, "confidence")
        if (
            isinstance(self.unexpected_opening_count, bool)
            or not isinstance(self.unexpected_opening_count, int)
            or self.unexpected_opening_count < 0
        ):
            raise SemanticQualityReportValidationError(
                "unexpected_opening_count must be a non-negative integer"
            )
        if self.decision not in SEMANTIC_DECISIONS:
            raise SemanticQualityReportValidationError(f"decision is invalid: {self.decision!r}")
        if self.decision == "UNKNOWN":
            if self.unknown_reason not in UNKNOWN_REASONS:
                raise SemanticQualityReportValidationError(
                    "UNKNOWN reports require a frozen unknown_reason"
                )
        elif self.unknown_reason is not None:
            raise SemanticQualityReportValidationError(
                "PASS/FAIL reports must not contain unknown_reason"
            )


def canonical_semantic_quality_report_document(
    report: SemanticQualityReportV1,
) -> dict[str, Any]:
    """Return the canonical Q3 report document without runtime attempt identity."""

    return {
        "schema_version": report.schema_version,
        "room_type_match": report.room_type_match,
        "visible_opening_recall": report.visible_opening_recall,
        "unexpected_opening_count": report.unexpected_opening_count,
        "opening_position_match": report.opening_position_match,
        "core_furniture_recall": report.core_furniture_recall,
        "furniture_position_match": report.furniture_position_match,
        "camera_composition_match": report.camera_composition_match,
        "wireframe_or_placeholder_detected": report.wireframe_or_placeholder_detected,
        "severe_structure_drift": report.severe_structure_drift,
        "aesthetic_score": report.aesthetic_score,
        "confidence": report.confidence,
        "issues": [
            {
                "code": issue.code,
                "severity": issue.severity,
                "confidence": issue.confidence,
                **({"expected_id": issue.expected_id} if issue.expected_id is not None else {}),
                **(
                    {"observed_bbox": list(issue.observed_bbox)}
                    if issue.observed_bbox is not None
                    else {}
                ),
                **({"evidence_refs": list(issue.evidence_refs)} if issue.evidence_refs else {}),
            }
            for issue in sorted(
                report.issues,
                key=lambda item: (
                    item.code,
                    item.expected_id or "",
                    item.observed_bbox or (0.0, 0.0, 0.0, 0.0),
                ),
            )
        ],
        "decision": report.decision,
        "unknown_reason": report.unknown_reason,
    }


def compute_semantic_quality_report_hash(
    report: SemanticQualityReportV1, source_attempt_id: str
) -> str:
    """Hash a report together with the write-ahead quality attempt identity."""

    if not isinstance(source_attempt_id, str) or not source_attempt_id.strip():
        raise SemanticQualityReportValidationError("source_attempt_id must be a non-empty string")
    return canonical_json_sha256(
        {
            "source_attempt_id": source_attempt_id,
            "report": canonical_semantic_quality_report_document(report),
        }
    )


_REQUIRED_REPORT_KEYS = frozenset(
    {
        "schema_version",
        "room_type_match",
        "visible_opening_recall",
        "unexpected_opening_count",
        "opening_position_match",
        "core_furniture_recall",
        "furniture_position_match",
        "camera_composition_match",
        "wireframe_or_placeholder_detected",
        "severe_structure_drift",
        "aesthetic_score",
        "confidence",
        "issues",
        "decision",
        "unknown_reason",
    }
)
_ISSUE_KEYS = frozenset(
    {"code", "severity", "confidence", "expected_id", "observed_bbox", "evidence_refs"}
)


def parse_semantic_quality_report(payload: Mapping[str, Any]) -> SemanticQualityReportV1:
    """Strictly parse provider JSON without coercing types or accepting free fields."""

    if set(payload) != _REQUIRED_REPORT_KEYS:
        missing = sorted(_REQUIRED_REPORT_KEYS - set(payload))
        unexpected = sorted(set(payload) - _REQUIRED_REPORT_KEYS)
        raise SemanticQualityReportValidationError(
            f"Q3 JSON fields differ: missing={missing}, unexpected={unexpected}"
        )
    issues_raw = payload["issues"]
    if not isinstance(issues_raw, list):
        raise SemanticQualityReportValidationError("issues must be an array")
    issues = tuple(_parse_issue(item, index) for index, item in enumerate(issues_raw))
    try:
        return SemanticQualityReportV1(
            room_type_match=payload["room_type_match"],
            visible_opening_recall=payload["visible_opening_recall"],
            unexpected_opening_count=payload["unexpected_opening_count"],
            opening_position_match=payload["opening_position_match"],
            core_furniture_recall=payload["core_furniture_recall"],
            furniture_position_match=payload["furniture_position_match"],
            camera_composition_match=payload["camera_composition_match"],
            wireframe_or_placeholder_detected=payload["wireframe_or_placeholder_detected"],
            severe_structure_drift=payload["severe_structure_drift"],
            aesthetic_score=payload["aesthetic_score"],
            confidence=payload["confidence"],
            issues=issues,
            decision=payload["decision"],
            unknown_reason=payload["unknown_reason"],
            schema_version=payload["schema_version"],
        )
    except (TypeError, AttributeError) as exc:
        raise SemanticQualityReportValidationError(f"Q3 JSON type is invalid: {exc}") from exc


def _parse_issue(raw: object, index: int) -> SemanticQualityIssueV1:
    if not isinstance(raw, Mapping):
        raise SemanticQualityReportValidationError(f"issues[{index}] must be an object")
    if set(raw) - _ISSUE_KEYS:
        raise SemanticQualityReportValidationError(f"issues[{index}] contains unknown fields")
    required = {"code", "severity", "confidence"}
    if not required.issubset(raw):
        raise SemanticQualityReportValidationError(f"issues[{index}] misses required fields")
    observed_bbox = raw.get("observed_bbox")
    if observed_bbox is not None:
        if not isinstance(observed_bbox, list) or len(observed_bbox) != 4:
            raise SemanticQualityReportValidationError(
                f"issues[{index}].observed_bbox must be a four-item array"
            )
        observed_bbox = tuple(observed_bbox)
    evidence_refs = raw.get("evidence_refs", [])
    if not isinstance(evidence_refs, list):
        raise SemanticQualityReportValidationError(
            f"issues[{index}].evidence_refs must be an array"
        )
    return SemanticQualityIssueV1(
        code=raw["code"],
        severity=raw["severity"],
        confidence=raw["confidence"],
        expected_id=raw.get("expected_id"),
        observed_bbox=observed_bbox,
        evidence_refs=tuple(evidence_refs),
    )
