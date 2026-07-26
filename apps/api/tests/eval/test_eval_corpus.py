"""固定评测集语料与标注流程测试(阶段 B1 / Task B1.7,设计 §6.4/§11)。

钉住的契约:

- manifest:`eval/manifests/quality-v2.json` 过 eval-manifest-v1 schema;≥100 case;
  outputs_per_case ≥3;calibration/holdout 双侧都在且比例 ≈70/30(60%~80% 容差带);
  户型隔离——`gen-famNN` family 前缀绝不跨 split(命名纪律即审计口径);
- 分层覆盖:六维每维 ≥2 取值;FAMILY_MATRIX 文档化的关键组合(窄厨房/重遮挡客厅
  等)必须存在;每个 space/layout/camera/occlusion/style/aspect 词表值都有样本;
- 完整性:manifest 的 scene_spec_hash == canonical_json_sha256(夹具);夹具与
  manifest case 一一对应(alias == case_id == 文件名);
- 脱敏(§11):全部提交的 eval 产物(夹具/manifest/负样本清单)递归过
  assert_fixture_desensitized + assert_no_forbidden_content;夹具不含图像字节
  (无 base64/data/image 样字段);
- 确定性:build_corpus 跑两遍逐字节一致;提交产物与生成器无漂移(--check 口径);
- 标注流程:标注表列/行数;一致行 agree、分歧行 adjudicated 且分歧表只含分歧行;
  产物过 human-annotation-v1 schema;alias-only(无 DB id 形态)。

只依赖纯数据与本地文件,不触数据库/网络/供应商。
"""

import hashlib
import json
from pathlib import Path

import pytest

from app.domains.rendering.quality_report import canonical_json_sha256
from scripts import eval_corpus
from scripts.eval_lib import assert_fixture_desensitized, load_fixture
from tests.eval.eval_schema_helpers import (
    assert_no_forbidden_content,
    load_schema,
    validate,
)

API_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = API_ROOT / "eval" / "fixtures" / "generated"
MANIFEST_PATH = API_ROOT / "eval" / "manifests" / "quality-v2.json"
NEGATIVES_MANIFEST_PATH = API_ROOT / "eval" / "negatives" / "manifest.json"

# 图像字节字段形态:夹具/manifest 出现即拒绝(§6.4 原图不进仓库)
_IMAGE_FIELD_HINTS = ("image", "png", "jpeg", "jpg", "base64", "data_uri", "blob")


@pytest.fixture(scope="module")
def manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def fixtures() -> dict[str, dict]:
    return {p.stem: load_fixture(p) for p in sorted(FIXTURES_DIR.glob("*.json"))}


# ---------------------------------------------------------------------------
# manifest 结构与 schema
# ---------------------------------------------------------------------------


class TestFrozenManifest:
    def test_case_id_naming_discipline(self, manifest) -> None:
        # family_of_case 是命名纪律的唯一审计口径:解析失败即违例
        for case in manifest["cases"]:
            assert eval_corpus.family_of_case(case["case_id"]).startswith("gen-fam")

    def test_manifest_validates_against_schema(self, manifest) -> None:
        validate(manifest, load_schema("eval-manifest-v1"))

    def test_eval_set_name_is_frozen(self, manifest) -> None:
        # v2:评审 I1 柱/视线碰撞规避改几何 → 内容变化按纪律升名(§6.4)
        assert manifest["eval_set"] == "q0-q2-baseline-v2"

    def test_at_least_100_cases(self, manifest) -> None:
        assert len(manifest["cases"]) >= 100

    def test_case_ids_unique(self, manifest) -> None:
        case_ids = [case["case_id"] for case in manifest["cases"]]
        assert len(case_ids) == len(set(case_ids))

    def test_outputs_per_case_at_least_three(self, manifest) -> None:
        for case in manifest["cases"]:
            # wan2.7 无 seed:3 次输出 = 3 次独立 generation 调用(§6.5)
            assert case["outputs_per_case"] >= 3

    def test_both_splits_present_with_roughly_70_30(self, manifest) -> None:
        splits = [case["split"] for case in manifest["cases"]]
        calibration = splits.count("calibration") / len(splits)
        assert "holdout" in splits
        assert 0.60 <= calibration <= 0.80

    def test_family_isolation_no_family_spans_splits(self, manifest) -> None:
        family_splits: dict[str, set[str]] = {}
        for case in manifest["cases"]:
            family = eval_corpus.family_of_case(case["case_id"])
            family_splits.setdefault(family, set()).add(case["split"])
        for family, splits in family_splits.items():
            assert len(splits) == 1, f"family {family} 跨 split: {splits}"

    def test_every_family_has_multiple_variants(self, manifest) -> None:
        families = {eval_corpus.family_of_case(c["case_id"]) for c in manifest["cases"]}
        for family in families:
            variants = [
                c for c in manifest["cases"] if c["case_id"].startswith(family)
            ]
            assert len(variants) >= 2, f"family {family} 只有一个变体,隔离无意义"


