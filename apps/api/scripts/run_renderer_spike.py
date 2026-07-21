"""CLI entry for RENDER-001 offline renderer spike (preflight/smoke/benchmark/analyze)."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

# Allow `python scripts/run_renderer_spike.py` without exporting PYTHONPATH.
_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from scripts.renderer_spike.metrics import DEFAULT_SCHEDULE_SEED, iter_jsonl  # noqa: E402
from scripts.renderer_spike.runner import SpikeRunner  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_renderer_spike.py",
        description="RENDER-001 deterministic renderer spike runner (offline only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    preflight = sub.add_parser("preflight", help="Report candidate capabilities and versions.")
    preflight.add_argument("--fixtures", required=True, type=Path)
    preflight.add_argument(
        "--candidates",
        required=True,
        help="Comma-separated: blender,three,fake",
    )

    smoke = sub.add_parser("smoke", help="Single-fixture smoke for selected candidates.")
    smoke.add_argument("--fixtures", required=True, type=Path)
    smoke.add_argument("--candidates", required=True)
    smoke.add_argument("--offline", action="store_true")
    smoke.add_argument("--out", required=True, type=Path)
    smoke.add_argument("--timeout-s", type=float, default=120.0)
    smoke.add_argument(
        "--no-evaluate",
        action="store_true",
        help="Skip hard-gate evaluator (useful for fake adapter infrastructure checks).",
    )
    smoke.add_argument(
        "--keep-work",
        action="store_true",
        help="Retain per-run work dirs (pbr_base.png, driver_meta.json) for inspection.",
    )
    smoke.add_argument(
        "--fixture",
        action="append",
        dest="fixture_ids",
        default=None,
        help="Optional fixture id (repeatable). Default: all from index.json.",
    )

    benchmark = sub.add_parser("benchmark", help="Warmup + repeated offline benchmark.")
    benchmark.add_argument("--fixtures", required=True, type=Path)
    benchmark.add_argument("--candidates", required=True)
    benchmark.add_argument("--width", type=int, default=1024)
    benchmark.add_argument("--height", type=int, default=1024)
    benchmark.add_argument("--warmups", type=int, default=1)
    benchmark.add_argument("--repeats", type=int, default=20)
    benchmark.add_argument("--concurrency", default="1", help="Comma-separated concurrency levels")
    benchmark.add_argument(
        "--concurrent-rounds",
        type=int,
        default=5,
        help="Formal rounds per candidate×fixture for concurrency levels > 1",
    )
    benchmark.add_argument("--offline", action="store_true")
    benchmark.add_argument("--out", required=True, type=Path)
    benchmark.add_argument("--timeout-s", type=float, default=120.0)
    benchmark.add_argument("--seed", type=int, default=DEFAULT_SCHEDULE_SEED)
    benchmark.add_argument("--no-evaluate", action="store_true")
    benchmark.add_argument(
        "--keep-work",
        action="store_true",
        help="Retain per-run work dirs (pbr_base.png, driver_meta.json) for inspection.",
    )
    benchmark.add_argument(
        "--fixture",
        action="append",
        dest="fixture_ids",
        default=None,
    )

    analyze = sub.add_parser("analyze", help="Build decision report from a completed run.")
    analyze.add_argument("--run", required=True, type=Path)
    analyze.add_argument("--scores", required=True, type=Path)
    analyze.add_argument("--out", required=True, type=Path)

    return parser


def _parse_candidates(raw: str) -> list[str]:
    items = [part.strip() for part in raw.split(",") if part.strip()]
    if not items:
        raise SystemExit("at least one candidate required")
    return items


def _parse_concurrency(raw: str) -> list[int]:
    levels = [int(part.strip()) for part in raw.split(",") if part.strip()]
    if not levels:
        raise SystemExit("at least one concurrency level required")
    return levels


def _load_summary(run_dir: Path) -> dict[str, Any]:
    summary_path = run_dir / "summary.json"
    if not summary_path.is_file():
        raise SystemExit(f"missing run summary: {summary_path}")
    return json.loads(summary_path.read_text(encoding="utf-8"))


def _load_run_results(run_dir: Path) -> list[dict[str, Any]]:
    metrics_path = run_dir / "metrics.jsonl"
    if not metrics_path.is_file():
        raise SystemExit(f"missing metrics jsonl: {metrics_path}")
    return [row for row in iter_jsonl(metrics_path) if row.get("event") == "run_result"]


def _load_scores(scores_path: Path) -> list[dict[str, str]]:
    if not scores_path.is_file():
        raise SystemExit(f"missing scores csv: {scores_path}")
    with scores_path.open("r", encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def _score_float(row: dict[str, str], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        raw = row.get(key)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            return float(raw)
        except ValueError:
            continue
    return None


def _summarize_scores(rows: list[dict[str, str]]) -> dict[str, Any]:
    by_candidate: dict[str, list[float]] = {}
    for row in rows:
        candidate = (
            row.get("candidate_id")
            or row.get("candidate")
            or row.get("候选")
            or row.get("renderer")
            or "unknown"
        )
        values = [
            _score_float(row, ("structure", "结构观感", "结构")),
            _score_float(row, ("material", "材质可信度", "材质")),
            _score_float(row, ("lighting", "灯光", "曝光")),
            _score_float(row, ("deliverability", "可交付性", "可交付")),
            _score_float(row, ("overall", "总分", "整体")),
        ]
        numeric = [v for v in values if v is not None]
        if numeric:
            by_candidate.setdefault(str(candidate), []).append(sum(numeric) / len(numeric))
    return {
        candidate: {
            "count": len(values),
            "average": round(sum(values) / len(values), 4) if values else None,
        }
        for candidate, values in sorted(by_candidate.items())
    }


def _write_analysis_report(
    *,
    run_dir: Path,
    scores_path: Path,
    out_path: Path,
) -> dict[str, Any]:
    summary = _load_summary(run_dir)
    results = _load_run_results(run_dir)
    scores = _load_scores(scores_path)
    score_summary = _summarize_scores(scores)
    failures = [row for row in results if not row.get("ok")]
    by_candidate: dict[str, dict[str, int]] = {}
    for row in results:
        candidate = str(row.get("candidate_id") or "unknown")
        stat = by_candidate.setdefault(candidate, {"ok": 0, "failed": 0})
        if row.get("ok"):
            stat["ok"] += 1
        else:
            stat["failed"] += 1
    repeatability_ok = bool(summary.get("repeatability_ok", True))
    rss_missing = list(summary.get("missing_peak_rss_run_ids") or [])
    mechanical_ok = (
        bool(summary.get("ok"))
        and not failures
        and repeatability_ok
        and not rss_missing
    )
    decision = "MECHANICAL_PASS_REVIEW_REQUIRED" if mechanical_ok else "EXTEND_OR_NO_GO"

    lines = [
        "# RENDER-001 分析报告",
        "",
        f"- run: `{run_dir}`",
        f"- scores: `{scores_path}`",
        f"- mechanical_ok: `{str(mechanical_ok).lower()}`",
        f"- decision_hint: `{decision}`",
        f"- n_formal_ok/n_formal: `{summary.get('n_formal_ok')}/{summary.get('n_formal')}`",
        f"- residual_ok: `{str(summary.get('residual_ok')).lower()}`",
        f"- repeatability_ok: `{str(repeatability_ok).lower()}`",
        f"- missing_peak_rss_count: `{len(rss_missing)}`",
        "",
        "## 候选运行计数",
        "",
    ]
    for candidate, stat in sorted(by_candidate.items()):
        lines.append(f"- `{candidate}`: ok={stat['ok']} failed={stat['failed']}")
    lines.extend(["", "## 人工评分摘要", ""])
    if score_summary:
        for candidate, stat in score_summary.items():
            lines.append(
                f"- `{candidate}`: count={stat['count']} average={stat['average']}"
            )
    else:
        lines.append("- 未找到可解析的数值评分行")
    if failures:
        lines.extend(["", "## 首批失败样本", ""])
        for row in failures[:20]:
            lines.append(
                "- "
                f"`{row.get('run_id')}` {row.get('candidate_id')}/"
                f"{row.get('fixture_id')} code={row.get('error_code')} "
                f"eval_issues={row.get('eval_issues')}"
            )
    if summary.get("repeatability"):
        lines.extend(["", "## 重复性", ""])
        for key, row in sorted(summary["repeatability"].items()):
            lines.append(
                f"- `{key}`: ok={row.get('ok')} runs={row.get('formal_runs')} "
                f"pbr_ssim={row.get('min_pbr_ssim')} "
                f"depth_diff={row.get('max_depth_abs_diff')} "
                f"normal_diff={row.get('max_normal_abs_diff')}"
            )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "out": str(out_path),
        "mechanical_ok": mechanical_ok,
        "decision_hint": decision,
        "failures": len(failures),
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "analyze":
        report = _write_analysis_report(
            run_dir=args.run,
            scores_path=args.scores,
            out_path=args.out,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    candidates = _parse_candidates(args.candidates)
    offline = bool(getattr(args, "offline", False))
    # Default offline for smoke/benchmark when flag present; preflight always offline-safe.
    if args.command in {"smoke", "benchmark"} and not offline:
        # Plan requires offline formal runs; warn but allow explicit online for debug.
        print("warning: --offline not set; network guard disabled", file=sys.stderr)

    if args.command == "preflight":
        runner = SpikeRunner(
            fixtures_root=args.fixtures,
            out_root=Path("runs/render-001-preflight"),
            offline=True,
        )
        reports = runner.preflight(candidates)
        print(json.dumps({"preflight": reports}, ensure_ascii=False, indent=2))
        return 0 if all(row.get("ok") for row in reports) else 2

    runner = SpikeRunner(
        fixtures_root=args.fixtures,
        out_root=args.out,
        offline=offline,
        timeout_s=float(args.timeout_s),
        schedule_seed=int(getattr(args, "seed", DEFAULT_SCHEDULE_SEED)),
        evaluate=not bool(getattr(args, "no_evaluate", False)),
        keep_work=bool(getattr(args, "keep_work", False)),
    )

    if args.command == "smoke":
        summary = runner.run_smoke(
            candidates=candidates,
            fixture_ids=args.fixture_ids,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary.get("ok") else 1

    if args.command == "benchmark":
        # width/height are frozen in packages; accept CLI flags for contract only.
        del args.width, args.height
        summary = runner.run_benchmark(
            candidates=candidates,
            fixture_ids=args.fixture_ids,
            warmups=args.warmups,
            repeats=args.repeats,
            concurrency_levels=_parse_concurrency(args.concurrency),
            concurrent_rounds=int(args.concurrent_rounds),
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary.get("ok") else 1

    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
