"""色板理解 spike(OPT1-10 / 方案 S2 前置闸门)。

用语义渲染器对夹具出语义图 → 声明色板图例 → 调目标编辑模型 → 产物落本地供人工判定。
运行是切换默认 semantic 前的运营闸门(非合并阻塞项);止损标准见 docs/eval/semantic-spike.md。

    uv run python scripts/spike_semantic_palette.py --out runs/spike \\
        --protocol openai_images --endpoint <url> --model <id> --api-key <key> --size 1280x1280
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import fixture_to_spatial_model, load_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"

PALETTE_LEGEND = (
    "这是一张室内空间的语义分区图,颜色含义:浅棕=地面,浅灰=天花,中灰=墙面,"
    "蓝色=门,绿色=窗。请严格按此空间结构与门窗位置,重绘为写实的室内设计效果图,"
    "不要改变房间形状与门窗方位。"
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Semantic palette comprehension spike")
    parser.add_argument("--out", required=True)
    parser.add_argument("--provider", default="openai")
    parser.add_argument("--protocol", default="openai_images")
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--size", default="1280x1280")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    args = parser.parse_args()

    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig
    from app.domains.rendering.semantic_map import render_room_semantic
    from app.integrations.ai_render.base import AiRenderRequest
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    entity = AiModelConfig(
        id="spike", tenant_id="spike", name="spike", provider_preset=args.provider,
        protocol=args.protocol, endpoint_mode="base_url", endpoint=args.endpoint,
        model_id=args.model, api_key_ciphertext=secret_crypto.encrypt(args.api_key),
        parameters_json={"image_size": args.size}, is_default=True,
        verification_status="passed",
    )
    renderer = build_ai_renderer_from_model(entity)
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