# ---------------------------------------------------------------------------
# 分层覆盖(FAMILY_MATRIX 文档化矩阵的统计断言,非全笛卡尔)
# ---------------------------------------------------------------------------


class TestStrataCoverage:
    @pytest.mark.parametrize(
        "dimension",
        ["space_type", "layout_shape", "camera", "occlusion", "style", "aspect"],
    )
    def test_each_dimension_has_multiple_values(self, manifest, dimension) -> None:
        values = {case["strata"][dimension] for case in manifest["cases"]}
        assert len(values) >= 2, f"{dimension} 只有 {values}"

    def test_full_vocab_is_covered(self, manifest) -> None:
        strata = [case["strata"] for case in manifest["cases"]]
        assert {s["space_type"] for s in strata} == set(eval_corpus.SPACE_TYPES)
        assert {s["layout_shape"] for s in strata} == set(eval_corpus.LAYOUT_SHAPES)
        assert {s["camera"] for s in strata} == set(eval_corpus.CAMERA_POSITIONS)
        assert {s["occlusion"] for s in strata} == set(eval_corpus.OCCLUSION_LEVELS)
        assert {s["style"] for s in strata} == set(eval_corpus.STYLES)
        assert {s["aspect"] for s in strata} == set(eval_corpus.ASPECTS)

    @pytest.mark.parametrize(
        "space,layout",
        [
            ("kitchen", "narrow"),
            ("study", "narrow"),
            ("living_room", "narrow"),
            ("living_room", "l_shape"),
            ("bedroom", "l_shape"),
            ("kitchen", "l_shape"),
            ("bathroom", "small"),
            ("walk_in_closet", "small"),
        ],
    )
    def test_key_space_layout_combos_present(self, manifest, space, layout) -> None:
        assert any(
            case["strata"]["space_type"] == space
            and case["strata"]["layout_shape"] == layout
            for case in manifest["cases"]
        ), f"缺少 {space}+{layout} 组合"

    def test_heavy_occlusion_living_room_present(self, manifest) -> None:
        assert any(
            case["strata"]["occlusion"] == "heavy"
            and case["strata"]["space_type"] == "living_room"
            for case in manifest["cases"]
        )

    def test_every_split_covers_every_space_type(self, manifest) -> None:
        for split in ("calibration", "holdout"):
            spaces = {
                case["strata"]["space_type"]
                for case in manifest["cases"]
                if case["split"] == split
            }
            # 两侧都要有 ≥5 种空间,单侧分层塌缩则统计口径失真
            assert len(spaces) >= 5, f"{split} 只覆盖 {spaces}"


# ---------------------------------------------------------------------------
# 夹具完整性:hash、对应关系、生产构建路径可用
# ---------------------------------------------------------------------------


class TestFixtureIntegrity:
    def test_manifest_cases_match_fixture_files(self, manifest, fixtures) -> None:
        manifest_ids = {case["case_id"] for case in manifest["cases"]}
        assert manifest_ids == set(fixtures)

    def test_alias_equals_case_id(self, manifest, fixtures) -> None:
        for case in manifest["cases"]:
            assert case["alias"] == case["case_id"]
            assert fixtures[case["case_id"]]["alias"] == case["case_id"]

    def test_scene_spec_hash_matches_fixture_content(self, manifest, fixtures) -> None:
        for case in manifest["cases"]:
            fixture = fixtures[case["case_id"]]
            assert case["scene_spec_hash"] == canonical_json_sha256(fixture), (
                f"{case['case_id']} 的 scene_spec_hash 与夹具内容不一致"
            )

    def test_fixtures_build_spatial_models(self, fixtures) -> None:
        from scripts.eval_lib import fixture_to_spatial_model

        for name, fixture in fixtures.items():
            model = fixture_to_spatial_model(fixture)
            assert model.rooms, f"{name} 构建后无有效房间"

    def test_user_camera_cases_pass_production_validation(self, fixtures) -> None:
        from app.domains.rendering.perspective import validate_user_camera_xy

        checked = 0
        for name, fixture in fixtures.items():
            camera = fixture.get("camera")
            if camera is None:
                continue
            main_room = fixture["rooms"][0]
            polygon = [
                (curve["p0"]["x"], curve["p0"]["y"])
                for curve in main_room["roomContour"]["curves"]
            ]
            from app.domains.rendering.control_maps import Point2D

            eye = (camera["eye"]["x"], camera["eye"]["y"])
            target = (camera["target"]["x"], camera["target"]["y"])
            assert (
                validate_user_camera_xy((eye, target), [Point2D(*p) for p in polygon])
                is None
            ), f"{name} 的用户机位过不了生产建单闸"
            checked += 1
        assert checked > 0, "语料里没有任何用户机位 case"


