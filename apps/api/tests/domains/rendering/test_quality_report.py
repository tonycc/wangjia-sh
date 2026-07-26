"""QualityReportV1 契约与 canonical hash 测试(阶段 B1 / Task B1.1,设计 §5.2/§5.3)。

钉住的契约:
- 冻结词表:decision/severity/report_type/mode 只取冻结值,越界构造即拒绝;
- canonical 文档只含 §5.2 列举字段,DB 身份/时间/审计元数据/message 一律不进 hash;
- 序列化固定:UTF-8、键递归字典序、issues 按 (code, object_id, bbox) +
  canonical 条目决胜键全序排序(任意排列同 hash,P2-7)、浮点按 schema
  小数位量化、-0 → 0、NaN/Infinity 显式拒绝;
- 同一份质量事实:字段构造顺序、issue 顺序、审计字段不同 → report_hash 恒同;
  任一质量事实字段变化 → report_hash 必变;
- 黄金 fixture:canonical 规则或词表被意外改动 → hash 对不上,测试立刻响亮失败;
- 黄金报告必须同时通过 eval/schemas/quality-report-v1.json 校验(Python 契约与
  JSON Schema 是同一份契约的两种表述,不允许漂移)。

只依赖纯数据与纯函数,不触数据库/网络/供应商。
"""

import hashlib
import itertools
import json
from pathlib import Path

import pytest

