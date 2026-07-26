"""Q1/Q2 规则表现评测 harness(阶段 B1 / Task B1.8,设计 §6.5)。

两个互斥模式,共用同一份 summary.json/report.md 装配:

  # Mode A:程序化负样本 + 干净正样本(无需人工标签)
  uv run python scripts/score_quality_rules.py --mode negatives --out runs/b1-negatives

  # Mode B:标注过的评测 run(run.json + 产物字节 + human-annotation-v1 JSONL)
  uv run python scripts/score_quality_rules.py --mode labeled \
      --run runs/b1-full-fake --manifest eval/manifests/quality-v2.json \
      --annotations eval/annotations/<eval_set>.annotations.jsonl \
      --attempt-alias b1-full-fake --out runs/b1-full-fake-score

分母纪律(§6.5,冻结):只按独立 generation 输出计数——(case_id, output_index)
为样本身份;幂等重复(同一报告重复投递/重复读取/同名字节重复出现)去重后
只计一次;不同 output 即使字节与 report_hash 全同仍分别计数。UNKNOWN
不进误杀/漏检分母,单独报占比。样本不足输出 INSUFFICIENT_SAMPLE
(eval_lib.MIN_SAMPLE_V1),绝不把点估计包装成准入结论。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domains.rendering import error_codes  # noqa: E402
from app.domains.rendering.quality_rules.q1_technical import (  # noqa: E402
    evaluate_q1_technical_for_render_result,
)
from app.domains.rendering.quality_rules.q2_artifacts import (  # noqa: E402
    Q2_THRESHOLD_VERSION_V1,
    evaluate_q2_artifacts,
)
from scripts import eval_corpus  # noqa: E402
from scripts.eval_lib import (  # noqa: E402
    MIN_SAMPLE_V1,
    MIN_SAMPLE_VERSION,
    proportion_estimate,
    rule_error_estimates,
    stratify_rows,
    summarize_attempts,
)

API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = API_ROOT / "eval" / "manifests" / "quality-v2.json"
DEFAULT_NEGATIVES_DIR = API_ROOT / "eval" / "negatives"

SUMMARY_VERSION = "score-quality-rules-v1"
#: B1 标签口径(§6.4):只覆盖 Q1 技术质量 + Q2 图像伪影;规则族按引擎分。
_RULE_FAMILIES = ("q1_technical", "q2_artifacts")

#: 误杀/漏检统计的规则粒度:engine × stable code 多重集合(§6.5「每条 Q2
#: 规则」)。Q1 的 8 个人工格 ↔ stable code 一一对应,同粒度天然成立。
RULE_CODES: dict[str, tuple[str, ...]] = {
    "q1_technical": (
        error_codes.QUALITY_TECHNICAL_DECODE_FAILED,
        error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH,
        error_codes.QUALITY_TECHNICAL_BLANK,
    ),
    "q2_artifacts": (
        error_codes.QUALITY_WIREFRAME_LEAK_LOCAL,
        error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL,
        error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
        error_codes.QUALITY_TECHNICAL_UNDEREXPOSED,
        error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER,
        error_codes.QUALITY_TECHNICAL_CORRUPTION,
    ),
}

#: 分层维度(manifest strata 六维全量;§6.5 点名空间类型/机位/风格/画幅,
#: 户型形状/遮挡同为冻结分层维度,一并输出)。
STRATA_DIMENSIONS: tuple[str, ...] = (
    "space_type", "layout_shape", "camera", "occlusion", "style", "aspect",
)

#: Q1 评测用冻结质量快照:与 config_freeze.build_quality_config_snapshot
#: 同形同值(config 默认值即冻结口径)。Q1 无 code 级回退——快照缺键即
#: KeyError,因此这里显式给全;阈值漂移由 test_quality_q1 的
#: FROZEN_QUALITY_SNAPSHOT 与本常量双钉(漂移即破测试,属故意的 alarm)。
Q1_QUALITY_CONFIG_V1: dict[str, Any] = {
    "config_version": "quality-v1",
    "blank_min_variance": 16.0,
    "blank_max_single_color_ratio": 0.92,
    "min_width": 256,
    "min_height": 256,
    "require_public_url": True,
}


# ---------------------------------------------------------------------------
# 规则执行(确定性:同字节 + 同阈值版本 → 同 issue 多重集合)
# ---------------------------------------------------------------------------


class _ResultView:
    """evaluate_q1_technical_for_render_result 需要的最小 result 形状。"""

    def __init__(self, image_bytes: bytes) -> None:
        self.image_bytes = image_bytes
        self.mime_type = "image/png"
        self.image_url = "eval://inline"


def evaluate_engines(image_bytes: bytes) -> dict[str, frozenset[str]]:
    """单份产物字节 → {规则族: error issue code 多重集合(frozenset)}。

    Q1 走 provider 直出兼容入口(eval 产物即 provider 直出形态),冻结
    快照用 Q1_QUALITY_CONFIG_V1(与生产冻结口径同形同值);Q2 传空
    quality_config → 全键回退 Q2_THRESHOLDS_V1(阈值版本如实记录)。
    """
    q1_report = evaluate_q1_technical_for_render_result(
        _ResultView(image_bytes), quality_config=dict(Q1_QUALITY_CONFIG_V1)
    )
    q2_report = evaluate_q2_artifacts(image_bytes=image_bytes, quality_config={})
    return {
        "q1_technical": frozenset(
            issue.code for issue in q1_report.issues if issue.severity == "error"
        ),
        "q2_artifacts": frozenset(
            issue.code for issue in q2_report.issues if issue.severity == "error"
        ),
    }


# ---------------------------------------------------------------------------
# Mode A:程序化负样本 + 干净正样本
# ---------------------------------------------------------------------------


def ensure_negative_bytes(negatives_dir: Path) -> dict[str, bytes]:
    """重建负样本字节(确定性;git-ignore 的 runs/ 缺失时按注册表重生)。

    重建字节必须与提交清单的 content_sha256 逐一致——不一致即生成器
    漂移(或 Pillow 版本变化),当场报错而不是静默用新字节评测。
    """
    manifest_path = negatives_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    payloads: dict[str, bytes] = {}
    for entry in manifest["negatives"]:
        name = entry["name"]
        path = negatives_dir / entry["file"]
        if path.exists():
            payload = path.read_bytes()
        else:
            payload = eval_corpus.NEGATIVE_BUILDERS[name][2]()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        if digest != entry["content_sha256"]:
            raise SystemExit(
                f"负样本 {name} 内容 hash 漂移: {digest} != {entry['content_sha256']}"
                f"(重跑 uv run python scripts/build_eval_corpus.py 并提交清单)"
            )
        payloads[name] = payload
    return payloads


def clean_positive_bytes() -> dict[str, bytes]:
    """干净正样本(负样本同族基底,确定性):满幅噪声 × 两种子 + 可接受暗图。

    与负样本共享 eval_corpus.noise_image 构造(公开口径,见 eval_corpus
    别名注释)——「检出率 vs 误杀率」对比的是同一基底分布上有无伪影,
    而不是两种不同图片。
    """
    from scripts.eval_corpus import noise_image, png_bytes

    # 全图压暗到阴影裁切阈值之上(亮度 ~32 > shadow_clip_level=5):
    # 「偏暗但可接受」不得触发欠曝(误杀面)。
    dark = noise_image((384, 384), seed=8).point(lambda value: 16 + value // 8)
    return {
        "clean-noise-42": png_bytes(noise_image((384, 384), seed=42)),
        "clean-noise-77": png_bytes(noise_image((384, 384), seed=77)),
        "clean-dark-acceptable": png_bytes(dark),
    }


def build_negatives_records(negatives_dir: Path) -> list[dict[str, Any]]:
    """负样本 + 干净正样本 → 统一记录面(mode A:真值 = 清单期望码/干净)。"""
    records: list[dict[str, Any]] = []
    for name, payload in sorted(ensure_negative_bytes(negatives_dir).items()):
        expected = eval_corpus.NEGATIVE_BUILDERS[name][1]
        codes = evaluate_engines(payload)
        family = "q1_technical" if expected in RULE_CODES["q1_technical"] else "q2_artifacts"
        records.append(
            {
                "case_id": f"negative-{name}",
                "output_index": 0,
                "sample_kind": "programmatic_negative",
                "content_sha256": hashlib.sha256(payload).hexdigest(),
                "rule_codes": {key: sorted(value) for key, value in codes.items()},
                "expected_defect_codes": {family: [expected]},
                "label_unknown": False,
            }
        )
    for name, payload in sorted(clean_positive_bytes().items()):
        codes = evaluate_engines(payload)
        records.append(
            {
                "case_id": f"positive-{name}",
                "output_index": 0,
                "sample_kind": "clean_positive",
                "content_sha256": hashlib.sha256(payload).hexdigest(),
                "rule_codes": {key: sorted(value) for key, value in codes.items()},
                "expected_defect_codes": {},
                "label_unknown": False,
            }
        )
    return records


# ---------------------------------------------------------------------------
# Mode B:标注过的评测 run
# ---------------------------------------------------------------------------


def load_annotation_labels(
    annotations_path: Path, attempt_alias: str
) -> dict[tuple[str, int], dict[str, Any]]:
    """human-annotation-v1 JSONL → {(case_id, output_index): 终值标签}。

    终值( adjudication.final )是唯一真值口径;同一 (case, output) 的
    完全相同重复记录按一次计，终值冲突则直接失败，不能以行顺序决定统计。
    attempt_alias 不匹配的记录拒绝混入——跨 run 的标签没有可比性。
    """
    labels: dict[tuple[str, int], dict[str, Any]] = {}
    with annotations_path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            record = json.loads(text)
            ref = record["output_ref"]
            if ref["attempt_alias"] != attempt_alias:
                raise SystemExit(
                    f"标注第 {line_number} 行 attempt_alias={ref['attempt_alias']!r} "
                    f"!= --attempt-alias {attempt_alias!r}:标签必须来自同一评测 run"
                )
            key = (record["case_id"], int(ref["output_index"]))
            label = _normalized_annotation_label(record)
            existing = labels.get(key)
            if existing is not None:
                if existing != label:
                    raise SystemExit(
                        f"标注第 {line_number} 行与同一输出已有终值冲突: "
                        f"case_id={key[0]!r}, output_index={key[1]}"
                    )
                continue
            labels[key] = label
    return labels


def _normalized_annotation_label(record: dict[str, Any]) -> dict[str, Any]:
    """人工终值归一化为可比较标签，排序消除人工录入顺序差异。"""
    final = record["adjudication"]["final"]
    technical = final["technical"]
    defect_codes: dict[str, list[str]] = {}
    if technical["label"] == "fail":
        defect_codes["q1_technical"] = sorted(technical.get("codes") or [])
    artifacts = final.get("q2_artifacts") or []
    if artifacts:
        defect_codes["q2_artifacts"] = sorted(_artifact_codes_from_cells(record))
    return {
        "unknown": technical["label"] == "unknown",
        "defect_codes": defect_codes,
    }


def _artifact_codes_from_cells(record: dict[str, Any]) -> list[str]:
    """终值 q2_artifacts(artifact/scope)→ stable code(eval_corpus 映射同口径)。"""
    codes: list[str] = []
    for artifact in record["adjudication"]["final"].get("q2_artifacts") or []:
        kind = artifact["artifact"]
        scope = artifact["scope"]
        if kind == "wireframe_leak":
            codes.append(
                error_codes.QUALITY_WIREFRAME_LEAK_LOCAL
                if scope == "local"
                else error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL
            )
        else:
            codes.append(getattr(error_codes, f"QUALITY_TECHNICAL_{kind.upper()}"))
    return codes


def _scene_sort_key(scene_id: str, job_id: str) -> int:
    """_seed_eval_job 的 scene id 约定(<job_id>-s<index>)→ 房间序。

    run_eval_batch 按 model.rooms 顺序 seed scene,index 即主房间=0;
    标注 output_index 的定义是「该 case 第几次独立 generation 的主房间输出」。
    解析不出 index 即 fail-closed:fail-soft 归 0 会在多房间户型上把别的
    房间字节当主房间,真值与字节错绑——统计口径最怕的就是安静错绑。
    """
    suffix = scene_id.removeprefix(f"{job_id}-s")
    if not suffix.isdigit():
        raise SystemExit(f"scene id 不符合 <job_id>-s<index> 约定: {scene_id!r}")
    return int(suffix)


def build_labeled_records(
    run_dir: Path,
    manifest: dict[str, Any],
    labels: dict[tuple[str, int], dict[str, Any]],
) -> list[dict[str, Any]]:
    """run.json + 产物字节 + 终值标签 → 统一记录面(只计有标签的样本)。

    字节定位纪律:按 run.json fixtures 顺序 + attempt_no=output_index+1 +
    主房间 scene 推导资产路径,并以内容 sha256 去重审计(不同 attempt
    产生相同字节是合法样本,分别计数;路径推导错误导致的「同字节同
    identity」才会在 identity 去重时合并——不会,identity 是
    (case, output_index),与字节无关)。
    """
    run_meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    strata_by_case = {case["case_id"]: case["strata"] for case in manifest["cases"]}
    case_ids = [case["case_id"] for case in manifest["cases"]]
    fixtures_order = run_meta["fixtures"]
    for label_case_id, _ in labels:
        if label_case_id not in strata_by_case:
            raise SystemExit(f"标注 case {label_case_id!r} 不在 manifest 中(口径外标签)")
    case_split = {case["case_id"]: case["split"] for case in manifest["cases"]}
    # split 级完整性闸(同 build_annotation_sheet --adjudicate 的纪律):
    # 某 split 全无标签 → 块缺失(不报空块假装评过);部分标注 → 警告,
    # 已标样本照常计入,未标的不进任何分母。
    labeled_splits = {case_split[case_id] for (case_id, _) in labels}
    for split in ("calibration", "holdout"):
        if any(case_split[c] == split for c in case_ids) and split not in labeled_splits:
            print(
                f"[score] 警告:{split} split 无标签,summary 缺 {split} 块",
                file=sys.stderr,
            )
    missing_labels: list[tuple[str, int]] = []
    records: list[dict[str, Any]] = []
    for case_id in case_ids:
        if case_id not in fixtures_order:
            continue
        job_prefix = f"{case_id}-r"
        for output_index in range(manifest_outputs(manifest, case_id)):
            key = (case_id, output_index)
            if key not in labels:
                missing_labels.append(key)
                continue
            asset = _locate_asset(run_dir, job_prefix, output_index)
            if asset is None:
                raise SystemExit(
                    f"找不到 {case_id} output {output_index} 的产物字节"
                    f"(期望 {run_dir}/assets/render-jobs/{job_prefix}{output_index}"
                    f"/scenes/<scene>/1.png)"
                )
            payload = asset.read_bytes()
            codes = evaluate_engines(payload)
            label = labels[key]
            records.append(
                {
                    "case_id": case_id,
                    "output_index": output_index,
                    "sample_kind": "run_output",
                    "content_sha256": hashlib.sha256(payload).hexdigest(),
                    "strata": strata_by_case[case_id],
                    "rule_codes": {k: sorted(v) for k, v in codes.items()},
                    "expected_defect_codes": label["defect_codes"],
                    "label_unknown": label["unknown"],
                }
            )
    if missing_labels:
        print(
            f"[score] 警告:{len(missing_labels)} 个 (case, output) 无标签,"
            f"不计入标注统计(例: {missing_labels[0]})",
            file=sys.stderr,
        )
    return records


def manifest_outputs(manifest: dict[str, Any], case_id: str) -> int:
    for case in manifest["cases"]:
        if case["case_id"] == case_id:
            return int(case["outputs_per_case"])
    return 0


def _locate_asset(run_dir: Path, job_prefix: str, output_index: int) -> Path | None:
    """run_eval_batch 的资产路径推导(attempt_no 恒 1:每 repeat 独立 job)。"""
    job_dir = run_dir / "assets" / "render-jobs" / f"{job_prefix}{output_index}" / "scenes"
    if not job_dir.is_dir():
        return None
    candidates = sorted(
        job_dir.glob("*/1.png"),
        key=lambda path: _scene_sort_key(path.parent.name, f"{job_prefix}{output_index}"),
    )
    return candidates[0] if candidates else None


# ---------------------------------------------------------------------------
# 汇总(统一记录面 → summary.json + report.md)
# ---------------------------------------------------------------------------


def _record_pairs(records: list[dict[str, Any]], family: str, code: str) -> list[dict[str, Any]]:
    """统一记录面 → rule_error_estimates 行(单规则视角)。"""
    pairs = []
    for record in records:
        fired = code in record["rule_codes"].get(family, [])
        if record["label_unknown"]:
            defect = None
        else:
            defect = code in record["expected_defect_codes"].get(family, [])
        pairs.append(
            {
                "case_id": record["case_id"],
                "output_index": record["output_index"],
                "rule_fired": fired,
                "true_defect": defect,
            }
        )
    return pairs


def _family_pairs(records: list[dict[str, Any]], family: str) -> list[dict[str, Any]]:
    """规则族整体视角:族内任一 code 触发即 fired;真值缺陷 = 终值族内任一缺陷码。"""
    pairs = []
    for record in records:
        fired = bool(record["rule_codes"].get(family))
        if record["label_unknown"]:
            defect = None
        else:
            defect = bool(record["expected_defect_codes"].get(family))
        pairs.append(
            {
                "case_id": record["case_id"],
                "output_index": record["output_index"],
                "rule_fired": fired,
                "true_defect": defect,
            }
        )
    return pairs


def _rule_block(pairs: list[dict[str, Any]], *, context: str) -> dict[str, Any]:
    estimates = rule_error_estimates(pairs)
    conflicts = estimates["conflicts"]
    if conflicts:
        # 同 (case, output) 的冲突标注/判定记录是数据完整性问题:统计仍
        # 按首行计(口径见 eval_lib.rule_error_estimates),但必须 loud——
        # stderr 警告 + 落 summary 冲突键列表,供标注复核闭环。
        print(
            f"[score] 警告:{context} 发现 {len(conflicts)} 个冲突重复键"
            f"(同 key 标注/判定不一致,按首行计): {conflicts}",
            file=sys.stderr,
        )
    return {
        "fpr": estimates["fpr"].to_dict(),
        "fnr": estimates["fnr"].to_dict(),
        "unknown_share": estimates["unknown_share"].to_dict(),
        "conflicts": conflicts,
    }


def summarize_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    """记录集合 → 规则表现块(总体;分层/分 split 由调用方先过滤记录)。"""
    families: dict[str, Any] = {}
    for family in _RULE_FAMILIES:
        rules = {
            code: _rule_block(
                _record_pairs(records, family, code),
                context=f"{family}/{code}",
            )
            for code in RULE_CODES[family]
        }
        families[family] = {
            "overall": _rule_block(
                _family_pairs(records, family), context=f"{family}/overall"
            ),
            "rules": rules,
        }
    return {"families": families}


def summarize_negatives_detection(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Mode A 专属:负样本期望码检出率(灵敏度 proxy,单侧下界)+ 干净样本误杀。

    检出率分母 = 期望该 code 的负样本数;干净样本误杀率分母 = 干净样本数。
    两组样本都小(8 + 3),逐码给 INSUFFICIENT_SAMPLE 是常态——哨兵即结论。
    """
    negatives = [r for r in records if r["sample_kind"] == "programmatic_negative"]
    positives = [r for r in records if r["sample_kind"] == "clean_positive"]
    per_rule: dict[str, Any] = {}
    for family in _RULE_FAMILIES:
        for code in RULE_CODES[family]:
            expected = [
                r for r in negatives
                if code in r["expected_defect_codes"].get(family, [])
            ]
            detected = sum(1 for r in expected if code in r["rule_codes"].get(family, []))
            fired_clean = sum(
                1 for r in positives if code in r["rule_codes"].get(family, [])
            )
            per_rule[code] = {
                "family": family,
                "detection_on_expected": proportion_estimate(
                    detected, len(expected), side="lower"
                ).to_dict(),
                "fire_on_clean": proportion_estimate(
                    fired_clean, len(positives), side="upper"
                ).to_dict(),
            }
    return per_rule


