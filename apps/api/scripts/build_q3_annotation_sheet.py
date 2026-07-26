"""生成和仲裁 Q3 双评分员标注表。

    uv run python scripts/build_q3_annotation_sheet.py \
      --attempt-alias q3-calibration-run --out runs/q3/annotation-sheet.csv

    uv run python scripts/build_q3_annotation_sheet.py --adjudicate \
      --sheet runs/q3/annotation-sheet.csv --rater-a rater-a --rater-b rater-b \
      --adjudicator lead-01 --annotations-out eval/annotations/q3.annotations.jsonl \
      --disagreements-out runs/q3/disagreements.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import q3_annotation  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = API_ROOT / "eval" / "manifests" / "quality-v2.json"


def _emit_sheet(args: argparse.Namespace) -> None:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    rows = q3_annotation.q3_annotation_sheet_rows(manifest, attempt_alias=args.attempt_alias)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=q3_annotation.Q3_SCORE_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in q3_annotation.Q3_SCORE_COLUMNS})
    print(f"[q3-annotation] {len(rows)} rows -> {target}")


def _adjudicate(args: argparse.Namespace) -> None:
    with Path(args.sheet).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise SystemExit(f"标注表为空: {args.sheet}")
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    expected = sum(case["outputs_per_case"] for case in manifest["cases"])
    if rows[0].get("eval_set") != manifest["eval_set"]:
        raise SystemExit("标注表 eval_set 与 manifest 不一致")
    if len(rows) != expected and not args.partial:
        raise SystemExit(
            f"标注表行数 {len(rows)} != manifest 期望 {expected}; 确需部分仲裁加 --partial"
        )
    records, disagreements = q3_annotation.adjudicate_q3_annotation_rows(
        rows,
        rater_alias_a=args.rater_a,
        rater_alias_b=args.rater_b,
        adjudicator_alias=args.adjudicator,
    )
    output = Path(args.annotations_out)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    disagreement_output = Path(args.disagreements_out)
    disagreement_output.parent.mkdir(parents=True, exist_ok=True)
    with disagreement_output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=q3_annotation.Q3_SCORE_COLUMNS)
        writer.writeheader()
        for row in disagreements:
            writer.writerow({key: row.get(key, "") for key in q3_annotation.Q3_SCORE_COLUMNS})
    print(
        f"[q3-annotation] {len(records)} records, disagreements={len(disagreements)} "
        f"-> {output}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Q3 双评分员标注与仲裁")
    parser.add_argument("--adjudicate", action="store_true")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--attempt-alias", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--sheet", default="")
    parser.add_argument("--rater-a", default="rater-a")
    parser.add_argument("--rater-b", default="rater-b")
    parser.add_argument("--adjudicator", default="")
    parser.add_argument("--annotations-out", default="")
    parser.add_argument("--disagreements-out", default="")
    parser.add_argument("--partial", action="store_true")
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
