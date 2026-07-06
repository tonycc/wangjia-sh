"""跑批 runner(OPT1-9):进程内直跑渲染管线,汇出 run.json + 打分表 CSV。

    uv run python scripts/run_eval.py --tier smoke --renderer fake --label L1-baseline --out runs/L1

正式跑批用真实适配器(--renderer real,协议/模型/密钥经 env);fake 供框架自测/CI。
产物(控制图/生成图/CSV/run.json)写 --out 目录,git-ignore 不入库。
"""

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import (  # noqa: E402
    MIN_OPENING_WIDTH_FRAC,
    OPENING_SCORE_COLUMNS,
    SCENE_SCORE_COLUMNS,
    FakeRenderer,
    LocalDirStorage,
    load_fixture,
    run_eval_batch,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
SMOKE_LIMIT = 2


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3]
        ).decode().strip()
    except Exception:
        return "unknown"


def _snapshot(entity) -> dict:
    params = entity.parameters_json or {}
    return {
        "protocol": entity.protocol, "model": entity.model_id,
        "params": params, "unit_price": params.get("unit_price"),
    }


def _build_real_renderer(args: argparse.Namespace):
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    if args.use_default_model:
        from app.db.session import SessionLocal
        from app.domains.ai_models.errors import AiModelNotFoundError
        from app.domains.ai_models.service import AiModelService

        session = SessionLocal()
        try:
            entity = AiModelService(session).get_default_entity(tenant_id=args.tenant_id)
            return build_ai_renderer_from_model(entity), _snapshot(entity)
        except AiModelNotFoundError:
            raise SystemExit(
                f"租户 {args.tenant_id} 未配置默认 AI 模型;去掉 --use-default-model 显式指定"
            ) from None
        finally:
            session.close()

    if not (args.endpoint and args.model and args.api_key):
        raise SystemExit("real 渲染器需 --endpoint/--model/--api-key,或改用 --use-default-model")
    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig

    entity = AiModelConfig(
        id="eval-model", tenant_id="eval", name="eval", provider_preset=args.provider,
        protocol=args.protocol, endpoint_mode="base_url", endpoint=args.endpoint,
        model_id=args.model, api_key_ciphertext=secret_crypto.encrypt(args.api_key),
        parameters_json={"image_size": args.size}, is_default=True,
        verification_status="passed",
    )
    return build_ai_renderer_from_model(entity), _snapshot(entity)


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})


def main() -> None:
    from app.core.tenancy import DEFAULT_TENANT_ID

    parser = argparse.ArgumentParser(description="AI render eval runner")
    parser.add_argument("--tier", choices=["smoke", "full"], default="smoke")
    parser.add_argument("--renderer", choices=["fake", "real"], default="fake")
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--control-style", choices=["lineart", "semantic"], default="lineart")
    parser.add_argument("--render-mode", choices=["reference", "edit"], default="reference")
    # real 渲染器:--use-default-model 读 DB 租户默认模型,或显式指定以下参数
    parser.add_argument(
        "--use-default-model", action="store_true",
        help="real 渲染器读系统已配置的租户默认模型(免填 endpoint/model/api-key)",
    )
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--provider", default="openai")
    parser.add_argument("--protocol", default="openai_images")
    parser.add_argument("--endpoint", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--size", default="1280x1280")
    args = parser.parse_args()

    fixtures = [load_fixture(p) for p in sorted(FIXTURES_DIR.glob("*.json"))]
    if args.tier == "smoke":
        fixtures = fixtures[:SMOKE_LIMIT]
        repeats = 1
    else:
        repeats = args.repeats
    if not fixtures:
        parser.error(f"no fixtures found in {FIXTURES_DIR}")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    if args.renderer == "real":
        renderer, model_snapshot = _build_real_renderer(args)
    else:
        renderer, model_snapshot = FakeRenderer(), {
            "protocol": "fake", "model": "fake", "params": {}, "unit_price": None,
        }

    result = run_eval_batch(
        fixtures, renderer, LocalDirStorage(out / "assets"),
        repeats=repeats, width=args.width, height=args.height,
        model_snapshot=model_snapshot, control_map_style=args.control_style,
        render_mode=args.render_mode,
    )

    run_meta = {
        "label": args.label,
        "tier": args.tier,
        "renderer": args.renderer,
        "control_style": args.control_style,
        "render_mode": args.render_mode,
        "git_commit": _git_commit(),
        "repeats": repeats,
        "fixtures": [f["alias"] for f in fixtures],
        "canvas": [args.width, args.height],
        "min_opening_width_frac": MIN_OPENING_WIDTH_FRAC,
        "model_snapshot": model_snapshot,
        "attempts": result.attempts,
    }
    (out / "run.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_csv(out / "scores-openings.csv", OPENING_SCORE_COLUMNS, result.opening_rows)
    _write_csv(out / "scores-scenes.csv", SCENE_SCORE_COLUMNS, result.scene_rows)

    close = getattr(renderer, "close", None)
    if callable(close):
        close()

    print(
        f"[eval] {args.label}: {len(result.attempts)} attempts, "
        f"{len(result.opening_rows)} opening rows, {len(result.scene_rows)} scene rows -> {out}"
    )


if __name__ == "__main__":
    main()
