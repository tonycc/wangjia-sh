"""双评分员标注表与仲裁(阶段 B1 / Task B1.7,设计 §6.4/§11)。

B1 标签只覆盖技术质量(technical)与 Q2 图像伪影(q2_artifacts),不要求评分员
判断复杂结构语义(B2 另建)。三态布尔格(1/0,留白=未评)+ wireframe 枚举
(none|local|global);_a/_b/_final 列约定同 eval_lib 的打分表。

    # 1) 从 manifest 生成空白标注表(每 case × outputs_per_case 一行)
    uv run python scripts/build_annotation_sheet.py \\
        --manifest eval/manifests/quality-v2.json \\
        --attempt-alias b1-baseline-run1 --out runs/annotation/sheet.csv

    # 2) 双评分员各自填 _a/_b 列;仲裁员对分歧行填 _final 列

    # 3) 仲裁汇总:标注表 → annotations JSONL(human-annotation-v1)+ 分歧表 CSV
    uv run python scripts/build_annotation_sheet.py --adjudicate \\
        --sheet runs/annotation/sheet.csv --rater-a rater-a --rater-b rater-b \\
        --adjudicator lead-01 \\
        --annotations-out eval/annotations/q0-q2-baseline-v2.annotations.jsonl \\
        --disagreements-out runs/annotation/disagreements.csv

评分员/仲裁员只用 alias;输出以 attempt_alias + output_index 引用评测 run 内
资产,绝不暴露内部 DB id(§11)。CSV/JSONL 之外没有第三种事实源。
"""

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import eval_corpus  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = API_ROOT / "eval" / "manifests" / "quality-v2.json"


def _emit_sheet(args: argparse.Namespace) -> None:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    rows = eval_corpus.annotation_sheet_rows(manifest, attempt_alias=args.attempt_alias)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=eval_corpus.TECHNICAL_SCORE_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in eval_corpus.TECHNICAL_SCORE_COLUMNS})
    print(
        f"[annotation] {len(rows)} rows "
        f"({len(manifest['cases'])} cases × outputs_per_case) -> {out}"
    )


def _adjudicate(args: argparse.Namespace) -> None:
    with Path(args.sheet).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise SystemExit(f"标注表为空: {args.sheet}")
    eval_set = rows[0].get("eval_set") or ""

    # 完整性闸(评审 I2):--sheet 必须是完整标注表(分歧行填好 _final 后
    # 合并回全表再跑本步),防止拿分歧子集当全量静默出标签。
    expected_rows: int | None = None
    manifest_path = Path(args.manifest)
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("eval_set") != eval_set:
            raise SystemExit(
                f"标注表 eval_set={eval_set!r} 与 manifest "
                f"{manifest.get('eval_set')!r} 不一致——拿错 manifest 或旧语料的表,"
                "拒绝仲裁(语料升名后必须重新出表)"
            )
        expected_rows = sum(case["outputs_per_case"] for case in manifest["cases"])
    if expected_rows is not None and len(rows) != expected_rows and not args.partial:
        raise SystemExit(
            f"标注表行数 {len(rows)} != manifest 期望 {expected_rows}"
            f"(eval_set={eval_set})。--sheet 必须是完整标注表——分歧表填好 "
            f"_final 后合并回全表再仲裁;确需部分仲裁加 --partial。"
        )

    records, disagreements = eval_corpus.adjudicate_annotation_rows(
        rows,
        rater_alias_a=args.rater_a,
        rater_alias_b=args.rater_b,
        adjudicator_alias=args.adjudicator,
    )
    document = eval_corpus.annotation_document(records, eval_set=eval_set)

    annotations_out = Path(args.annotations_out)
    annotations_out.parent.mkdir(parents=True, exist_ok=True)
    with annotations_out.open("w", encoding="utf-8") as handle:
        for record in document["records"]:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    disagreements_out = Path(args.disagreements_out)
    disagreements_out.parent.mkdir(parents=True, exist_ok=True)
    with disagreements_out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=eval_corpus.TECHNICAL_SCORE_COLUMNS)
        writer.writeheader()
        for row in disagreements:
            writer.writerow({col: row.get(col, "") for col in eval_corpus.TECHNICAL_SCORE_COLUMNS})

    agree = sum(1 for r in records if r["adjudication"]["status"] == "agree")
    print(
        f"[annotation] {len(records)} records (agree={agree}, "
        f"adjudicated={len(records) - agree}) -> {annotations_out}; "
        f"分歧表 {len(disagreements)} 行 -> {disagreements_out}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="B1 double-rater annotation sheet (B1.7)")
    parser.add_argument("--adjudicate", action="store_true", help="仲裁汇总模式(默认生成空白表)")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--attempt-alias", default="", help="评测 run 别名(非 DB attempt id)")
    parser.add_argument("--out", default="", help="空白标注表输出 CSV")
    parser.add_argument("--sheet", default="", help="已填标注表 CSV(仲裁模式)")
    parser.add_argument("--rater-a", default="rater-a")
    parser.add_argument("--rater-b", default="rater-b")
    parser.add_argument("--adjudicator", default="")
    parser.add_argument("--annotations-out", default="")
    parser.add_argument("--disagreements-out", default="")
    parser.add_argument(
        "--partial", action="store_true",
        help="允许对部分行数仲裁(默认要求 --sheet 行数与 manifest 一致)",
    )
    args = parser.parse_args()

    if args.adjudicate:
        if not (args.sheet and args.annotations_out and args.disagreements_out):
            parser.error("仲裁模式需 --sheet/--annotations-out/--disagreements-out")
        _adjudicate(args)
    else:
        if not (args.attempt_alias and args.out):
            parser.error("生成标注表需 --attempt-alias 与 --out")
        _emit_sheet(args)


if __name__ == "__main__":
    main()
