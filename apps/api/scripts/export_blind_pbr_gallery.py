#!/usr/bin/env python3
"""Export anonymized PBR panels for RENDER-001 step 9 blind scoring.

Copies one formal c=1 ``pbr_base.png`` per candidate×fixture from a benchmark
run into a shuffled panel list. The reveal key maps panel IDs → candidates and
must stay sealed until human scores are locked.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.renderer_spike.metrics import DEFAULT_SCHEDULE_SEED  # noqa: E402

# CSV 表头使用中文；内部仍用英文键做兼容映射。
DIMENSION_COLUMNS = (
    ("structure", "结构观感"),
    ("material", "材质可信度"),
    ("lighting", "灯光"),
    ("exposure", "曝光"),
    ("deliverability", "整体可交付性"),
)
CSV_COLUMNS = (
    ("panel_id", "面板编号"),
    ("fixture_id", "夹具ID"),
    ("rater_id", "评分员"),
    *DIMENSION_COLUMNS,
    ("notes", "备注"),
)


def _pick_formal_c1(metrics_path: Path) -> dict[tuple[str, str], dict]:
    picked: dict[tuple[str, str], dict] = {}
    for line in metrics_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("event") != "run_result":
            continue
        if row.get("phase") != "formal" or row.get("concurrency") != 1:
            continue
        if not row.get("ok") or int(row.get("repeat_index", -1)) != 0:
            continue
        key = (str(row["candidate_id"]), str(row["fixture_id"]))
        if key not in picked:
            picked[key] = row
    return picked


def export_gallery(
    *,
    run_root: Path,
    out_root: Path,
    seed: int = DEFAULT_SCHEDULE_SEED,
) -> dict:
    metrics_path = run_root / "metrics.jsonl"
    if not metrics_path.is_file():
        raise SystemExit(f"missing {metrics_path}")
    picked = _pick_formal_c1(metrics_path)
    if len(picked) < 1:
        raise SystemExit("no formal c=1 successful runs found")

    panels: list[dict] = []
    for (candidate_id, fixture_id), row in sorted(picked.items()):
        cas = row.get("cas_files") or {}
        digest = cas.get("pbr_base.png")
        if not digest:
            raise SystemExit(f"missing pbr_base.png CAS for {candidate_id}/{fixture_id}")
        src = run_root / "cas" / "by-hash" / digest
        if not src.is_file():
            raise SystemExit(f"missing CAS blob {src}")
        panels.append(
            {
                "candidate_id": candidate_id,
                "fixture_id": fixture_id,
                "run_id": row["run_id"],
                "package_content_hash": row.get("package_content_hash"),
                "cas_digest": digest,
                "src": src,
            }
        )

    rng = random.Random(seed)
    order = list(range(len(panels)))
    rng.shuffle(order)

    gallery_dir = out_root / "gallery"
    gallery_dir.mkdir(parents=True, exist_ok=True)
    reveal: list[dict] = []
    index_rows: list[dict] = []
    for seq, idx in enumerate(order, start=1):
        panel = panels[idx]
        panel_id = f"S{seq:02d}"
        dest = gallery_dir / f"{panel_id}.png"
        shutil.copyfile(panel["src"], dest)
        reveal.append(
            {
                "panel_id": panel_id,
                "candidate_id": panel["candidate_id"],
                "fixture_id": panel["fixture_id"],
                "run_id": panel["run_id"],
                "package_content_hash": panel["package_content_hash"],
                "cas_digest": panel["cas_digest"],
            }
        )
        index_rows.append(
            {
                "panel_id": panel_id,
                "fixture_id": panel["fixture_id"],
                "image": str(dest.relative_to(out_root)),
                "note": "候选身份密封于 reveal-key.json",
            }
        )

    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "reveal-key.json").write_text(
        json.dumps(
            {
                "schema": "render001-blind-reveal-v1",
                "seed": seed,
                "source_run": str(run_root),
                "panels": reveal,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    dim_zh = [zh for _en, zh in DIMENSION_COLUMNS]
    (out_root / "gallery-index.json").write_text(
        json.dumps(
            {
                "schema": "render001-blind-gallery-v1",
                "seed": seed,
                "dimensions": dim_zh,
                "dimensions_en": [en for en, _zh in DIMENSION_COLUMNS],
                "scale": "1-5 整数",
                "panels": index_rows,
                "instructions": [
                    "评分前请勿打开 reveal-key.json。",
                    "评分维度：结构观感、材质可信度、灯光、曝光、整体可交付性。",
                    "使用 1-5 整数；需两名评分员；任维度分差大于 1 需第三人仲裁。",
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    scores_path = out_root / "scores-template.csv"
    fieldnames_zh = [zh for _en, zh in CSV_COLUMNS]
    with scores_path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames_zh)
        writer.writeheader()
        for row in index_rows:
            for rater_id in ("A", "B"):
                writer.writerow(
                    {
                        "面板编号": row["panel_id"],
                        "夹具ID": row["fixture_id"],
                        "评分员": rater_id,
                        "结构观感": "",
                        "材质可信度": "",
                        "灯光": "",
                        "曝光": "",
                        "整体可交付性": "",
                        "备注": "",
                    }
                )

    manifest = {
        "ok": True,
        "panel_count": len(index_rows),
        "gallery_dir": str(gallery_dir),
        "scores_template": str(scores_path),
        "reveal_key": str(out_root / "reveal-key.json"),
        "gallery_index": str(out_root / "gallery-index.json"),
    }
    (out_root / "export-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run",
        type=Path,
        default=Path("runs/render-001-step8-benchmark"),
        help="Benchmark run root containing metrics.jsonl and cas/",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("runs/render-001-step9-blind"),
        help="Output directory for gallery + sealed reveal key",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SCHEDULE_SEED)
    args = parser.parse_args()
    manifest = export_gallery(run_root=args.run, out_root=args.out, seed=args.seed)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