class TestPillarSightlineSafety:
    """评审 I1:柱不得吞掉机位、不得横穿 eye→target 主视线、柱-柱不重叠。"""

    @staticmethod
    def _cameras_and_pillars(fixture: dict):
        camera = fixture.get("camera")
        pillars = [
            [tuple(point) for point in element["polygon"]]
            for element in fixture.get("elements", [])
            if element.get("type") == "pillar"
        ]
        eye_target = None
        if camera is not None:
            eye_target = (
                (camera["eye"]["x"], camera["eye"]["y"]),
                (camera["target"]["x"], camera["target"]["y"]),
            )
        return eye_target, pillars

    def test_no_pillar_contains_camera_eye_or_target(self, fixtures) -> None:
        checked = 0
        for name, fixture in fixtures.items():
            eye_target, pillars = self._cameras_and_pillars(fixture)
            if eye_target is None:
                continue
            for corners in pillars:
                for point in eye_target:
                    inside = (
                        min(p[0] for p in corners)
                        <= point[0]
                        <= max(p[0] for p in corners)
                        and min(p[1] for p in corners)
                        <= point[1]
                        <= max(p[1] for p in corners)
                    )
                    assert not inside, f"{name} 的柱包住了机位点 {point}"
            checked += 1
        assert checked > 0

    def test_no_pillar_properly_crosses_sightline(self, fixtures) -> None:
        checked = 0
        for name, fixture in fixtures.items():
            eye_target, pillars = self._cameras_and_pillars(fixture)
            if eye_target is None:
                continue
            eye, target = eye_target
            for corners in pillars:
                edges = [
                    (corners[i], corners[(i + 1) % len(corners)])
                    for i in range(len(corners))
                ]
                for start, end in edges:
                    assert not eval_corpus._segments_intersect(
                        eye,
                        target,
                        start,
                        end,
                        tolerance=eval_corpus._PILLAR_SIGHTLINE_CLEARANCE_MM,
                    ), f"{name} 的柱边横穿主视线(>1mm 容差)"
            checked += 1
        assert checked > 0

    def test_pillars_do_not_overlap_each_other(self, fixtures) -> None:
        checked = 0
        for name, fixture in fixtures.items():
            _, pillars = self._cameras_and_pillars(fixture)
            for first, second in zip(pillars, pillars[1:], strict=False):
                assert not eval_corpus._rect_bboxes_overlap(
                    first, second, gap=eval_corpus._PILLAR_PAIR_GAP_MM
                ), f"{name} 的柱-柱 bbox 净距不足"
                checked += 1
        assert checked > 0, "语料里没有 heavy(双柱)case 可检"


# ---------------------------------------------------------------------------
# 脱敏(§11):全部提交产物递归扫描
# ---------------------------------------------------------------------------


class TestDesensitization:
    def test_fixtures_desensitized(self, fixtures) -> None:
        for fixture in fixtures.values():
            assert_fixture_desensitized(fixture)
            assert_no_forbidden_content(fixture)

    def test_manifest_desensitized(self, manifest) -> None:
        assert_no_forbidden_content(manifest)

    def test_negatives_manifest_desensitized(self) -> None:
        negatives = json.loads(NEGATIVES_MANIFEST_PATH.read_text(encoding="utf-8"))
        assert_no_forbidden_content(negatives)

    def test_no_image_binaries_in_committed_artifacts(self, manifest, fixtures) -> None:
        def scan(value: object, path: str) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    lowered = str(key).lower()
                    assert not any(hint in lowered for hint in _IMAGE_FIELD_HINTS), (
                        f"{path}: 键 {key!r} 疑似图像字段"
                    )
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    scan(item, f"{path}[{index}]")
            elif isinstance(value, str):
                # base64 PNG 魔数前缀;iVBOR... 即 PNG 字节流
                assert "iVBORw0KGgo" not in value, f"{path}: 值疑似 base64 PNG"

        scan(manifest, "manifest")
        for name, fixture in fixtures.items():
            scan(fixture, f"fixture:{name}")

    def test_negatives_png_bytes_are_git_ignored(self) -> None:
        runs_dir = API_ROOT / "eval" / "negatives" / "runs"
        import subprocess

        for png in sorted(runs_dir.glob("*.png")):
            result = subprocess.run(
                ["git", "check-ignore", str(png)],
                cwd=API_ROOT.parents[1],
                capture_output=True,
            )
            assert result.returncode == 0, f"{png.name} 未被 git-ignore"


