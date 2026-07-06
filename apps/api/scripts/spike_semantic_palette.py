"""色板理解 spike(OPT1-10 / 方案 S2 前置闸门)。

用语义渲染器对夹具出语义图 → 声明色板图例 → 调目标编辑模型 → 产物落本地供人工判定。
运行是切换默认 semantic 前的运营闸门(非合并阻塞项);止损标准见 docs/eval/semantic-spike.md。

    # 用系统已配置的租户默认模型(免重敲凭据,与 worker 同一条链)
    uv run python scripts/spike_semantic_palette.py --out runs/spike --use-default-model

    # 或显式指定候选模型
    uv run python scripts/spike_semantic_palette.py --out runs/spike \\
        --protocol openai_images --endpoint <url> --model <id> --api-key <key> --size 1280x1280
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_LEGEND  # noqa: E402
from scripts.eval_lib import fixture_to_spatial_model, load_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"

# 与生产 prompt 同源的色板图例 + spike 的重绘指令(生产由 prompt.py 注入,spike 直调渲染器)
PALETTE_LEGEND = (
    SEMANTIC_PALETTE_LEGEND
    + "请将其重绘为写实的室内设计效果图，不要改变房间形状与门窗方位。"
)


def _build_renderer(args: argparse.Namespace):
    """按 --use-default-model 读 DB 租户默认模型,否则从 CLI 构造。返回适配器。"""
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    if args.use_default_model:
        from app.db.session import SessionLocal
        from app.domains.ai_models.errors import AiModelNotFoundError
        from app.domains.ai_models.service import AiModelService

        session = SessionLocal()
        try:
            entity = AiModelService(session).get_default_entity(tenant_id=args.tenant_id)
            return build_ai_renderer_from_model(entity)  # session 未关时读实体属性
        except AiModelNotFoundError:
            raise SystemExit(
                f"租户 {args.tenant_id} 未配置默认 AI 模型;去掉 --use-default-model 显式指定"
            ) from None
        finally:
            session.close()

    if not (args.endpoint and args.model and args.api_key):
        raise SystemExit("需 --endpoint/--model/--api-key,或改用 --use-default-model")
    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig

    entity = AiModelConfig(
        id="spike", tenant_id="spike", name="spike", provider_preset=args.provider,
        protocol=args.protocol, endpoint_mode="base_url", endpoint=args.endpoint,
        model_id=args.model, api_key_ciphertext=secret_crypto.encrypt(args.api_key),
        parameters_json={"image_size": args.size}, is_default=True,
        verification_status="passed",
    )
    return build_ai_renderer_from_model(entity)


def main() -> None:
    from app.core.tenancy import DEFAULT_TENANT_ID

    parser = argparse.ArgumentParser(description="Semantic palette comprehension spike")
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--use-default-model", action="store_true",
        help="读系统已配置的租户默认模型(免填 endpoint/model/api-key)",
    )
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--provider", default="openai")
    parser.add_argument("--protocol", default="openai_images")
    parser.add_argument("--endpoint")
    parser.add_argument("--model")
    parser.add_argument("--api-key")
    parser.add_argument("--size", default="1280x1280")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    args = parser.parse_args()

    from app.domains.rendering.semantic_map import render_room_semantic
    from app.integrations.ai_render.base import AiRenderRequest

    renderer = _build_renderer(args)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    try:
        for fixture_path in sorted(FIXTURES_DIR.glob("*.json")):
            fixture = load_fixture(fixture_path)
            model = fixture_to_spatial_model(fixture)
            for room in model.rooms:
                semantic_png = render_room_semantic(
                    model, room.room_type or room.name, args.width, args.height,
                    room_id=room.id,
                )
                if semantic_png is None:
                    continue
                stem = f"{fixture['alias']}-{room.id}"
                (out / f"{stem}-semantic.png").write_bytes(semantic_png)
                result = renderer.render_scene(
                    AiRenderRequest(
                        job_id="spike", scene_id=stem, room_type=room.room_type,
                        style_code="modern_minimal", prompt=PALETTE_LEGEND,
                        control_image_bytes=semantic_png,
                    )
                )
                if result.image_bytes:
                    (out / f"{stem}-rendered.png").write_bytes(result.image_bytes)
                print(f"[spike] {stem} -> semantic + rendered")
    finally:
        close = getattr(renderer, "close", None)
        if callable(close):
            close()

    print(f"[spike] outputs in {out}; 人工按 docs/eval/semantic-spike.md 判定色板是否被理解")


if __name__ == "__main__":
    main()