def build_summary(
    records: list[dict[str, Any]],
    *,
    mode: str,
    manifest: dict[str, Any] | None,
    eval_set: str,
    run_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    """统一记录面 → summary.json 文档(calibration/holdout/overall + 分层)。"""
    blocks: dict[str, Any] = {}
    if mode == "negatives":
        blocks["overall"] = {
            "sample_count": len(records),
            "per_rule": summarize_negatives_detection(records),
        }
    else:
        split_by_case = {
            case["case_id"]: case["split"] for case in (manifest or {}).get("cases", [])
        }
        subsets: dict[str, list[dict[str, Any]]] = {"overall": records}
        for split in ("calibration", "holdout"):
            subsets[split] = [
                r for r in records if split_by_case.get(r["case_id"]) == split
            ]
        for name, subset in subsets.items():
            block: dict[str, Any] = {
                "sample_count": len(subset),
                **summarize_records(subset),
            }
            strata_blocks: dict[str, Any] = {}
            for dimension in STRATA_DIMENSIONS:
                groups = stratify_rows(subset, dimension)
                strata_blocks[dimension] = {
                    value: {
                        "sample_count": len(group_rows),
                        **summarize_records(group_rows),
                    }
                    for value, group_rows in sorted(groups.items())
                }
            block["strata"] = strata_blocks
            blocks[name] = block

    summary: dict[str, Any] = {
        "summary_version": SUMMARY_VERSION,
        "mode": mode,
        "eval_set": eval_set,
        "min_sample": MIN_SAMPLE_V1,
        "min_sample_version": MIN_SAMPLE_VERSION,
        "ci_convention": (
            "单侧 95% Wilson:通过率/检出率取下界(lower),误杀/漏检/UNKNOWN 取上界(upper)"
        ),
        "denominator_discipline": (
            "独立 generation 输出计一个样本;(case_id, output_index) 幂等去重;"
            "不同 output 即使 report_hash/字节相同仍分别计数;UNKNOWN 不进 FPR/FNR 分母"
        ),
        "q2_threshold_version": Q2_THRESHOLD_VERSION_V1,
        "blocks": blocks,
    }
    if mode == "negatives":
        summary["sample_counts"] = {
            "programmatic_negatives": sum(
                1 for r in records if r["sample_kind"] == "programmatic_negative"
            ),
            "clean_positives": sum(
                1 for r in records if r["sample_kind"] == "clean_positive"
            ),
        }
    if run_meta is not None:
        engineering = summarize_attempts(run_meta.get("attempts", []))
        success = proportion_estimate(
            round(engineering["success_rate"] * engineering["attempt_count"]),
            engineering["attempt_count"],
            side="lower",
        )
        summary["engineering"] = {
            "technical_success_rate": success.to_dict(),
            "p50_duration_ms": engineering["p50_duration_ms"],
            "p95_duration_ms": engineering["p95_duration_ms"],
            "mean_cost": engineering["mean_cost"],
            "total_cost": engineering["total_cost"],
            "attempt_count": engineering["attempt_count"],
            "scene_failures": run_meta.get("scene_failures", []),
            "model_snapshot": run_meta.get("model_snapshot"),
            "label": run_meta.get("label"),
            "renderer": run_meta.get("renderer"),
        }
    return summary


# ---------------------------------------------------------------------------
# Markdown 报告(人读;机器口径以 summary.json 为准)
# ---------------------------------------------------------------------------


def _fmt_estimate(payload: dict[str, Any]) -> str:
    if payload["insufficient"]:
        return (
            f"INSUFFICIENT_SAMPLE ({payload['numerator']}/{payload['denominator']})"
        )
    bound_label = "下界" if payload["ci_side"] == "lower" else "上界"
    return (
        f"{payload['estimate']:.4f} ({payload['numerator']}/{payload['denominator']}, "
        f"95%单侧{bound_label} {payload['ci_bound']:.4f})"
    )


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Q1/Q2 规则表现评分报告",
        "",
        f"- summary_version: `{summary['summary_version']}`",
        f"- mode: `{summary['mode']}`;eval_set: `{summary['eval_set']}`",
        f"- CI 口径:{summary['ci_convention']}",
        f"- 分母纪律:{summary['denominator_discipline']}",
        f"- 最小样本:{summary['min_sample']}(`{summary['min_sample_version']}`)",
        "",
        "> 本报告为 shadow 规则评测证据,**仅内部测试,不构成生产准入**。",
        "",
    ]
    engineering = summary.get("engineering")
    if engineering:
        # 成本为 None(fake 无单价快照)时如实写「无单价快照」,不渲染 None。
        mean_cost = engineering["mean_cost"]
        total_cost = engineering["total_cost"]
        cost_text = (
            f"单图成本均值:{mean_cost};总成本:{total_cost}"
            if mean_cost is not None
            else "成本:无单价快照(fake renderer/未配置单价,不计成本)"
        )
        lines += [
            "## 工程指标(模型调用)",
            "",
            f"- 技术成功率:{_fmt_estimate(engineering['technical_success_rate'])}",
            f"- P50 时延:{engineering['p50_duration_ms']} ms;"
            f" P95 时延:{engineering['p95_duration_ms']} ms",
            f"- {cost_text}",
            f"- attempt 数:{engineering['attempt_count']};"
            f"场景失败:{len(engineering['scene_failures'])}",
            "",
        ]
    if summary["mode"] == "negatives":
        lines += ["## 程序化负样本检出 / 干净样本误杀(按规则)", ""]
        lines += ["| 规则 code | 检出率(负样本) | 误杀率(干净样本) |", "|---|---|---|"]
        for code, block in summary["blocks"]["overall"]["per_rule"].items():
            lines.append(
                f"| `{code}` | {_fmt_estimate(block['detection_on_expected'])} "
                f"| {_fmt_estimate(block['fire_on_clean'])} |"
            )
        lines.append("")
        return "\n".join(lines)

    for block_name in ("overall", "calibration", "holdout"):
        block = summary["blocks"].get(block_name)
        if not block:
            continue
        lines += [f"## {block_name}(样本 {block['sample_count']})", ""]
        for family, family_block in block["families"].items():
            lines.append(f"### {family} 整体")
            lines.append("")
            lines.append(
                f"- 误杀率:{_fmt_estimate(family_block['overall']['fpr'])};"
                f"漏检率:{_fmt_estimate(family_block['overall']['fnr'])};"
                f"UNKNOWN 占比:{_fmt_estimate(family_block['overall']['unknown_share'])}"
            )
            lines.append("")
            lines.append("| 规则 code | 误杀率 | 漏检率 | UNKNOWN 占比 |")
            lines.append("|---|---|---|---|")
            for code, rule in family_block["rules"].items():
                lines.append(
                    f"| `{code}` | {_fmt_estimate(rule['fpr'])} "
                    f"| {_fmt_estimate(rule['fnr'])} "
                    f"| {_fmt_estimate(rule['unknown_share'])} |"
                )
            lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 产物写盘(summary.json + report.md + 评测明细 CSV)