# ---------------------------------------------------------------------------
# 负样本清单(§6.4:程序化确定性负样本,仓库只存清单 + hash)
# ---------------------------------------------------------------------------


class TestNegativesManifest:
    def test_covers_all_q2_artifact_classes_and_q1_failures(self) -> None:
        negatives = json.loads(NEGATIVES_MANIFEST_PATH.read_text(encoding="utf-8"))
        names = {entry["name"] for entry in negatives["negatives"]}
        expected = {
            "wireframe-global",
            "wireframe-local",
            "overexposed",
            "underexposed",
            "letterbox-border",
            "corruption-block",
            "blank-solid",
            "truncated-file",
        }
        assert names == expected

    def test_entries_match_generator_and_content_hash(self) -> None:
        negatives = json.loads(NEGATIVES_MANIFEST_PATH.read_text(encoding="utf-8"))
        assert negatives["negatives"] == eval_corpus.negatives_manifest_entries()
        runs_dir = API_ROOT / "eval" / "negatives" / "runs"
        for entry in negatives["negatives"]:
            payload = (runs_dir / f"{entry['name']}.png").read_bytes()
            assert hashlib.sha256(payload).hexdigest() == entry["content_sha256"]

    def test_expected_codes_are_stable_error_codes(self) -> None:
        from app.domains.rendering import error_codes

        for entry in eval_corpus.negatives_manifest_entries():
            # 期望码必须来自 error_codes 的稳定常量(而非手抄字符串)
            assert entry["expected_issue_code"] in vars(error_codes).values()


# ---------------------------------------------------------------------------
# 生成器确定性 + 提交产物无漂移
# ---------------------------------------------------------------------------


class TestGeneratorDeterminism:
    def test_build_corpus_twice_is_byte_identical(self) -> None:
        first = eval_corpus.build_corpus()
        second = eval_corpus.build_corpus()
        assert len(first) == len(second)
        for case_a, case_b in zip(first, second, strict=True):
            assert case_a == case_b
            assert eval_corpus.fixture_json_text(case_a.fixture) == (
                eval_corpus.fixture_json_text(case_b.fixture)
            )

    def test_manifest_document_is_deterministic(self) -> None:
        cases = eval_corpus.build_corpus()
        assert eval_corpus.manifest_document(cases) == eval_corpus.manifest_document(
            eval_corpus.build_corpus()
        )

    def test_committed_artifacts_match_generator(self, manifest, fixtures) -> None:
        cases = eval_corpus.build_corpus()
        assert eval_corpus.manifest_document(cases) == manifest
        for case in cases:
            on_disk = eval_corpus.fixture_json_text(fixtures[case.case_id])
            assert on_disk == eval_corpus.fixture_json_text(case.fixture)


# ---------------------------------------------------------------------------
# 标注表与仲裁流程
# ---------------------------------------------------------------------------


def _filled_row(row: dict, *, wireframe: str = "none", overexposed: str = "0") -> dict:
    """填齐一行:_a/_b 一致的全过样本(可参数化两格制造分歧)。"""
    filled = dict(row)
    for flag in ("decode_ok", "format_ok"):
        filled[f"{flag}_a"] = filled[f"{flag}_b"] = "1"
    for flag in ("blank_or_solid", "underexposed", "abnormal_border", "corruption"):
        filled[f"{flag}_a"] = filled[f"{flag}_b"] = "0"
    filled["overexposed_a"] = filled["overexposed_b"] = overexposed
    filled["wireframe_a"] = filled["wireframe_b"] = wireframe
    return filled


