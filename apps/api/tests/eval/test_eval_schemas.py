"""评测 manifest 与人工标注 schema 测试(阶段 B1 / Task B1.1,设计 §6.4/§11)。

钉住的契约:
- manifest:schema_version 固定 eval-manifest-v1;case 以 alias + 分层维度 + 内容 hash
  标识,outputs_per_case >= 3(设计冻结决定 #6),split ∈ {calibration, holdout};
- annotation:schema_version 固定 human-annotation-v1;双评分员 alias + 技术质量/Q2
  伪影标签 + 分歧仲裁(agree/adjudicated),只引用 case alias 与 attempt/output alias,
  绝不出现内部 DB id;
- 两份 schema 的合法样例通过、缺必填/越枚举/夹带身份字段被拒;
- 脱敏扫描(FORBIDDEN_MANIFEST_KEYWORDS + 手机号形态)对样例本身生效。

只依赖纯数据与本地 schema 文件,不触数据库/网络/供应商。
"""

import pytest

from tests.eval.eval_schema_helpers import (
    assert_no_forbidden_content,
    load_schema,
    validate,
)

_HASH64 = "a" * 64

_VALID_MANIFEST = {
    "schema_version": "eval-manifest-v1",
    "eval_set": "q0-q2-baseline-v1",
    "cases": [
        {
            "case_id": "l-convex-3r-01",
            "alias": "客厅-凸户型-三机位-01",
            "scene_spec_hash": _HASH64,
            "strata": {
                "space_type": "living_room",
                "layout_shape": "convex",
                "camera": "corner_wide",
                "occlusion": "none",
                "style": "modern",
                "aspect": "landscape",
            },
            "split": "calibration",
            "outputs_per_case": 3,
        }
    ],
}

_VALID_ANNOTATION = {
    "schema_version": "human-annotation-v1",
    "eval_set": "q0-q2-baseline-v1",
    "records": [
        {
            "case_id": "l-convex-3r-01",
            "output_ref": {"attempt_alias": "attempt-01", "output_index": 0},
            "raters": [
                {
                    "rater_alias": "rater-a",
                    "technical": {"label": "pass"},
                    "q2_artifacts": [],
                },
                {
                    "rater_alias": "rater-b",
                    "technical": {"label": "fail", "codes": ["quality_technical_overexposed"]},
                    "q2_artifacts": [
                        {
                            "artifact": "wireframe_leak",
                            "scope": "local",
                            "bbox": [10, 20, 30, 40],
                        }
                    ],
                },
            ],
            "adjudication": {
                "status": "adjudicated",
                "final": {
                    "technical": {"label": "fail", "codes": ["quality_technical_overexposed"]},
                    "q2_artifacts": [
                        {"artifact": "wireframe_leak", "scope": "local", "bbox": [10, 20, 30, 40]}
                    ],
                },
                "adjudicator_alias": "lead-01",
                "note": "rater-b 判定更准:左上角确有细线",
            },
        }
    ],
}


class TestManifestSchema:
    def setup_method(self) -> None:
        self.schema = load_schema("eval-manifest-v1")

    def test_valid_minimal_manifest_passes(self) -> None:
        validate(_VALID_MANIFEST, self.schema)

    def test_schema_version_is_frozen(self) -> None:
        bad = {**_VALID_MANIFEST, "schema_version": "eval-manifest-v2"}
        with pytest.raises(AssertionError):
            validate(bad, self.schema)

    @pytest.mark.parametrize(
        "missing",
        ["case_id", "alias", "scene_spec_hash", "strata", "split", "outputs_per_case"],
    )
    def test_missing_required_case_field_fails(self, missing: str) -> None:
        case = dict(_VALID_MANIFEST["cases"][0])
        del case[missing]
        with pytest.raises(AssertionError):
            validate({**_VALID_MANIFEST, "cases": [case]}, self.schema)

    @pytest.mark.parametrize(
        "missing", ["space_type", "layout_shape", "camera", "occlusion", "style", "aspect"]
    )
    def test_missing_strata_dimension_fails(self, missing: str) -> None:
        case = dict(_VALID_MANIFEST["cases"][0])
        case["strata"] = dict(case["strata"])
        del case["strata"][missing]
        with pytest.raises(AssertionError):
            validate({**_VALID_MANIFEST, "cases": [case]}, self.schema)

    def test_split_vocab_enforced(self) -> None:
        case = {**_VALID_MANIFEST["cases"][0], "split": "train"}
        with pytest.raises(AssertionError):
            validate({**_VALID_MANIFEST, "cases": [case]}, self.schema)

    def test_outputs_per_case_at_least_three(self) -> None:
        case = {**_VALID_MANIFEST["cases"][0], "outputs_per_case": 2}
        with pytest.raises(AssertionError):
            validate({**_VALID_MANIFEST, "cases": [case]}, self.schema)

    def test_case_rejects_identity_fields(self) -> None:
        case = {**_VALID_MANIFEST["cases"][0], "plan_id": "plan-123"}
        with pytest.raises(AssertionError):
            validate({**_VALID_MANIFEST, "cases": [case]}, self.schema)

    def test_manifest_desensitized(self) -> None:
        assert_no_forbidden_content(_VALID_MANIFEST)


class TestAnnotationSchema:
    def setup_method(self) -> None:
        self.schema = load_schema("human-annotation-v1")

    def test_valid_annotation_passes(self) -> None:
        validate(_VALID_ANNOTATION, self.schema)

    def test_schema_version_is_frozen(self) -> None:
        bad = {**_VALID_ANNOTATION, "schema_version": "human-annotation-v2"}
        with pytest.raises(AssertionError):
            validate(bad, self.schema)

    def test_two_raters_required(self) -> None:
        record = dict(_VALID_ANNOTATION["records"][0])
        record["raters"] = record["raters"][:1]
        with pytest.raises(AssertionError):
            validate({**_VALID_ANNOTATION, "records": [record]}, self.schema)

    def test_rater_label_vocab_enforced(self) -> None:
        record = dict(_VALID_ANNOTATION["records"][0])
        record["raters"] = [dict(record["raters"][0]), record["raters"][1]]
        record["raters"][0]["technical"] = {"label": "good"}
        with pytest.raises(AssertionError):
            validate({**_VALID_ANNOTATION, "records": [record]}, self.schema)

    def test_adjudication_status_vocab_enforced(self) -> None:
        record = dict(_VALID_ANNOTATION["records"][0])
        record["adjudication"] = {**record["adjudication"], "status": "resolved"}
        with pytest.raises(AssertionError):
            validate({**_VALID_ANNOTATION, "records": [record]}, self.schema)

    def test_record_rejects_internal_ids(self) -> None:
        record = {**_VALID_ANNOTATION["records"][0], "render_asset_id": "asset-uuid-1"}
        with pytest.raises(AssertionError):
            validate({**_VALID_ANNOTATION, "records": [record]}, self.schema)

    def test_annotation_desensitized(self) -> None:
        assert_no_forbidden_content(_VALID_ANNOTATION)

    def test_agree_adjudication_needs_no_adjudicator(self) -> None:
        record = dict(_VALID_ANNOTATION["records"][0])
        record["adjudication"] = {"status": "agree", "final": record["adjudication"]["final"]}
        validate({**_VALID_ANNOTATION, "records": [record]}, self.schema)
