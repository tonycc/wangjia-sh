"""编辑模型能力发现 spike(OPT1-11 / 方案 S3 前置）。

不写死型号:CLI 指定候选型号与凭据,对夹具逐项探测编辑模型行为,产物 + probe 清单
落本地供人工判定。探明后经 AiModelConfig 配置(model_id + parameters_json)接入,零代码变更。

    uv run python scripts/spike_edit_capability.py --out runs/edit-spike \\
        --protocol ali_multimodal --endpoint <url> --model <candidate-model-id> --api-key <key>

探测项:prompt_extend=true/false 忠实度对照、固定 seed 跑 3 次波动、时延记录。
多图顺序/限流/价格走手工步骤(见 docs/eval/edit-capability-spike.md)。
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import fixture_to_spatial_model, load_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"

EDIT_PROMPT = (
    "这张图是房间的结构参考图。请将其重绘为写实的室内设计效果图，"
    "严格保持墙体、门、窗的位置与房间结构不变。"
)


def _build_renderer(args, extra_parameters: dict):
    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    entity = AiModelConfig(
        id="edit-spike", tenant_id="spike", name="edit-spike", provider_preset=args.provider,
        protocol=args.protocol, endpoint_mode="base_url", endpoint=args.endpoint,
        model_id=args.model, api_key_ciphertext=secret_crypto.encrypt(args.api_key),
        parameters_json={"image_size": args.size, "extra_parameters": extra_parameters},
        is_default=True, verification_status="passed",
    )
    return build_ai_renderer_from_model(entity)


def main() -> None:
    parser = argparse.ArgumentParser(description="Edit-model capability discovery spike")
    parser.add_argument("--out", required=True)
    parser.add_argument("--provider", default="dashscope")
    parser.add_argument("--protocol", default="ali_multimodal")
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--size", default="1024*1024")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    from app.domains.rendering.semantic_map import render_room_semantic
    from app.integrations.ai_render.base import AiRenderRequest

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    probes: list[dict] = []

    # 探测组:prompt_extend 开/关 各一次,固定 seed 跑 3 次
    trials = [
        ("prompt_extend_on", {"prompt_extend": True, "seed": args.seed}),
        ("prompt_extend_off", {"prompt_extend": False, "seed": args.seed}),
        ("seed_repeat_1", {"seed": args.seed}),
        ("seed_repeat_2", {"seed": args.seed}),
        ("seed_repeat_3", {"seed": args.seed}),
    ]

    fixture = load_fixture(sorted(FIXTURES_DIR.glob("*.json"))[0])
    model = fixture_to_spatial_model(fixture)
    room = model.rooms[0]
    control = render_room_semantic(
        model, room.room_type or room.name, args.width, args.height, room_id=room.id
    )
    if control is None:
        parser.error("failed to render control image for first fixture")
    (out / "control.png").write_bytes(control)

    for label, extra in trials:
        renderer = _build_renderer(args, extra)
        started = time.perf_counter()
        try:
            result = renderer.render_scene(
                AiRenderRequest(
                    job_id="spike", scene_id=label, room_type=room.room_type,
                    style_code="modern_minimal", prompt=EDIT_PROMPT, control_image_bytes=control,
                )
            )
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if result.image_bytes:
                (out / f"{label}.png").write_bytes(result.image_bytes)
            probes.append({
                "label": label, "extra": extra, "elapsed_ms": elapsed_ms,
                "seed_echoed": result.seed, "usage": result.usage_json,
                "provider_request_id": result.provider_request_id,
            })
            print(f"[edit-spike] {label}: {elapsed_ms}ms seed={result.seed}")
        except Exception as error:  # noqa: BLE001 — spike 记录失败,不中断其余探测
            probes.append({"label": label, "extra": extra, "error": str(error)})
            print(f"[edit-spike] {label}: FAILED {error}")
        finally:
            close = getattr(renderer, "close", None)
            if callable(close):
                close()

    (out / "probes.json").write_text(
        json.dumps(probes, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[edit-spike] outputs in {out}; 人工按 docs/eval/edit-capability-spike.md 判定")


if __name__ == "__main__":
    main()