class TestAnnotationPipeline:
    def test_sheet_columns_follow_a_b_final_convention(self) -> None:
        columns = eval_corpus.TECHNICAL_SCORE_COLUMNS
        for flag in (
            "decode_ok", "format_ok", "blank_or_solid", "overexposed",
            "underexposed", "abnormal_border", "wireframe", "corruption",
        ):
            assert f"{flag}_a" in columns
            assert f"{flag}_b" in columns
            assert f"{flag}_final" in columns
        assert "note" in columns

    def test_sheet_has_one_row_per_case_output(self, manifest) -> None:
        rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias="t-run")
        expected = sum(case["outputs_per_case"] for case in manifest["cases"])
        assert len(rows) == expected
        keys = {(row["case_id"], row["output_index"]) for row in rows}
        assert len(keys) == expected  # 每 (case, output) 恰好一行
        assert all(row["attempt_alias"] == "t-run" for row in rows)

    def test_adjudication_agree_row(self, manifest) -> None:
        rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias="t-run")[:1]
        records, disagreements = eval_corpus.adjudicate_annotation_rows(
            [_filled_row(rows[0])],
            rater_alias_a="rater-a",
            rater_alias_b="rater-b",
        )
        assert disagreements == []
        record = records[0]
        assert record["adjudication"]["status"] == "agree"
        assert "adjudicator_alias" not in record["adjudication"]
        assert record["adjudication"]["final"]["technical"] == {
            "label": "pass",
            "codes": [],
        }
        assert record["adjudication"]["final"]["q2_artifacts"] == []

    def test_adjudication_disagreement_uses_final_columns(self, manifest) -> None:
        rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias="t-run")[:1]
        row = _filled_row(rows[0], wireframe="local")
        row["wireframe_b"] = "none"  # 制造分歧
        for flag in (
            "decode_ok", "format_ok", "blank_or_solid", "underexposed",
            "abnormal_border", "corruption", "overexposed",
        ):
            row[f"{flag}_final"] = row[f"{flag}_a"]
        row["wireframe_final"] = "local"  # 仲裁定稿

        records, disagreements = eval_corpus.adjudicate_annotation_rows(
            [row],
            rater_alias_a="rater-a",
            rater_alias_b="rater-b",
            adjudicator_alias="lead-01",
        )
        assert len(disagreements) == 1
        record = records[0]
        assert record["adjudication"]["status"] == "adjudicated"
        assert record["adjudication"]["adjudicator_alias"] == "lead-01"
        assert record["adjudication"]["final"]["q2_artifacts"] == [
            {"artifact": "wireframe_leak", "scope": "local", "bbox": None}
        ]
        # 两位评分员各自的标签也按各自格子推导(rater-a 见线框,rater-b 未见)
        assert record["raters"][0]["technical"]["label"] == "fail"
        assert record["raters"][1]["technical"]["label"] == "pass"

    def test_adjudication_document_validates_against_schema(self, manifest) -> None:
        rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias="t-run")[:3]
        filled = [_filled_row(row) for row in rows[:2]]
        disputed = _filled_row(rows[2], overexposed="1")
        disputed["overexposed_b"] = "0"
        for flag in (
            "decode_ok", "format_ok", "blank_or_solid", "underexposed",
            "abnormal_border", "corruption", "wireframe",
        ):
            disputed[f"{flag}_final"] = disputed[f"{flag}_a"]
        disputed["overexposed_final"] = "1"
        filled.append(disputed)

        records, _ = eval_corpus.adjudicate_annotation_rows(
            filled,
            rater_alias_a="rater-a",
            rater_alias_b="rater-b",
            adjudicator_alias="lead-01",
        )
        document = eval_corpus.annotation_document(records, eval_set=manifest["eval_set"])
        validate(document, load_schema("human-annotation-v1"))
        assert_no_forbidden_content(document)

    def test_unrated_cells_yield_unknown_not_silent_pass(self, manifest) -> None:
        rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias="t-run")[:1]
        row = _filled_row(rows[0])
        row["corruption_a"] = ""  # 评分员漏评一格
        records, disagreements = eval_corpus.adjudicate_annotation_rows(
            [row],
            rater_alias_a="rater-a",
            rater_alias_b="rater-b",
        )
        assert len(disagreements) == 1  # 漏评即进分歧表(补评,不是共识)
        assert records[0]["raters"][0]["technical"]["label"] == "unknown"
        assert records[0]["adjudication"]["final"]["technical"]["label"] == "unknown"

    def test_sheet_and_records_are_alias_only(self, manifest) -> None:
        rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias="t-run")
        assert_no_forbidden_content(rows)
        for row in rows:
            # attempt_alias 引用 run 别名,不得出现 DB 主键形态(纯数字/UUID)
            assert not row["attempt_alias"].isdigit()
