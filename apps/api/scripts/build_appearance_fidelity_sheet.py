"""商品保真一致率评审表生成 CLI（M4-5 / 阶段 B1，§0.2 结果层）。

从样本 manifest 收集「渲染输出图 + 各绑定家具 appearance_ref」，产出：
1. 每样本一张对比拼图 PNG（输出图 + 各 appearance_ref，确定性布局）；
2. 人工评审 CSV（每绑定家具一行，含辅助指标 color_hist_corr / mse_sim 供参考，
   score 列留白待人工填 1/0）。

manifest（JSON）示例：

    {
      "cases": [
        {
          "case_alias": "gen-fam01-living",           # 脱敏别名，不暴露 DB id
          "output_image": "runs/x/output/fam01.png",   # 渲染输出图（相对 --root）
          "refs": [
            {"slot_id": "s1", "furniture_name": "沙发",
             "delivery_kind": "primary",
             "ref_image": "assets/s1.webp"},
            {"slot_id": "s2", "furniture_name": "茶几",
             "delivery_kind": "contact_sheet",
             "ref_image": "assets/s2.webp"}
          ]
        }
      ]
    }

用法：

    uv run python scripts/build_appearance_fidelity_sheet.py \\
        --manifest eval/manifests/appearance-fidelity-v1.json \\
        --root runs/appearance-fidelity \\
        --sheets-out runs/appearance-fidelity/sheets \\
        --csv-out runs/appearance-fidelity/review.csv

评审：评分员对每行 score 填 1（可辨认一致）/0（不一致），note 填备注；
汇总用 scripts/appearance_fidelity.fidelity_rate 计算一致率（§0.2 结果层指标）。
混合度量：辅助指标仅供参考，「可辨认一致」以人工判定为准。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import appearance_fidelity as af  # noqa: E402

CSV_COLUMNS = [
    "case_alias",
    "slot_id",
    "furniture_name",
    "delivery_kind",
    "color_hist_corr",
    "mse_sim",
    "score",
    "note",
]


def _load_case(case_spec: dict, root: Path) -> af.FidelityCase:
    refs = tuple(
        af.FidelityRef(
            slot_id=str(r["slot_id"]),
            furniture_name=str(r["furniture_name"]),
            delivery_kind=str(r["delivery_kind"]),
            ref_bytes=(root / r["ref_image"]).read_bytes(),
        )
        for r in case_spec.get("refs", [])
    )
    return af.FidelityCase(
        case_alias=str(case_spec["case_alias"]),
        output_bytes=(root / case_spec["output_image"]).read_bytes(),
        refs=refs,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="样本清单 JSON")
    parser.add_argument("--root", required=True, help="图像路径相对根目录")
    parser.add_argument("--sheets-out", required=True, help="对比拼图输出目录")
    parser.add_argument("--csv-out", required=True, help="评审 CSV 输出路径")
    args = parser.parse_args(argv)

    root = Path(args.root)
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    sheets_dir = Path(args.sheets_out)
    sheets_dir.mkdir(parents=True, exist_ok=True)

    all_rows: list[dict[str, str]] = []
    for case_spec in manifest.get("cases", []):
        case = _load_case(case_spec, root)
        sheet_png = af.build_fidelity_sheet_image(case)
        (sheets_dir / f"{case.case_alias}.png").write_bytes(sheet_png)
        all_rows.extend(af.review_rows(case))

    csv_path = Path(args.csv_out)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"sheets: {len(manifest.get('cases', []))} -> {sheets_dir}")
    print(f"review csv: {len(all_rows)} rows -> {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
