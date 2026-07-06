"""汇总打分(OPT1-9):读填好的 CSV + run.json,产出指标汇总 markdown。

    uv run python scripts/score_eval.py --run runs/L1 --out docs/eval/results/L1-baseline.md

逐开口召回/误生成/方位/位置误差、逐房间通过率、成功率/P95/成本、重复间波动、
双评分员分歧行(待仲裁)。配置间 AB = 两份 run 汇总并排(OPT1-10/11 复用)。
"""

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import (  # noqa: E402
    disagreement_rows,
    per_room_pass_rate,
    recall_rate_volatility,
    summarize_attempts,
    summarize_openings,
)

_OPENING_DISAGREEMENT = [
    ("recalled_a", "recalled_b"),
    ("orientation_ok_a", "orientation_ok_b"),
]


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def render_summary(run_meta: dict, opening_rows: list[dict], scene_rows: list[dict]) -> str:
    openings = summarize_openings(opening_rows)
    attempts = summarize_attempts(run_meta.get("attempts", []))
    volatility = recall_rate_volatility(opening_rows)
    pass_rate = per_room_pass_rate(opening_rows)
    disagreements = disagreement_rows(opening_rows, _OPENING_DISAGREEMENT)

    lines = [
        f"# 评测汇总：{run_meta.get('label', 'unknown')}",
        "",
        f"- git commit: `{run_meta.get('git_commit', 'unknown')}`",
        f"- 档位/渲染器: {run_meta.get('tier')} / {run_meta.get('renderer')}",
        f"- 重复次数: {run_meta.get('repeats')}｜画布: {run_meta.get('canvas')}"
        f"｜匹配集阈值: {run_meta.get('min_opening_width_frac')}",
        f"- 模型快照: {run_meta.get('model_snapshot')}",
        "",
        "## 门槛口径",
        f"- 逐房间通过率（可见开口全召回且方位正确）: **{_fmt(pass_rate)}**",
        "",
        "## 逐开口指标（仲裁后）",
        f"- 召回率: {_fmt(openings['recall_rate'])}"
        f"（重复间波动 {_fmt(volatility['min'])}~{_fmt(volatility['max'])}）",
        f"- 方位正确率: {_fmt(openings['orientation_accuracy'])}",
        f"- 归一化位置误差(均值): {_fmt(openings['mean_position_error'])}",
        f"- 匹配集开口数: {openings['opening_count']}",
        "",
        "## 工程项",
        f"- 成功率: {_fmt(attempts['success_rate'])}",
        f"- P95 时长(ms): {_fmt(attempts['p95_duration_ms'])}",
        f"- 单图成本: {_fmt(attempts['mean_cost'])}",
        "",
        f"## 待仲裁分歧行: {len(disagreements)}",
    ]
    for row in disagreements:
        lines.append(
            f"- {row.get('fixture_alias')}/{row.get('room_id')}"
            f"/r{row.get('repeat_index')} opening={row.get('opening_id')}"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="AI render eval scorer")
    parser.add_argument("--run", required=True, help="run 目录(含 run.json + 填好的 CSV)")
    parser.add_argument("--out", required=True, help="汇总 markdown 输出路径")
    args = parser.parse_args()

    run_dir = Path(args.run)
    run_meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    opening_rows = _read_csv(run_dir / "scores-openings.csv")
    scene_rows = _read_csv(run_dir / "scores-scenes.csv")

    summary = render_summary(run_meta, opening_rows, scene_rows)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(summary, encoding="utf-8")
    print(f"[eval] summary -> {out}")


if __name__ == "__main__":
    main()
