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
    RetryingRenderer,
    load_fixture,
    run_eval_batch,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
CORPUS_FIXTURES_DIR = FIXTURES_DIR / "generated"
SMOKE_LIMIT = 2


def fixture_directory(*, tier: str, override: Path | None = None) -> Path:
    """返回本次跑批的 fixture 目录。

    full 必须默认跑 B1 冻结的 generated corpus；顶层夹具仅保留给快速 smoke
    与手工调试。调用方可用 --fixtures-dir 显式指定别的已审核语料集。
    """
    if override is not None:
        return override
    return CORPUS_FIXTURES_DIR if tier == "full" else FIXTURES_DIR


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
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="覆盖默认夹具目录；full 默认使用 eval/fixtures/generated",
    )
    parser.add_argument("--renderer", choices=["fake", "real"], default="fake")
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--control-style", choices=["lineart", "semantic"], default="lineart")
    parser.add_argument("--render-mode", choices=["reference", "edit"], default="reference")
    # 真实跑批节流(避供应商 RPM/配额;全量 234 次调用曾因此大面积失败)
    parser.add_argument("--sleep", type=float, default=0.0, help="每次真实调用前 pace 秒")
    parser.add_argument("--retries", type=int, default=3, help="真实调用失败指数退避重试次数")
    # real 渲染器:--use-default-model 读 DB 租户默认模型,或显式指定以下参数
    parser.add_argument(
        "--use-default-model", action="store_true",
        help="real 渲染器读系统已配置的租户默认模型(免填 endpoint/model/api-key)",
    )
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--provider", default="wanxiang")
    parser.add_argument("--protocol", default="ali_multimodal")
    parser.add_argument("--endpoint", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--size", default="1280x1280")
    args = parser.parse_args()

    fixtures_dir = fixture_directory(tier=args.tier, override=args.fixtures_dir)
    fixtures = [load_fixture(p) for p in sorted(fixtures_dir.glob("*.json"))]
    if args.tier == "smoke":
        fixtures = fixtures[:SMOKE_LIMIT]
        repeats = 1
    else:
        repeats = args.repeats
    if not fixtures:
        parser.error(f"no fixtures found in {fixtures_dir}")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    if args.renderer == "real":
        renderer, model_snapshot = _build_real_renderer(args)
        renderer = RetryingRenderer(renderer, retries=args.retries, pace_s=args.sleep)
        # 真实跑批:多图 control_maps 需要可下载的公网 URL,必须用真实对象存储(COS);
        # LocalDirStorage 无法提供签名 URL,会让 control_maps 无法投递(审核 P1)。
        from app.core.config import get_settings
        from app.core.storage import build_storage

        storage = build_storage(get_settings())
    else:
        renderer, model_snapshot = FakeRenderer(), {
            "protocol": "fake", "model": "fake", "params": {}, "unit_price": None,
        }
        storage = LocalDirStorage(out / "assets")

    result = run_eval_batch(
        fixtures, renderer, storage,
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
        "pace_s": args.sleep,
        "retries": args.retries,
        "model_snapshot": model_snapshot,
        "attempts": result.attempts,
        "scene_failures": result.scene_failures,
    }
    (out / "run.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_csv(out / "scores-openings.csv", OPENING_SCORE_COLUMNS, result.opening_rows)
    _write_csv(out / "scores-scenes.csv", SCENE_SCORE_COLUMNS, result.scene_rows)

    close = getattr(renderer, "close", None)
    if callable(close):
        close()

    from collections import Counter

    statuses = Counter(a["status"] for a in result.attempts)
    print(
        f"[eval] {args.label}: attempts={dict(statuses)}, "
        f"{len(result.opening_rows)} opening rows -> {out}"
    )
    if result.scene_failures:
        sample = result.scene_failures[0].get("failure_reason")
        print(f"[eval] ⚠ {len(result.scene_failures)} scene(s) FAILED — 例: {sample}")


if __name__ == "__main__":
    main()