# ---------------------------------------------------------------------------


def write_outputs(out_dir: Path, summary: dict[str, Any], records: list[dict[str, Any]]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_dir / "report.md").write_text(render_markdown(summary) + "\n", encoding="utf-8")
    columns = [
        "case_id", "output_index", "sample_kind", "content_sha256",
        "q1_codes", "q2_codes", "expected_q1_codes", "expected_q2_codes",
        "label_unknown",
    ]
    with (out_dir / "evaluations.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "case_id": record["case_id"],
                    "output_index": record["output_index"],
                    "sample_kind": record["sample_kind"],
                    "content_sha256": record["content_sha256"],
                    "q1_codes": "|".join(record["rule_codes"].get("q1_technical", [])),
                    "q2_codes": "|".join(record["rule_codes"].get("q2_artifacts", [])),
                    "expected_q1_codes": "|".join(
                        record["expected_defect_codes"].get("q1_technical", [])
                    ),
                    "expected_q2_codes": "|".join(
                        record["expected_defect_codes"].get("q2_artifacts", [])
                    ),
                    "label_unknown": int(record["label_unknown"]),
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="B1.8 Q1/Q2 rule performance harness")
    parser.add_argument("--mode", choices=["negatives", "labeled"], required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--negatives-dir", default=str(DEFAULT_NEGATIVES_DIR))
    parser.add_argument("--run", default="", help="labeled 模式:run_eval 输出目录")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--annotations", default="", help="labeled 模式:human-annotation-v1 JSONL")
    parser.add_argument("--attempt-alias", default="", help="labeled 模式:评测 run 别名")
    args = parser.parse_args()

    out_dir = Path(args.out)
    if args.mode == "negatives":
        records = build_negatives_records(Path(args.negatives_dir))
        eval_set = json.loads(
            (Path(args.negatives_dir) / "manifest.json").read_text(encoding="utf-8")
        )["eval_set"]
        summary = build_summary(
            records, mode="negatives", manifest=None, eval_set=eval_set, run_meta=None
        )
    else:
        if not (args.run and args.annotations and args.attempt_alias):
            parser.error("labeled 模式需 --run/--annotations/--attempt-alias")
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        run_dir = Path(args.run)
        run_meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        labels = load_annotation_labels(Path(args.annotations), args.attempt_alias)
        records = build_labeled_records(run_dir, manifest, labels)
        summary = build_summary(
            records,
            mode="labeled",
            manifest=manifest,
            eval_set=manifest["eval_set"],
            run_meta=run_meta,
        )

    write_outputs(out_dir, summary, records)
    print(
        f"[score] mode={args.mode} samples={len(records)} -> {out_dir}/summary.json "
        f"(+ report.md, evaluations.csv)"
    )


if __name__ == "__main__":
    main()
