"""阶段 C 恢复策略、决策和局部编辑的版本化纯契约。

本模块不读数据库、不调用供应商，也不改变场景状态。它只冻结 C1 所需的
schema、canonical JSON/hash 和 fail-closed 校验，供后续 C2-C8 复用。
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

RECOVERY_POLICY_SCHEMA_VERSION = "recovery-policy-v1"
REPAIR_REGION_SCHEMA_VERSION = "repair-region-v1"
RECOVERY_DECISION_SCHEMA_VERSION = "recovery-decision-v1"
EDIT_COMPARISON_REPORT_SCHEMA_VERSION = "edit-comparison-report-v1"

RECOVERY_MODE_OFF = "off"
RECOVERY_MODE_PLAN_ONLY = "plan_only"
RECOVERY_MODE_EXECUTE = "execute"
RECOVERY_MODES = frozenset(
    {RECOVERY_MODE_OFF, RECOVERY_MODE_PLAN_ONLY, RECOVERY_MODE_EXECUTE}
)

QUALITY_ADMISSION_UNSET = "UNSET"
QUALITY_ADMISSION_GO = "GO"
QUALITY_ADMISSION_EXTEND = "EXTEND"
QUALITY_ADMISSION_NO_GO = "NO_GO"

RECOVERY_ACTION_ACCEPT_PRIMARY = "ACCEPT_PRIMARY"
RECOVERY_ACTION_LOCAL_BBOX_REPAIR = "LOCAL_BBOX_REPAIR"
RECOVERY_ACTION_GLOBAL_REGENERATE = "GLOBAL_REGENERATE"
RECOVERY_ACTION_USE_BACKUP_MODEL = "USE_BACKUP_MODEL"
RECOVERY_ACTION_FAIL = "FAIL"
RECOVERY_ACTION_DEFER = "DEFER"

RECOVERY_SCOPE_NONE = "none"
RECOVERY_SCOPE_LOCAL = "local"
RECOVERY_SCOPE_GLOBAL = "global"
RECOVERY_SCOPE_PROVIDER = "provider"

EDIT_ACCEPTED = "EDIT_ACCEPTED"
EDIT_REJECTED_DRIFT = "EDIT_REJECTED_DRIFT"
EDIT_REJECTED_QUALITY = "EDIT_REJECTED_QUALITY"
EDIT_UNCERTAIN = "EDIT_UNCERTAIN"

_HASH_LENGTH = 64
_DECIMAL_PLACES = 6
_QUANTUM = Decimal("0.000001")


class RecoveryContractError(ValueError):
    """恢复契约或 canonical 化输入不符合冻结 schema。"""


def _validate_hash(value: str, field_name: str, *, allow_empty: bool = False) -> str:
    if allow_empty and value == "":
        return value
    if len(value) != _HASH_LENGTH or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"{field_name} 必须是 {_HASH_LENGTH} 位小写 SHA-256")
    return value


def _normalize_float(value: float) -> float:
    if not math.isfinite(value):
        raise RecoveryContractError("canonical 文档不允许 NaN 或 Infinity")
    normalized = Decimal(str(value)).quantize(_QUANTUM, rounding=ROUND_HALF_EVEN)
    if normalized == 0:
        return 0.0
    return float(normalized)


def _canonicalize(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, float):
        return _normalize_float(value)
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return _normalize_float(float(value))
    if isinstance(value, dict):
        return {str(key): _canonicalize(raw) for key, raw in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(item) for item in value]
    raise RecoveryContractError(f"canonical 文档含不支持类型: {type(value).__name__}")


def canonical_recovery_json(payload: object) -> str:
    """阶段 C canonical JSON：UTF-8、递归键排序、紧凑分隔符、6 位浮点。"""

    return json.dumps(
        _canonicalize(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_recovery_sha256(payload: object) -> str:
    return hashlib.sha256(canonical_recovery_json(payload).encode("utf-8")).hexdigest()


class _FrozenContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RecoveryPolicyV1(_FrozenContract):
    schema_version: Literal["recovery-policy-v1"] = RECOVERY_POLICY_SCHEMA_VERSION
    mode: Literal["off", "plan_only", "execute"] = RECOVERY_MODE_OFF
    policy_version: str = "recovery-v1"
    max_generation_attempts: int = Field(default=2, ge=1, le=2)
    max_repair_attempts: int = Field(default=1, ge=0, le=1)
    max_total_cost_fen: int = Field(default=0, ge=0)
    deadline_seconds: int = Field(default=0, ge=0)
    repair_region_policy_version: str = "repair-region-v1"
    edit_comparison_policy_version: str = "edit-comparison-v1"
    quality_admission_decision: Literal["UNSET", "GO", "EXTEND", "NO_GO"] = (
        QUALITY_ADMISSION_EXTEND
    )
    quality_admission_record_hash: str = ""
    quality_policy_hash: str = ""
    quality_model_config_hash: str = ""
    primary_model_config_hash: str = ""
    repair_model_config_hash: str = ""
    backup_model_config_hash: str | None = None
    q3_required: bool = True

    @field_validator(
        "quality_admission_record_hash",
        "quality_policy_hash",
        "quality_model_config_hash",
        "primary_model_config_hash",
        "repair_model_config_hash",
    )
    @classmethod
    def _validate_optional_hash(cls, value: str, info: Any) -> str:
        return _validate_hash(value, info.field_name, allow_empty=True)

    @field_validator("backup_model_config_hash")
    @classmethod
    def _validate_backup_hash(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_hash(value, "backup_model_config_hash")

    @model_validator(mode="after")
    def _validate_execute_requirements(self) -> RecoveryPolicyV1:
        if not self.policy_version:
            raise ValueError("policy_version 不能为空")
        if not self.repair_region_policy_version or not self.edit_comparison_policy_version:
            raise ValueError("repair/comparison policy version 不能为空")
        if self.mode != RECOVERY_MODE_EXECUTE:
            return self
        if self.max_total_cost_fen <= 0 or self.deadline_seconds <= 0:
            raise ValueError("execute 必须设置正数成本上限和 deadline")
        required_hashes = {
            "primary_model_config_hash": self.primary_model_config_hash,
            "repair_model_config_hash": self.repair_model_config_hash,
        }
        if self.q3_required:
            if self.quality_admission_decision != QUALITY_ADMISSION_GO:
                raise ValueError("Q3 enforce 的 execute 需要质量准入 GO")
            required_hashes.update(
                {
                    "quality_admission_record_hash": self.quality_admission_record_hash,
                    "quality_policy_hash": self.quality_policy_hash,
                    "quality_model_config_hash": self.quality_model_config_hash,
                }
            )
        missing = [name for name, value in required_hashes.items() if not value]
        if missing:
            raise ValueError(f"execute 缺少冻结 hash: {', '.join(missing)}")
        return self

    def canonical_document(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @property
    def policy_hash(self) -> str:
        return canonical_recovery_sha256(self.canonical_document())


class RepairRegionV1(_FrozenContract):
    schema_version: Literal["repair-region-v1"] = REPAIR_REGION_SCHEMA_VERSION
    target_object_id: str = Field(min_length=1)
    source: Literal["instance_expected", "instance_expected_observed_union", "q2_region"]
    coordinate_space: Literal["source_candidate_normalized_v1"] = (
        "source_candidate_normalized_v1"
    )
    source_asset_content_hash: str
    normalized_bbox: tuple[float, float, float, float]
    pixel_bbox: tuple[int, int, int, int]
    source_width: int = Field(gt=0)
    source_height: int = Field(gt=0)
    padding_policy_version: str = Field(min_length=1)

    @field_validator("source_asset_content_hash")
    @classmethod
    def _validate_source_hash(cls, value: str) -> str:
        return _validate_hash(value, "source_asset_content_hash")

    @model_validator(mode="after")
    def _validate_bboxes(self) -> RepairRegionV1:
        x1, y1, x2, y2 = self.normalized_bbox
        if not all(math.isfinite(value) for value in self.normalized_bbox):
            raise ValueError("normalized_bbox 不允许非有限值")
        if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
            raise ValueError("normalized_bbox 必须位于 [0,1] 且 x1<x2、y1<y2")
        px1, py1, px2, py2 = self.pixel_bbox
        if not (0 <= px1 < px2 <= self.source_width and 0 <= py1 < py2 <= self.source_height):
            raise ValueError("pixel_bbox 必须位于源候选实际画布内")
        return self

    def canonical_document(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @property
    def region_hash(self) -> str:
        return canonical_recovery_sha256(self.canonical_document())


class RecoveryDecisionV1(_FrozenContract):
    schema_version: Literal["recovery-decision-v1"] = RECOVERY_DECISION_SCHEMA_VERSION
    policy_version: str = Field(min_length=1)
    mode: Literal["plan_only", "execute"]
    action: Literal[
        "ACCEPT_PRIMARY",
        "LOCAL_BBOX_REPAIR",
        "GLOBAL_REGENERATE",
        "USE_BACKUP_MODEL",
        "FAIL",
        "DEFER",
    ]
    scope: Literal["none", "local", "global", "provider"]
    source_asset_content_hash: str
    source_report_hashes: tuple[str, ...] = ()
    issue_codes: tuple[str, ...] = ()
    target_object_ids: tuple[str, ...] = ()
    repair_region: RepairRegionV1 | None = None
    generation_attempts_used: int = Field(ge=0, le=2)
    repair_attempts_used: int = Field(ge=0, le=1)
    projected_cost_fen: int = Field(ge=0)
    budget_remaining_fen: int = Field(ge=0)
    reason_code: str = Field(min_length=1)

    @field_validator("source_asset_content_hash")
    @classmethod
    def _validate_source_hash(cls, value: str) -> str:
        return _validate_hash(value, "source_asset_content_hash")

    @field_validator("source_report_hashes")
    @classmethod
    def _normalize_report_hashes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(sorted({_validate_hash(item, "source_report_hash") for item in value}))
        return normalized

    @field_validator("issue_codes", "target_object_ids")
    @classmethod
    def _normalize_identifiers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("标识符不能为空")
        return tuple(sorted(set(value)))

    @model_validator(mode="after")
    def _validate_action_shape(self) -> RecoveryDecisionV1:
        if self.action == RECOVERY_ACTION_LOCAL_BBOX_REPAIR and self.repair_region is None:
            raise ValueError("LOCAL_BBOX_REPAIR 必须携带 repair_region")
        if self.action != RECOVERY_ACTION_LOCAL_BBOX_REPAIR and self.repair_region is not None:
            raise ValueError("仅 LOCAL_BBOX_REPAIR 可携带 repair_region")
        return self

    def canonical_document(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @property
    def decision_hash(self) -> str:
        return canonical_recovery_sha256(self.canonical_document())


class EditComparisonReportV1(_FrozenContract):
    schema_version: Literal["edit-comparison-report-v1"] = EDIT_COMPARISON_REPORT_SCHEMA_VERSION
    policy_version: str = Field(min_length=1)
    source_asset_content_hash: str
    candidate_asset_content_hash: str
    repair_region_hash: str
    dimension_match: bool
    crop_and_fov_match: bool
    target_region_improvement: Literal["pass", "fail", "unknown"]
    protected_region_pixel_drift: float = Field(ge=0)
    protected_region_edge_drift: float = Field(ge=0)
    opening_structure_result: Literal["pass", "fail", "unknown"]
    q3_candidate_result: Literal["pass", "fail", "unknown"]
    decision: Literal[
        "EDIT_ACCEPTED",
        "EDIT_REJECTED_DRIFT",
        "EDIT_REJECTED_QUALITY",
        "EDIT_UNCERTAIN",
    ]
    issue_codes: tuple[str, ...] = ()
    metrics: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "source_asset_content_hash", "candidate_asset_content_hash", "repair_region_hash"
    )
    @classmethod
    def _validate_hashes(cls, value: str, info: Any) -> str:
        return _validate_hash(value, info.field_name)

    @field_validator("issue_codes")
    @classmethod
    def _normalize_issue_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("issue_codes 不允许空值")
        return tuple(sorted(set(value)))

    def canonical_document(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @property
    def report_hash(self) -> str:
        return canonical_recovery_sha256(self.canonical_document())
