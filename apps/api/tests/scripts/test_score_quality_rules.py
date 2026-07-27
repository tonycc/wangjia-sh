"""score_quality_rules harness 测试(B1.8)。

口径钉住:
- Mode A:8 个程序化负样本 → 期望码全检出;干净正样本 → 零误杀;
  小样本格子输出 INSUFFICIENT_SAMPLE(不包装点估计)。
- Mode B:合成 run 目录(三 case 三户型)+ 合成标注 → 已知 FPR/FNR/CI;
  重复标注行幂等去重;缺标签样本不计入;attempt_alias 不匹配即拒绝。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domains.rendering.quality_rules import q2_artifacts as q2_artifacts_module
from scripts import eval_corpus, score_quality_rules
from scripts.eval_lib import INSUFFICIENT_SAMPLE
from scripts.score_quality_rules import (
    RULE_CODES,
    _artifact_codes_from_cells,
    build_labeled_records,
    build_negatives_records,
    build_summary,
    evaluate_engines,
    load_annotation_labels,
    render_markdown,
    summarize_records,
    write_outputs,
)

API_ROOT = Path(__file__).resolve().parents[2]
NEGATIVES_DIR = API_ROOT / "eval" / "negatives"
MANIFEST_PATH = API_ROOT / "eval" / "manifests" / "quality-v2.json"


@pytest.fixture
def wireframe_issue_enabled(monkeypatch: pytest.MonkeyPatch):
    """显式开启线框 issue 产出（离线评测规则的完整行为；在线默认降级为 shadow）。"""
    monkeypatch.setattr(q2_artifacts_module, "Q2_WIREFRAME_EMIT_ISSUE", True)
    yield


# ---------------------------------------------------------------------------
# Mode A:真实负样本(生成器确定性已被 B1.7 钉住;hash 不符即报错)
# ---------------------------------------------------------------------------


class TestNegativesMode:
    def test_all_expected_codes_detected(self, wireframe_issue_enabled) -> None:
        records = build_negatives_records(NEGATIVES_DIR)
        negatives = [r for r in records if r["sample_kind"] == "programmatic_negative"]
        assert len(negatives) == 8
        for record in negatives:
            expected = record["expected_defect_codes"]
            family = next(iter(expected))
            expected_code = expected[family][0]
            assert expected_code in record["rule_codes"][family], (
                f"{record['case_id']}: 期望 {expected_code} 未检出"
                f"(实际 {record['rule_codes']})"
            )

    def test_clean_positives_fire_nothing(self) -> None:
        records = build_negatives_records(NEGATIVES_DIR)
        positives = [r for r in records if r["sample_kind"] == "clean_positive"]
        assert len(positives) == 3
        for record in positives:
            assert record["rule_codes"] == {"q1_technical": [], "q2_artifacts": []}, (
                f"{record['case_id']}: 干净样本误杀 {record['rule_codes']}"
            )

    def test_summary_small_cells_emit_sentinel(self, wireframe_issue_enabled) -> None:
        records = build_negatives_records(NEGATIVES_DIR)
        summary = build_summary(
            records, mode="negatives", manifest=None, eval_set="q0-q2-baseline-v1",
            run_meta=None,
        )
        per_rule = summary["blocks"]["overall"]["per_rule"]
        # wireframe_global:1 个期望样本 → 样本不足,哨兵;点估计不得出现。
        block = per_rule["quality_wireframe_leak_global"]["detection_on_expected"]
        assert block["estimate"] == INSUFFICIENT_SAMPLE
        assert block["ci_bound"] == INSUFFICIENT_SAMPLE
        assert (block["numerator"], block["denominator"]) == (1, 1)
        # 干净样本误杀率:3 个干净样本同样不足。
        assert per_rule["quality_technical_overexposed"]["fire_on_clean"]["estimate"] == (
            INSUFFICIENT_SAMPLE
        )
        assert summary["sample_counts"] == {
            "programmatic_negatives": 8, "clean_positives": 3,
        }

    def test_negative_bytes_hash_mismatch_fails_closed(self, tmp_path) -> None:
        broken = tmp_path / "negatives"
        broken.mkdir()
        manifest = json.loads((NEGATIVES_DIR / "manifest.json").read_text(encoding="utf-8"))
        manifest["negatives"][0]["content_sha256"] = "0" * 64
        (broken / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(SystemExit, match="hash 漂移"):
            build_negatives_records(broken)


# ---------------------------------------------------------------------------
# 规则执行:引擎真实行为钉住(负样本同构造字节 → 期望码)
# ---------------------------------------------------------------------------


class TestEvaluateEngines:
    def test_wireframe_global_fires_only_q2_code(self, wireframe_issue_enabled) -> None:
        payload = eval_corpus.NEGATIVE_BUILDERS["wireframe-global"][2]()
        codes = evaluate_engines(payload)
        assert "quality_wireframe_leak_global" in codes["q2_artifacts"]
        assert codes["q1_technical"] == frozenset()

    def test_truncated_file_fires_q1_decode(self) -> None:
        payload = eval_corpus.NEGATIVE_BUILDERS["truncated-file"][2]()
        codes = evaluate_engines(payload)
        assert "quality_technical_decode_failed" in codes["q1_technical"]
        # 严格解码失败 → Q2 无像素基准,不重复裁决(模块纪律)。
        assert codes["q2_artifacts"] == frozenset()


# ---------------------------------------------------------------------------
# Mode B:合成 run 目录 + 合成标注
# ---------------------------------------------------------------------------


def _write_asset(run_dir: Path, case_id: str, output_index: int, payload: bytes) -> None:
    scene_dir = (
        run_dir / "assets" / "render-jobs" / f"{case_id}-r{output_index}"
        / "scenes" / f"{case_id}-r{output_index}-s0"
    )
    scene_dir.mkdir(parents=True, exist_ok=True)
    (scene_dir / "1.png").write_bytes(payload)


def _synthetic_run(tmp_path: Path) -> tuple[Path, dict, Path]:
    """三 case(2 calibration + 1 holdout)× 3 output 的合成 run。

    字节:全部用干净正样本(规则全 PASS)——真值由标注注入,与字节解耦,
    正好隔离「标注 join 逻辑」与「规则引擎」两层。
    """
    run_dir = tmp_path / "run"
    manifest = {
        "schema_version": "eval-manifest-v1",
        "eval_set": "synthetic-v1",
        "cases": [
            {
                "case_id": "case-a", "alias": "case-a", "scene_spec_hash": "a" * 64,
                "strata": {
                    "space_type": "living_room", "layout_shape": "rectangle",
                    "camera": "corner", "occlusion": "none",
                    "style": "cream", "aspect": "portrait",
                },
                "split": "calibration", "outputs_per_case": 3,
            },
            {
                "case_id": "case-b", "alias": "case-b", "scene_spec_hash": "b" * 64,
                "strata": {
                    "space_type": "kitchen", "layout_shape": "narrow",
                    "camera": "heuristic", "occlusion": "partial",
                    "style": "log_wood", "aspect": "landscape",
                },
                "split": "calibration", "outputs_per_case": 3,
            },
            {
                "case_id": "case-c", "alias": "case-c", "scene_spec_hash": "c" * 64,
                "strata": {
                    "space_type": "bathroom", "layout_shape": "small",
                    "camera": "door_side", "occlusion": "none",
                    "style": "cream", "aspect": "square",
                },
                "split": "holdout", "outputs_per_case": 3,
            },
        ],
    }
    clean = score_quality_rules.clean_positive_bytes()["clean-noise-42"]
    for case in manifest["cases"]:
        for output_index in range(3):
            _write_asset(run_dir, case["case_id"], output_index, clean)
    run_dir.mkdir(exist_ok=True)
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "label": "synthetic", "renderer": "fake",
                "fixtures": ["case-a", "case-b", "case-c"],
                "attempts": [
                    {
                        "status": "SUCCEEDED", "duration_ms": 10,
                        "unit_price_snapshot_json": {"per_image": 0.01},
                        "usage_json": {"image_count": 1},
                    }
                ]
                * 9,
                "scene_failures": [],
                "model_snapshot": {"protocol": "fake", "model": "fake"},
            }
        ),
        encoding="utf-8",
    )
    return run_dir, manifest, tmp_path


def _annotation_line(
    case_id: str,
    output_index: int,
    *,
    technical: dict,
    artifacts: list | None = None,
    attempt_alias: str = "synthetic",
) -> str:
    record = {
        "case_id": case_id,
        "output_ref": {"attempt_alias": attempt_alias, "output_index": output_index},
        "raters": [],
        "adjudication": {
            "status": "agree",
            "final": {"technical": technical, "q2_artifacts": artifacts or []},
        },
    }
    return json.dumps(record, ensure_ascii=False)


def _pass(case_id: str, output_index: int) -> str:
    return _annotation_line(
        case_id, output_index, technical={"label": "pass", "codes": []}
    )


class TestLabeledMode:
    def _write_annotations(self, path: Path, lines: list[str]) -> Path:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_known_fpr_fnr_and_strata(self, tmp_path) -> None:
        run_dir, manifest, _ = _synthetic_run(tmp_path)
        lines = [
            _pass("case-a", 0),
            _pass("case-a", 1),
            # case-a output 2:真值 wireframe local 缺陷;规则在干净字节上不报 → 漏检
            _annotation_line(
                "case-a", 2, technical={"label": "pass", "codes": []},
                artifacts=[{"artifact": "wireframe_leak", "scope": "local", "bbox": None}],
            ),
            _pass("case-b", 0),
            _pass("case-b", 1),
            _pass("case-b", 2),
            # case-c output 0/2:UNKNOWN(样本不可判);output 1 干净
            _annotation_line("case-c", 0, technical={"label": "unknown", "codes": []}),
            _pass("case-c", 1),
            _annotation_line("case-c", 2, technical={"label": "unknown", "codes": []}),
        ]
        annotations = self._write_annotations(tmp_path / "annotations.jsonl", lines)
        labels = load_annotation_labels(annotations, "synthetic")
        records = build_labeled_records(run_dir, manifest, labels)
        assert len(records) == 9

        summary = build_summary(
            records, mode="labeled", manifest=manifest, eval_set="synthetic-v1",
            run_meta=json.loads((run_dir / "run.json").read_text(encoding="utf-8")),
        )
        wireframe = summary["blocks"]["overall"]["families"]["q2_artifacts"]["rules"][
            "quality_wireframe_leak_local"
        ]
        # 漏检:1/1(唯一缺陷样本规则未报);UNKNOWN:2/9;误杀:0/6(干净样本规则零触发)
        assert (wireframe["fnr"]["numerator"], wireframe["fnr"]["denominator"]) == (1, 1)
        assert (wireframe["fpr"]["numerator"], wireframe["fpr"]["denominator"]) == (0, 6)
        assert (
            wireframe["unknown_share"]["numerator"],
            wireframe["unknown_share"]["denominator"],
        ) == (2, 9)
        # calibration(6 样本)与 holdout(3 样本)分开;UNKNOWN 全在 holdout。
        holdout_wireframe = summary["blocks"]["holdout"]["families"]["q2_artifacts"][
            "rules"
        ]["quality_wireframe_leak_local"]
        assert holdout_wireframe["unknown_share"]["denominator"] == 3
        calib_wireframe = summary["blocks"]["calibration"]["families"]["q2_artifacts"][
            "rules"
        ]["quality_wireframe_leak_local"]
        assert calib_wireframe["unknown_share"]["denominator"] == 6
        # 分层:space_type=living_room 桶恰好装 case-a 的 3 个样本。
        strata = summary["blocks"]["overall"]["strata"]["space_type"]
        assert set(strata) == {"living_room", "kitchen", "bathroom"}
        assert strata["living_room"]["sample_count"] == 3
        living_wireframe = strata["living_room"]["families"]["q2_artifacts"]["rules"][
            "quality_wireframe_leak_local"
        ]
        assert (
            living_wireframe["fnr"]["numerator"],
            living_wireframe["fnr"]["denominator"],
        ) == (1, 1)
        # 工程块:成功率 9/9 下界 + P50/P95 + 成本。
        engineering = summary["engineering"]
        assert engineering["technical_success_rate"]["numerator"] == 9
        assert engineering["p50_duration_ms"] == 10
        assert engineering["p95_duration_ms"] == 10
        assert engineering["mean_cost"] == pytest.approx(0.01)
        assert engineering["total_cost"] == pytest.approx(0.09)

    def test_small_denominators_emit_sentinel_not_point_estimate(self, tmp_path) -> None:
        run_dir, manifest, _ = _synthetic_run(tmp_path)
        lines = [
            _pass(case_id, output_index)
            for case_id in ("case-a", "case-b", "case-c")
            for output_index in range(3)
        ]
        annotations = self._write_annotations(tmp_path / "annotations.jsonl", lines)
        labels = load_annotation_labels(annotations, "synthetic")
        records = build_labeled_records(run_dir, manifest, labels)
        summary = build_summary(
            records, mode="labeled", manifest=manifest, eval_set="synthetic-v1",
            run_meta=None,
        )
        # 9 个样本 < MIN_SAMPLE_V1=30:总体格子一律哨兵。
        family = summary["blocks"]["overall"]["families"]["q2_artifacts"]["overall"]
        assert family["fpr"]["estimate"] == INSUFFICIENT_SAMPLE
        assert family["fnr"]["estimate"] == INSUFFICIENT_SAMPLE

    def test_duplicate_annotation_lines_deduped(self, tmp_path) -> None:
        run_dir, manifest, _ = _synthetic_run(tmp_path)
        lines = [_pass("case-a", 0), _pass("case-a", 0), _pass("case-a", 1), _pass("case-a", 2)]
        annotations = self._write_annotations(tmp_path / "annotations.jsonl", lines)
        labels = load_annotation_labels(annotations, "synthetic")
        assert len(labels) == 3  # 重复行不增加分母
        records = build_labeled_records(run_dir, manifest, labels)
        assert len(records) == 3

    def test_duplicate_annotation_conflict_fails_closed(self, tmp_path) -> None:
        annotations = self._write_annotations(
            tmp_path / "annotations.jsonl",
            [
                _pass("case-a", 0),
                _annotation_line(
                    "case-a", 0, technical={"label": "fail", "codes": ["blur"]}
                ),
            ],
        )

        with pytest.raises(SystemExit, match="终值冲突"):
            load_annotation_labels(annotations, "synthetic")

    def test_missing_labels_warn_and_skip(self, tmp_path, capsys) -> None:
        run_dir, manifest, _ = _synthetic_run(tmp_path)
        lines = [_pass("case-a", 0)]  # 只标 1/9
        annotations = self._write_annotations(tmp_path / "annotations.jsonl", lines)
        labels = load_annotation_labels(annotations, "synthetic")
        records = build_labeled_records(run_dir, manifest, labels)
        assert len(records) == 1
        assert "无标签" in capsys.readouterr().err

    def test_attempt_alias_mismatch_fails_closed(self, tmp_path) -> None:
        annotations = self._write_annotations(
            tmp_path / "annotations.jsonl",
            [_annotation_line("case-a", 0, technical={"label": "pass", "codes": []},
                              attempt_alias="other-run")],
        )
        with pytest.raises(SystemExit, match="同一评测 run"):
            load_annotation_labels(annotations, "synthetic")

    def test_case_outside_manifest_fails_closed(self, tmp_path) -> None:
        run_dir, manifest, _ = _synthetic_run(tmp_path)
        annotations = self._write_annotations(
            tmp_path / "annotations.jsonl", [_pass("ghost-case", 0)]
        )
        labels = load_annotation_labels(annotations, "synthetic")
        with pytest.raises(SystemExit, match="不在 manifest"):
            build_labeled_records(run_dir, manifest, labels)

    def test_missing_asset_bytes_fails_closed(self, tmp_path) -> None:
        run_dir, manifest, _ = _synthetic_run(tmp_path)
        # 删掉 case-b output 1 的产物 → 有标签无字节,必须报错而非静默跳过。
        target = (
            run_dir / "assets" / "render-jobs" / "case-b-r1" / "scenes" / "case-b-r1-s0" / "1.png"
        )
        target.unlink()
        lines = [_pass("case-b", 1)]
        annotations = self._write_annotations(tmp_path / "annotations.jsonl", lines)
        labels = load_annotation_labels(annotations, "synthetic")
        with pytest.raises(SystemExit, match="产物字节"):
            build_labeled_records(run_dir, manifest, labels)

    def test_unparseable_scene_id_fails_closed(self, tmp_path) -> None:
        # scene id 不符合 <job_id>-s<index> 约定时静默归 0 会把别的房间
        # 字节当主房间(真值错绑)——必须报错而非排序兜底。
        with pytest.raises(SystemExit, match="scene id"):
            score_quality_rules._scene_sort_key("case-a-r0-weird", "case-a-r0")

    def test_artifact_code_mapping_matches_eval_corpus(self) -> None:
        record = json.loads(
            _annotation_line(
                "case-a", 0, technical={"label": "pass", "codes": []},
                artifacts=[
                    {"artifact": "wireframe_leak", "scope": "global", "bbox": None},
                    {"artifact": "overexposed", "scope": "global", "bbox": None},
                ],
            )
        )
        # 映射保人工格顺序(与 eval_corpus._labels_from_cells 的 codes 顺序同口径)。
        assert _artifact_codes_from_cells(record) == [
            "quality_wireframe_leak_global",
            "quality_technical_overexposed",
        ]


# ---------------------------------------------------------------------------
# 产物写盘:summary.json + report.md + evaluations.csv
# ---------------------------------------------------------------------------


class TestOutputs:
    def test_write_outputs_round_trip(self, tmp_path) -> None:
        records = build_negatives_records(NEGATIVES_DIR)
        summary = build_summary(
            records, mode="negatives", manifest=None, eval_set="q0-q2-baseline-v1",
            run_meta=None,
        )
        out_dir = tmp_path / "out"
        write_outputs(out_dir, summary, records)
        on_disk = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        assert on_disk["summary_version"] == summary["summary_version"]
        assert (out_dir / "report.md").read_text(encoding="utf-8").startswith(
            "# Q1/Q2 规则表现评分报告"
        )
        rows = (out_dir / "evaluations.csv").read_text(encoding="utf-8").splitlines()
        assert len(rows) == len(records) + 1

    def test_markdown_declares_internal_only(self) -> None:
        records = build_negatives_records(NEGATIVES_DIR)
        summary = build_summary(
            records, mode="negatives", manifest=None, eval_set="q0-q2-baseline-v1",
            run_meta=None,
        )
        assert "仅内部测试,不构成生产准入" in render_markdown(summary)

    def test_rule_code_registry_covers_negatives(self) -> None:
        # 负样本清单的期望码必须全部在规则注册表内(口径闭环)。
        all_codes = set(RULE_CODES["q1_technical"]) | set(RULE_CODES["q2_artifacts"])
        for name, (_, expected, _) in eval_corpus.NEGATIVE_BUILDERS.items():
            assert expected in all_codes, f"{name} 的期望码 {expected} 未注册"

    def test_summarize_records_family_overall_uses_any_code(self) -> None:
        records = [
            {
                "case_id": "c", "output_index": 0, "sample_kind": "run_output",
                "content_sha256": "x", "strata": {},
                "rule_codes": {"q1_technical": ["quality_technical_blank"], "q2_artifacts": []},
                "expected_defect_codes": {}, "label_unknown": False,
            }
        ]
        out = summarize_records(records)
        # 干净样本上 Q1 触发 → 族整体误杀分子 1(任一 code 即 fired)。
        assert out["families"]["q1_technical"]["overall"]["fpr"]["numerator"] == 1

    def test_summarize_records_surfaces_conflicting_labels(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """P2 评审:同 (case, output) 的两条记录标注冲突 → 冲突键落 summary
        并 stderr 警告(不静默 first-win,也不 raise 打断跑批)。"""
        base = {
            "case_id": "c", "output_index": 0, "sample_kind": "run_output",
            "content_sha256": "x", "strata": {},
            "label_unknown": False,
        }
        records = [
            base
            | {
                "rule_codes": {"q1_technical": [], "q2_artifacts": []},
                "expected_defect_codes": {},
            },
            base
            | {
                "rule_codes": {"q1_technical": [], "q2_artifacts": []},
                "expected_defect_codes": {"q1_technical": ["quality_technical_blank"]},
            },
        ]
        out = summarize_records(records)
        conflicts = out["families"]["q1_technical"]["overall"]["conflicts"]
        assert conflicts == [{"case_id": "c", "output_index": 0}]
        assert "冲突重复键" in capsys.readouterr().err
