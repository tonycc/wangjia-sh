"""Q3 semantic-quality report contract (Stage B2 / Task B2.1).

Provider JSON is parsed strictly. Missing, malformed, or unknown fields are not
evidence of a render failure; the later adapter records those conditions as UNKNOWN.
This module has no provider, database, worker, or selected-asset behavior.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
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


def normalize_semantic_quality_report(
    report: SemanticQualityReportV1,
    *,
    wireframe_drives_fail: bool,
) -> tuple[SemanticQualityReportV1, dict[str, Any]]:
    """按服务端质量策略归一供应商 Q3 观测与最终裁决。

    供应商的 ``decision`` 不是交付策略。服务端从明确的结构指标补齐或提升
    error issue，再由 error issue 推导 PASS/FAIL；warning/info 保持非阻断。
    UNKNOWN 保持 UNKNOWN，避免把证据不足误装成确定性结论。
    """

    provider_issues = tuple(report.issues)
    suppressed_wireframe = False
    metric_promoted_codes: set[str] = set()
    normalized_issues: list[SemanticQualityIssueV1] = []
    seen: dict[tuple[object, ...], int] = {}
    severity_rank = {"info": 0, "warning": 1, "error": 2}

    for issue in provider_issues:
        if (
            issue.code == QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER
            and not wireframe_drives_fail
        ):
            suppressed_wireframe = True
            continue
        normalized_issue = issue
        key = (
            normalized_issue.code,
            normalized_issue.expected_id,
            normalized_issue.observed_bbox,
        )
        if key not in seen:
            normalized_issues.append(normalized_issue)
            seen[key] = len(normalized_issues) - 1
        elif severity_rank[normalized_issue.severity] > severity_rank[
            normalized_issues[seen[key]].severity
        ]:
            normalized_issues[seen[key]] = normalized_issue

    derived_codes: list[str] = []
    if report.decision != "UNKNOWN":
        metric_issues = (
            (not report.room_type_match, QUALITY_STRUCTURE_ROOM_TYPE_MISMATCH),
            (report.unexpected_opening_count > 0, QUALITY_STRUCTURE_OPENING_UNEXPECTED),
            (not report.opening_position_match, QUALITY_STRUCTURE_OPENING_POSITION_DRIFT),
            (
                not report.furniture_position_match,
                QUALITY_STRUCTURE_FURNITURE_POSITION_DRIFT,
            ),
            (
                not report.camera_composition_match,
                QUALITY_STRUCTURE_CAMERA_COMPOSITION_DRIFT,
            ),
            (report.severe_structure_drift, QUALITY_STRUCTURE_SEVERE_DRIFT),
            (
                wireframe_drives_fail and report.wireframe_or_placeholder_detected,
                QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER,
            ),
        )
        for is_present, code in metric_issues:
            if not is_present:
                continue
            matching_indexes = [
                index
                for index, issue in enumerate(normalized_issues)
                if issue.code == code
            ]
            if any(
                normalized_issues[index].severity == "error"
                for index in matching_indexes
            ):
                continue
            if matching_indexes:
                index = matching_indexes[0]
                normalized_issues[index] = replace(
                    normalized_issues[index], severity="error"
                )
                metric_promoted_codes.add(code)
            else:
                normalized_issues.append(
                    SemanticQualityIssueV1(
                        code=code,
                        severity="error",
                        confidence=report.confidence,
                    )
                )
                derived_codes.append(code)

    if report.decision == "UNKNOWN":
        decision = "UNKNOWN"
    else:
        decision = (
            "FAIL"
            if any(issue.severity == "error" for issue in normalized_issues)
            else "PASS"
        )

    normalized_wireframe = (
        report.wireframe_or_placeholder_detected if wireframe_drives_fail else False
    )
    normalized_issue_tuple = tuple(normalized_issues)
    if (
        normalized_wireframe == report.wireframe_or_placeholder_detected
        and normalized_issue_tuple == report.issues
        and decision == report.decision
    ):
        normalized = report
    else:
        normalized = replace(
            report,
            wireframe_or_placeholder_detected=normalized_wireframe,
            issues=normalized_issue_tuple,
            decision=decision,
        )
    diagnostics = {
        "provider_decision": report.decision,
        "normalized_decision": decision,
        "decision_changed": decision != report.decision,
        "derived_issue_codes": sorted(derived_codes),
        "metric_promoted_codes": sorted(metric_promoted_codes),
        "wireframe_suppressed": suppressed_wireframe
        or (report.wireframe_or_placeholder_detected and not wireframe_drives_fail),
        "raw_observation": {
            "wireframe_or_placeholder_detected": (
                report.wireframe_or_placeholder_detected
            ),
            "wireframe_issue_present": any(
                issue.code == QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER
                for issue in provider_issues
            ),
            "wireframe_issue_confidences": sorted(
                issue.confidence
                for issue in provider_issues
                if issue.code == QUALITY_STRUCTURE_WIREFRAME_OR_PLACEHOLDER
            ),
        },
    }
    return normalized, diagnostics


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


# ---------------------------------------------------------------------------
# 宽松接收 + 严格归一（Q3 response_invalid 稳定化）
# ---------------------------------------------------------------------------

# 可安全归一的标量字段：缺失或类型漂移时的保守默认值。
# 布尔结构字段默认 False（未证实即不判"通过/存在"），比例/置信度默认 0.0。
_NORMALIZE_BOOL_DEFAULT = False
_NORMALIZE_RATIO_DEFAULT = 0.0

#: decision 缺失/非法时，可从不完整响应归一为 UNKNOWN 的缺省 unknown_reason。
_FALLBACK_UNKNOWN_REASON = "response_invalid"


def parse_semantic_quality_report_lenient(
    payload: Mapping[str, Any],
) -> tuple[SemanticQualityReportV1 | None, dict[str, Any]]:
    """宽松接收 + 严格归一：把"格式漂移但语义可读"的响应救回为合法报告。

    与 ``parse_semantic_quality_report``（生产严格判定）的分工：
    - 本函数只在**响应可解析为 JSON 对象**时尝试归一——忽略未知字段、对缺失/
      类型漂移的标量字段用保守默认值补齐、decision 缺失/非法归一为 UNKNOWN；
    - 返回 ``(report, diagnostics)``：report 为归一后的合法报告（仍过
      ``SemanticQualityReportV1.__post_init__`` 的全部生产校验），diagnostics
      记录归一动作（忽略字段、补齐字段、decision 归一），供审计与诊断；
    - 真正不可读的（decision 字段彻底缺失且无法推断、issues 非数组、
      标量无法转数值）→ 返回 ``(None, diagnostics)``，由调用方判 response_invalid。

    归一后的报告是**保守**的：无法证实的结构字段一律 False、置信度 0.0，
    绝不把"读不清"包装成"质量好"。
    """
    diagnostics: dict[str, Any] = {
        "ignored_fields": sorted(set(payload) - _REQUIRED_REPORT_KEYS),
        "filled_fields": [],
        "decision_normalized": False,
    }
    if not isinstance(payload, Mapping):
        return None, {**diagnostics, "error": "payload is not an object"}

    normalized: dict[str, Any] = {}
    for key in _REQUIRED_REPORT_KEYS:
        if key in payload:
            normalized[key] = payload[key]

    # schema_version 必须精确匹配（防协议错配被误归一）。
    if normalized.get("schema_version") != SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION:
        return None, {**diagnostics, "error": "schema_version mismatch"}

    # 布尔结构字段：类型漂移（如 "true"/1/非布尔）→ 保守 False。
    for field in (
        "room_type_match", "opening_position_match", "furniture_position_match",
        "camera_composition_match", "wireframe_or_placeholder_detected",
        "severe_structure_drift",
    ):
        value = normalized.get(field)
        if not isinstance(value, bool):
            normalized[field] = _NORMALIZE_BOOL_DEFAULT
            diagnostics["filled_fields"].append(field)

    # 比例/置信度字段：可转 float 则保留并夹到 [0,1]，否则默认 0.0。
    for field in (
        "visible_opening_recall", "core_furniture_recall", "aesthetic_score", "confidence"
    ):
        value = normalized.get(field)
        coerced = _coerce_ratio(value)
        if coerced is None:
            normalized[field] = _NORMALIZE_RATIO_DEFAULT
            diagnostics["filled_fields"].append(field)
        else:
            normalized[field] = coerced

    # unexpected_opening_count：可转非负 int 则保留，否则默认 0。
    count = normalized.get("unexpected_opening_count")
    coerced_count = _coerce_non_negative_int(count)
    if coerced_count is None:
        normalized["unexpected_opening_count"] = 0
        diagnostics["filled_fields"].append("unexpected_opening_count")
    else:
        normalized["unexpected_opening_count"] = coerced_count

    # issues：非数组 → 空数组（可恢复）；数组项逐条尽力归一。
    issues_raw = normalized.get("issues")
    if not isinstance(issues_raw, list):
        normalized["issues"] = []
        diagnostics["filled_fields"].append("issues")
    else:
        normalized["issues"] = issues_raw

    # decision / unknown_reason：decision 缺失或非法 → UNKNOWN + fallback reason。
    decision = normalized.get("decision")
    if decision not in SEMANTIC_DECISIONS:
        normalized["decision"] = "UNKNOWN"
        normalized["unknown_reason"] = _FALLBACK_UNKNOWN_REASON
        diagnostics["decision_normalized"] = True
    elif decision == "UNKNOWN":
        if normalized.get("unknown_reason") not in UNKNOWN_REASONS:
            normalized["unknown_reason"] = _FALLBACK_UNKNOWN_REASON
    else:
        # PASS/FAIL：unknown_reason 必须为 None。
        if normalized.get("unknown_reason") is not None:
            normalized["unknown_reason"] = None

    try:
        report = parse_semantic_quality_report(normalized)
    except SemanticQualityReportValidationError as error:
        return None, {**diagnostics, "error": str(error)}
    return report, diagnostics


def _coerce_ratio(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value != value:  # NaN
            return None
        return max(0.0, min(1.0, float(value)))
    return None


def _coerce_non_negative_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer():
        return int(value) if value >= 0 else None
    return None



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