from app.domains.rendering.quality_report import (
    POLICY_VERSION_Q0_Q2_SHADOW_V1,
    QUALITY_REPORT_SCHEMA_VERSION,
    CanonicalizationError,
    ContractValidationError,
    QualityIssueV1,
    QualityMetricV1,
    QualityReportV1,
    canonical_report_document,
    compute_report_hash,
)
from tests.eval.eval_schema_helpers import (
    FORBIDDEN_MANIFEST_KEYWORDS,
    load_schema,
    validate,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_PATH = FIXTURES_DIR / "quality_report_v1_golden.json"

_HASH64 = tuple(c * 64 for c in "abcdef")
(
    SCENE_SPEC_HASH,
    CAMERA_HASH,
    LAYOUT_HASH,
    CONTROL_BUNDLE_HASH,
    ASSET_CONTENT_HASH,
    QUALITY_CONFIG_HASH,
) = _HASH64

ISSUE_OVEREXPOSED = QualityIssueV1(
    code="quality_technical_overexposed",
    severity="error",
    decision="FAIL",
    metric="highlight_clip_ratio",
    value=0.42,
    threshold=0.25,
    confidence=1.0,
    bbox=None,
    evidence={"scope": "global"},
    object_id=None,
    message="过曝高光裁切比例超阈值",
)

ISSUE_WIREFRAME_LOCAL = QualityIssueV1(
    code="quality_wireframe_leak_local",
    severity="warning",
    decision="UNKNOWN",
    metric="wireframe_local_coverage",
    value=0.12,
    threshold=0.1,
    confidence=0.8,
    bbox=(10, 20, 30, 40),
    evidence={"region": "top-left"},
    object_id="cabinet-01",
    message="局部线框泄漏",
)

METRIC_HIGHLIGHT = QualityMetricV1(
    name="highlight_clip_ratio", value=0.42, decision="FAIL", threshold=0.25
)
METRIC_BRIGHTNESS = QualityMetricV1(name="brightness_mean", value=0.61)


def _report(**overrides: object) -> QualityReportV1:
    """两份有效报告:一份 FAIL 全字段(含 issue/metric/message),一份 PASS 最小。"""
    kwargs: dict[str, object] = {
        "decision": "FAIL",
        "rule_versions": {
            "q0_reconciliation": "q0-reconciliation-v1",
            "q1_technical": "q1-technical-v1",
            "q2_artifacts": "q2-artifacts-v1",
        },
        "input_hashes": {
            "scene_spec_hash": SCENE_SPEC_HASH,
            "camera_hash": CAMERA_HASH,
            "layout_hash": LAYOUT_HASH,
            "control_bundle_hash": CONTROL_BUNDLE_HASH,
            "asset_content_hash": ASSET_CONTENT_HASH,
            "quality_config_hash": QUALITY_CONFIG_HASH,
        },
        "metrics": (METRIC_HIGHLIGHT, METRIC_BRIGHTNESS),
        "issues": (ISSUE_OVEREXPOSED, ISSUE_WIREFRAME_LOCAL),
        "source_attempt_id": "attempt-uuid-1",
        "created_at": "2026-07-26T10:00:00+00:00",
        "runtime_audit": {"host": "worker-1", "duration_ms": 123},
    }
    kwargs.update(overrides)
    return QualityReportV1(**kwargs)  # type: ignore[arg-type]


def _minimal_report(**overrides: object) -> QualityReportV1:
    kwargs: dict[str, object] = {
        "decision": "PASS",
        "rule_versions": {},
        "input_hashes": {},
        "metrics": (),
        "issues": (),
    }
    kwargs.update(overrides)
    return QualityReportV1(**kwargs)  # type: ignore[arg-type]


def _canonical_hash(canonical: dict) -> str:
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


class TestSchemaRoundTrip:
    """构造 → canonical 文档 → JSON 序列化 → 回读 → 重算 hash,全程一致。"""

    def test_canonical_document_shape_matches_design(self) -> None:
        doc = canonical_report_document(_report())
        assert doc == {
            "schema_version": QUALITY_REPORT_SCHEMA_VERSION,
            "policy_version": POLICY_VERSION_Q0_Q2_SHADOW_V1,
            "report_type": "deterministic",
            "mode": "shadow",
            "decision": "FAIL",
            "rule_versions": {
                "q0_reconciliation": "q0-reconciliation-v1",
                "q1_technical": "q1-technical-v1",
                "q2_artifacts": "q2-artifacts-v1",
            },
            "input": {
                "scene_spec_hash": SCENE_SPEC_HASH,
                "camera_hash": CAMERA_HASH,
                "layout_hash": LAYOUT_HASH,
                "control_bundle_hash": CONTROL_BUNDLE_HASH,
                "asset_content_hash": ASSET_CONTENT_HASH,
                "quality_config_hash": QUALITY_CONFIG_HASH,
            },
            "metrics": {
                "brightness_mean": {"value": 0.61},
                "highlight_clip_ratio": {"value": 0.42, "decision": "FAIL", "threshold": 0.25},
            },
            "issues": [
                {
                    "code": "quality_technical_overexposed",
                    "severity": "error",
                    "decision": "FAIL",
                    "metric": "highlight_clip_ratio",
                    "value": 0.42,
                    "threshold": 0.25,
                    "confidence": 1.0,
                    "bbox": None,
                    "evidence": {"scope": "global"},
                },
                {
                    "code": "quality_wireframe_leak_local",
                    "severity": "warning",
                    "decision": "UNKNOWN",
                    "metric": "wireframe_local_coverage",
                    "value": 0.12,
                    "threshold": 0.1,
                    "confidence": 0.8,
                    "bbox": [10, 20, 30, 40],
                    "object_id": "cabinet-01",
                    "evidence": {"region": "top-left"},
                },
            ],
        }

    def test_json_round_trip_preserves_hash(self) -> None:
        report = _report()
        before = compute_report_hash(report)
        doc = canonical_report_document(report)
        reloaded = json.loads(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
        assert _canonical_hash(reloaded) == before

    def test_report_hash_is_full_sha256_hex(self) -> None:
        report_hash = compute_report_hash(_report())
        assert len(report_hash) == 64
        int(report_hash, 16)

    def test_minimal_report_omits_optional_issue_fields(self) -> None:
        issue = QualityIssueV1(code="quality_technical_blank", severity="error", decision="FAIL")
        doc = canonical_report_document(_minimal_report(issues=(issue,)))
        assert doc["issues"] == [
            {
                "code": "quality_technical_blank",
                "severity": "error",
                "decision": "FAIL",
                "metric": None,
                "value": None,
                "threshold": None,
                "confidence": None,
                "bbox": None,
                "evidence": {},
            }
        ]


class TestVocabEnforcement:
    """冻结词表:越界值在构造期显式拒绝,不进 canonical/hash。"""

    def test_first_version_constants_are_frozen(self) -> None:
        report = _minimal_report()
        assert report.schema_version == "quality-report-v1"
        assert report.policy_version == "q0-q2-shadow-v1"
        assert report.report_type == "deterministic"
        assert report.mode == "shadow"

    def test_fixed_constants_cannot_be_overridden(self) -> None:
        with pytest.raises(ContractValidationError):
            _minimal_report(schema_version="quality-report-v2")
        with pytest.raises(ContractValidationError):
            _minimal_report(mode="hard_gate")

    @pytest.mark.parametrize("decision", ["PASS", "FAIL", "UNKNOWN"])
    def test_decision_vocab_accepts_frozen_values(self, decision: str) -> None:
        assert _minimal_report(decision=decision).decision == decision

    @pytest.mark.parametrize("decision", ["pass", "REVIEW", ""])
    def test_invalid_decision_rejected(self, decision: str) -> None:
        with pytest.raises(ContractValidationError):
            _minimal_report(decision=decision)

    @pytest.mark.parametrize("severity", ["info", "warning", "error"])
    def test_severity_vocab_accepts_frozen_values(self, severity: str) -> None:
        issue = QualityIssueV1(code="c", severity=severity, decision="PASS")
        assert issue.severity == severity

    def test_invalid_severity_rejected(self) -> None:
        with pytest.raises(ContractValidationError):
            QualityIssueV1(code="c", severity="critical", decision="PASS")

    def test_invalid_issue_decision_rejected(self) -> None:
        with pytest.raises(ContractValidationError):
            QualityIssueV1(code="c", severity="error", decision="fail")

    def test_invalid_metric_decision_rejected(self) -> None:
        with pytest.raises(ContractValidationError):
            QualityMetricV1(name="m", value=0.1, decision="REVIEW")

    def test_bbox_must_be_four_numbers(self) -> None:
        with pytest.raises(ContractValidationError):
            QualityIssueV1(code="c", severity="error", decision="FAIL", bbox=(1, 2, 3))  # type: ignore[arg-type]

    def test_duplicate_metric_names_rejected(self) -> None:
        with pytest.raises(ContractValidationError):
            _minimal_report(metrics=(METRIC_BRIGHTNESS, METRIC_BRIGHTNESS))

    def test_empty_issue_code_rejected(self) -> None:
        with pytest.raises(ContractValidationError):
            QualityIssueV1(code="", severity="error", decision="FAIL")

    def test_unknown_input_hash_key_rejected(self) -> None:
        # INPUT_HASH_FIELDS 是冻结键表:子集允许,键名拼写错误必须在构造期暴露,
        # 否则 typo 键静默进入 canonical 文档,对账时表现为 input 缺项而非显式失败。
        bad_input = dict(_minimal_report().input_hashes)
        bad_input["scene_spec_hsah"] = SCENE_SPEC_HASH
        with pytest.raises(ContractValidationError, match="未知键"):
            _minimal_report(input_hashes=bad_input)

    def test_input_hash_subset_allowed(self) -> None:
        report = _minimal_report(input_hashes={"scene_spec_hash": SCENE_SPEC_HASH})
        assert canonical_report_document(report)["input"] == {"scene_spec_hash": SCENE_SPEC_HASH}


class TestHashStability:
    """同一份质量事实 → 同一 report_hash,与构造顺序/审计字段无关。"""

    def test_same_content_same_hash_across_constructions(self) -> None:
        assert compute_report_hash(_report()) == compute_report_hash(_report())

    def test_input_hash_insertion_order_irrelevant(self) -> None:
        reordered_input = dict(reversed(list(_report().input_hashes.items())))
        assert compute_report_hash(_report(input_hashes=reordered_input)) == compute_report_hash(
            _report()
        )

    def test_rule_versions_insertion_order_irrelevant(self) -> None:
        reordered_rules = dict(reversed(list(_report().rule_versions.items())))
        assert compute_report_hash(_report(rule_versions=reordered_rules)) == compute_report_hash(
            _report()
        )

    def test_input_contains_six_frozen_hash_fields(self) -> None:
        # §5.3 input 六项字段名冻结;增删字段 = 契约变化,测试必须同步评审
        assert set(_report().input_hashes) == {
            "scene_spec_hash",
            "camera_hash",
            "layout_hash",
            "control_bundle_hash",
            "asset_content_hash",
            "quality_config_hash",
        }

    def test_issue_order_irrelevant(self) -> None:
        scrambled = (ISSUE_WIREFRAME_LOCAL, ISSUE_OVEREXPOSED)
        assert compute_report_hash(_report(issues=scrambled)) == compute_report_hash(_report())

    def test_metric_order_irrelevant(self) -> None:
        scrambled = (METRIC_BRIGHTNESS, METRIC_HIGHLIGHT)
        assert compute_report_hash(_report(metrics=scrambled)) == compute_report_hash(_report())

    def test_evidence_key_order_irrelevant(self) -> None:
        issue = QualityIssueV1(
            code="quality_technical_overexposed",
            severity="error",
            decision="FAIL",
            evidence={"b": 2, "a": 1},
        )
        same = QualityIssueV1(
            code="quality_technical_overexposed",
            severity="error",
            decision="FAIL",
            evidence={"a": 1, "b": 2},
        )
        assert compute_report_hash(_minimal_report(issues=(issue,))) == compute_report_hash(
            _minimal_report(issues=(same,))
        )

    def test_distinct_assets_may_share_report_hash(self) -> None:
        # §5.2:相同 report_hash 仅表示质量事实内容相同;不同资产由 DB 唯一键区分,
        # canonical 文档不含 asset 身份,天然允许 hash 相同而不合并。
        assert compute_report_hash(_minimal_report()) == compute_report_hash(_minimal_report())


class TestHashExclusions:
    """§5.2 排除项:身份、时间、运行审计、message 一律不改变 report_hash。"""

    @pytest.mark.parametrize(
        ("field", "other"),
        [
            ("source_attempt_id", "attempt-uuid-2"),
            ("created_at", "2026-07-27T00:00:00+00:00"),
            ("runtime_audit", {"host": "worker-2", "duration_ms": 999, "cost": 1.5}),
        ],
    )
    def test_runtime_fields_excluded(self, field: str, other: object) -> None:
        assert compute_report_hash(_report()) == compute_report_hash(_report(**{field: other}))

    def test_issue_message_excluded(self) -> None:
        reworded = QualityIssueV1(
            code=ISSUE_OVEREXPOSED.code,
            severity=ISSUE_OVEREXPOSED.severity,
            decision=ISSUE_OVEREXPOSED.decision,
            metric=ISSUE_OVEREXPOSED.metric,
            value=ISSUE_OVEREXPOSED.value,
            threshold=ISSUE_OVEREXPOSED.threshold,
            confidence=ISSUE_OVEREXPOSED.confidence,
            bbox=ISSUE_OVEREXPOSED.bbox,
            evidence=ISSUE_OVEREXPOSED.evidence,
            object_id=ISSUE_OVEREXPOSED.object_id,
            message="完全不同的排障文案",
        )
        assert compute_report_hash(_report(issues=(reworded, ISSUE_WIREFRAME_LOCAL))) == (
            compute_report_hash(_report())
        )

    def test_canonical_document_has_no_identity_keys(self) -> None:
        doc = canonical_report_document(_report())
        forbidden = {
            "id",
            "tenant_id",
            "render_scene_id",
            "render_asset_id",
            "source_attempt_id",
            "created_at",
            "report_hash",
            "message",
            "runtime_audit",
        }
        assert forbidden.isdisjoint(doc)
        for issue in doc["issues"]:
            assert "message" not in issue


class TestHashSensitivity:
    """任一质量事实字段变化 → report_hash 必变。"""

    def test_decision_change_changes_hash(self) -> None:
        assert compute_report_hash(_report(decision="UNKNOWN")) != compute_report_hash(_report())

    def test_metric_value_change_changes_hash(self) -> None:
        changed = QualityMetricV1(
            name="highlight_clip_ratio", value=0.43, decision="FAIL", threshold=0.25
        )
        assert compute_report_hash(_report(metrics=(changed, METRIC_BRIGHTNESS))) != (
            compute_report_hash(_report())
        )

    def test_issue_code_change_changes_hash(self) -> None:
        changed = QualityIssueV1(
            code="quality_technical_underexposed",
            severity=ISSUE_OVEREXPOSED.severity,
            decision=ISSUE_OVEREXPOSED.decision,
            metric=ISSUE_OVEREXPOSED.metric,
            value=ISSUE_OVEREXPOSED.value,
            threshold=ISSUE_OVEREXPOSED.threshold,
            confidence=ISSUE_OVEREXPOSED.confidence,
            bbox=ISSUE_OVEREXPOSED.bbox,
            evidence=ISSUE_OVEREXPOSED.evidence,
        )
        assert compute_report_hash(_report(issues=(changed, ISSUE_WIREFRAME_LOCAL))) != (
            compute_report_hash(_report())
        )

    def test_input_hash_change_changes_hash(self) -> None:
        other_input = dict(_report().input_hashes)
        other_input["asset_content_hash"] = f"{0:064x}"
        assert compute_report_hash(_report(input_hashes=other_input)) != compute_report_hash(
            _report()
        )

    def test_rule_version_change_changes_hash(self) -> None:
        other_rules = dict(_report().rule_versions)
        other_rules["q2_artifacts"] = "q2-artifacts-v2"
        assert compute_report_hash(_report(rule_versions=other_rules)) != compute_report_hash(
            _report()
        )


class TestFloatNormalization:
    """浮点按字段 schema 小数位量化:同值不同二进制表示 → 同 hash;非法浮点显式拒绝。"""

    def test_quantization_collapses_noise(self) -> None:
        noisy = QualityMetricV1(name="highlight_clip_ratio", value=0.420000001)
        assert compute_report_hash(_minimal_report(metrics=(noisy,))) == compute_report_hash(
            _minimal_report(metrics=(QualityMetricV1(name="highlight_clip_ratio", value=0.42),))
        )

    def test_quantization_keeps_real_differences(self) -> None:
        changed = QualityMetricV1(name="highlight_clip_ratio", value=0.420001)
        assert compute_report_hash(_minimal_report(metrics=(changed,))) != compute_report_hash(
            _minimal_report(metrics=(QualityMetricV1(name="highlight_clip_ratio", value=0.42),))
        )

    def test_negative_zero_normalized(self) -> None:
        doc = canonical_report_document(
            _minimal_report(metrics=(QualityMetricV1(name="m", value=-0.0),))
        )
        assert doc["metrics"]["m"]["value"] == 0.0
        assert json.dumps(doc["metrics"]["m"]["value"]) == "0.0"

    def test_issue_float_fields_quantized(self) -> None:
        issue = QualityIssueV1(
            code="c",
            severity="error",
            decision="FAIL",
            value=0.420000001,
            threshold=-0.0,
            confidence=0.999999999,
        )
        doc = canonical_report_document(_minimal_report(issues=(issue,)))
        assert doc["issues"][0]["value"] == 0.42
        assert doc["issues"][0]["threshold"] == 0.0
        assert doc["issues"][0]["confidence"] == 1.0

    def test_bbox_quantized(self) -> None:
        issue = QualityIssueV1(
            code="c",
            severity="error",
            decision="FAIL",
            bbox=(10.0000001, 20, 30, 40),
        )
        doc = canonical_report_document(_minimal_report(issues=(issue,)))
        assert doc["issues"][0]["bbox"] == [10.0, 20.0, 30.0, 40.0]

    def test_evidence_floats_quantized_and_ordered(self) -> None:
        issue = QualityIssueV1(
            code="c",
            severity="error",
            decision="FAIL",
            evidence={"z": 0.420000001, "a": [1.0000001, -0.0]},
        )
        doc = canonical_report_document(_minimal_report(issues=(issue,)))
        assert doc["issues"][0]["evidence"] == {"z": 0.42, "a": [1.0, 0.0]}

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_metric_rejected(self, bad: float) -> None:
        with pytest.raises(CanonicalizationError, match="非有限浮点"):
            compute_report_hash(_minimal_report(metrics=(QualityMetricV1(name="m", value=bad),)))

    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_finite_evidence_rejected(self, bad: float) -> None:
        issue = QualityIssueV1(code="c", severity="error", decision="FAIL", evidence={"x": bad})
        with pytest.raises(CanonicalizationError):
            compute_report_hash(_minimal_report(issues=(issue,)))

    def test_non_finite_bbox_rejected(self) -> None:
        issue = QualityIssueV1(
            code="c",
            severity="error",
            decision="FAIL",
            bbox=(0, 0, float("inf"), 1),
        )
        with pytest.raises(CanonicalizationError):
            compute_report_hash(_minimal_report(issues=(issue,)))

    def test_non_string_evidence_key_rejected(self) -> None:
        # JSON object key 只能是字符串;tuple 键会在 json.dumps 阶段以 TypeError 裸炸,
        # 契约要求在 canonical 化时以明确错误拒绝。
        issue = QualityIssueV1(
            code="c",
            severity="error",
            decision="FAIL",
            evidence={(1, 2): "bad"},  # type: ignore[dict-item]
        )
        with pytest.raises(CanonicalizationError, match="键必须是字符串"):
            compute_report_hash(_minimal_report(issues=(issue,)))

    def test_non_json_evidence_value_rejected(self) -> None:
        issue = QualityIssueV1(
            code="c",
            severity="error",
            decision="FAIL",
            evidence={"blob": b"bytes"},  # type: ignore[dict-item]
        )
        with pytest.raises(CanonicalizationError, match="非 JSON 原生类型"):
            compute_report_hash(_minimal_report(issues=(issue,)))


class TestIssueSorting:
    """issues canonical 排序:(code, object_id, bbox),与构造顺序无关。"""

    def test_sorted_by_code_then_object_id_then_bbox(self) -> None:
        issues = (
            QualityIssueV1(code="b_code", severity="info", decision="PASS"),
            QualityIssueV1(code="a_code", severity="info", decision="PASS", object_id="z"),
            QualityIssueV1(
                code="a_code", severity="info", decision="PASS", object_id="y", bbox=(0, 0, 9, 9)
            ),
            QualityIssueV1(
                code="a_code", severity="info", decision="PASS", object_id="y", bbox=(0, 0, 1, 1)
            ),
            QualityIssueV1(code="a_code", severity="info", decision="PASS"),
        )
        doc = canonical_report_document(_minimal_report(issues=issues))
        codes = [(i["code"], i.get("object_id"), i["bbox"]) for i in doc["issues"]]
        assert codes == [
            ("a_code", None, None),
            ("a_code", "y", [0.0, 0.0, 1.0, 1.0]),
            ("a_code", "y", [0.0, 0.0, 9.0, 9.0]),
            ("a_code", "z", None),
            ("b_code", None, None),
        ]


class TestIssueSortPermutationInvariance:
    """P2-7 修复钉住:issues canonical 排序是 canonical 内容上的全序——同一组
    issue 的任意排列必须得到同一份 canonical 文档与同一个 report_hash。

    修复前 (code, object_id, bbox) 相同但其余字段不同的 issue 落在稳定排序的
    构造顺序上,排列即产生不同 hash,违反 §5.2「相同质量事实 → 相同 hash」。
    """

    # 两条 issue 共享 (code, object_id=None, bbox=None),value/evidence 不同:
    # 修复前排序键完全相等,canonical 顺序由构造顺序泄漏决定。
    _COLLIDING_ISSUES = (
        QualityIssueV1(
            code="quality_technical_overexposed",
            severity="error",
            decision="FAIL",
            metric="highlight_clip_ratio",
            value=0.42,
            threshold=0.25,
            confidence=1.0,
            evidence={"region": "a"},
        ),
        QualityIssueV1(
            code="quality_technical_overexposed",
            severity="error",
            decision="FAIL",
            metric="highlight_clip_ratio",
            value=0.99,
            threshold=0.25,
            confidence=1.0,
            evidence={"region": "b"},
        ),
    )

    def test_same_sort_key_different_content_permuted(self) -> None:
        forward = compute_report_hash(_minimal_report(issues=self._COLLIDING_ISSUES))
        backward = compute_report_hash(
            _minimal_report(issues=tuple(reversed(self._COLLIDING_ISSUES)))
        )
        assert forward == backward

    def test_colliding_issues_have_deterministic_canonical_order(self) -> None:
        forward_doc = canonical_report_document(_minimal_report(issues=self._COLLIDING_ISSUES))
        backward_doc = canonical_report_document(
            _minimal_report(issues=tuple(reversed(self._COLLIDING_ISSUES)))
        )
        assert forward_doc["issues"] == backward_doc["issues"]
        # 并列落在最终决胜键(整条 canonical 条目的规范化 JSON)上:0.42 排在 0.99 前
        assert [issue["value"] for issue in forward_doc["issues"]] == [0.42, 0.99]

    def test_bbox_micro_noise_does_not_change_canonical_issue_order(self) -> None:
        """排序必须基于量化后的 bbox，而不是未进入报告的原始浮点。"""
        def issues(first_bbox: float, second_bbox: float) -> tuple[QualityIssueV1, ...]:
            return (
                QualityIssueV1(
                    code="quality_wireframe_leak_local",
                    severity="warning",
                    decision="UNKNOWN",
                    value=0.42,
                    bbox=(first_bbox, 0, 1, 1),
                ),
                QualityIssueV1(
                    code="quality_wireframe_leak_local",
                    severity="warning",
                    decision="UNKNOWN",
                    value=0.99,
                    bbox=(second_bbox, 0, 1, 1),
                ),
            )

        # 两个坐标在 v1 的六位精度下均为 0.0；交换原始噪声归属不应改变 hash。
        first = compute_report_hash(_minimal_report(issues=issues(0.0000004, 0.00000049)))
        second = compute_report_hash(_minimal_report(issues=issues(0.00000049, 0.0000004)))
        assert first == second

    def test_all_permutations_share_one_hash(self) -> None:
        issues = (
            self._COLLIDING_ISSUES[0],
            self._COLLIDING_ISSUES[1],
            QualityIssueV1(
                code="quality_technical_overexposed",
                severity="warning",
                decision="UNKNOWN",
                metric="highlight_clip_ratio",
                value=0.5,
                threshold=0.25,
                confidence=0.7,
            ),
            QualityIssueV1(
                code="quality_wireframe_leak_local",
                severity="warning",
                decision="UNKNOWN",
                metric="wireframe_local_coverage",
                value=0.12,
                threshold=0.1,
                confidence=0.8,
                bbox=(10, 20, 30, 40),
                evidence={"region": "top-left"},
                object_id="cabinet-01",
            ),
            QualityIssueV1(code="quality_technical_blank", severity="info", decision="PASS"),
        )
        hashes = {
            compute_report_hash(_minimal_report(issues=perm))
            for perm in itertools.permutations(issues)
        }
        assert len(hashes) == 1, f"排列改变了 report_hash: {len(hashes)} 个不同值"

    def test_duplicate_identical_issues_kept(self) -> None:
        # 完全重复的 issue 相邻保留(逐字节相同,相互顺序无意义),不丢弃、不报错
        issues = (ISSUE_WIREFRAME_LOCAL, ISSUE_WIREFRAME_LOCAL, ISSUE_OVEREXPOSED)
        doc = canonical_report_document(_minimal_report(issues=issues))
        assert len(doc["issues"]) == 3
        assert doc["issues"][0]["code"] == "quality_technical_overexposed"
        assert doc["issues"][1] == doc["issues"][2]
        assert doc["issues"][1]["code"] == "quality_wireframe_leak_local"



class TestGoldenFixture:
    """向后不兼容守卫:canonical 规则/词表任何意外变化 → 黄金 hash 立即对不上。"""

    def test_golden_fixture_matches_current_contract(self) -> None:
        golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        assert golden["schema_version"] == QUALITY_REPORT_SCHEMA_VERSION
        assert golden["policy_version"] == POLICY_VERSION_Q0_Q2_SHADOW_V1

        report = _minimal_report(
            decision=golden["decision"],
            rule_versions=golden["rule_versions"],
            input_hashes=golden["input"],
            metrics=tuple(
                QualityMetricV1(
                    name=name,
                    value=entry["value"],
                    decision=entry.get("decision"),
                    threshold=entry.get("threshold"),
                )
                for name, entry in golden["metrics"].items()
            ),
            issues=tuple(
                QualityIssueV1(
                    code=issue["code"],
                    severity=issue["severity"],
                    decision=issue["decision"],
                    metric=issue.get("metric"),
                    value=issue.get("value"),
                    threshold=issue.get("threshold"),
                    confidence=issue.get("confidence"),
                    bbox=tuple(issue["bbox"]) if issue.get("bbox") is not None else None,
                    evidence=issue.get("evidence", {}),
                    object_id=issue.get("object_id"),
                    message=issue.get("message"),
                )
                for issue in golden["issues"]
            ),
        )
        assert canonical_report_document(report) == golden["canonical_document"]
        assert compute_report_hash(report) == golden["expected_report_hash"]

    def test_golden_report_validates_against_json_schema(self) -> None:
        golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        schema = load_schema("quality-report-v1")
        validate(golden["report"], schema)


class TestJsonSchemaContract:
    """Python 契约与 eval/schemas/quality-report-v1.json 是同一份契约的两种表述。"""

    def test_canonical_document_validates_against_schema(self) -> None:
        schema = load_schema("quality-report-v1")
        validate(canonical_report_document(_report()), schema)
        validate(canonical_report_document(_minimal_report()), schema)

    def test_schema_rejects_unknown_decision(self) -> None:
        doc = canonical_report_document(_minimal_report())
        doc["decision"] = "REVIEW"
        with pytest.raises(AssertionError):
            validate(doc, load_schema("quality-report-v1"))

    def test_schema_rejects_hard_gate_mode(self) -> None:
        doc = canonical_report_document(_minimal_report())
        doc["mode"] = "hard_gate"
        with pytest.raises(AssertionError):
            validate(doc, load_schema("quality-report-v1"))

    def test_schema_rejects_missing_required_issue_field(self) -> None:
        doc = canonical_report_document(_report())
        del doc["issues"][0]["severity"]
        with pytest.raises(AssertionError):
            validate(doc, load_schema("quality-report-v1"))

    def test_schema_rejects_extra_top_level_field(self) -> None:
        doc = canonical_report_document(_minimal_report())
        doc["tenant_id"] = "tenant-1"
        with pytest.raises(AssertionError):
            validate(doc, load_schema("quality-report-v1"))


class TestSchemaFixturesDesensitized:
    """fixture 脱敏(§11):递归扫描禁止出现 plan id/小区/地址/手机号等关键词。"""

    def test_golden_fixture_contains_no_forbidden_keywords(self) -> None:
        text = GOLDEN_PATH.read_text(encoding="utf-8")
        for keyword in FORBIDDEN_MANIFEST_KEYWORDS:
            assert keyword not in text, f"fixture 夹带脱敏禁止内容: {keyword}"
