"""阶段 0 供应商能力 spike runner。

    uv run python scripts/run_spike.py --renderer fake --out runs/spike-dry
    uv run python scripts/run_spike.py --renderer real --api-key-env DASHSCOPE_API_KEY \
        --model wan2.7-image-pro --out runs/spike-wan27

流程:夹具 → solid/semantic 控制图 → 三图 AiRenderRequest → 调渲染器 →
输入图/输出图/run.json 落 --out(git-ignore)。真实调用前需把控制图传对象存储
换预签名 URL(见 --control-url-base 占位);fake 渲染器不消费 URL,用于框架自测。
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import fixture_to_spatial_model, load_fixture  # noqa: E402
from scripts.spike_lib import (  # noqa: E402
    SpikeControlStorage,
    build_control_maps,
    build_primary_prompt,
    run_case,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
DEFAULT_FIXTURE = "sample-convex-01.json"
ROOM_LABELS = {"living_room": "客厅", "master_bedroom": "主卧", "bedroom": "卧室"}


def _generate_control_images(fixture: dict, storage: SpikeControlStorage) -> dict[str, Path]:
    """用生产同款光栅器生成 solid(白模近似)/semantic 两图,落盘返回路径。"""
    from app.domains.rendering.semantic_map import render_room_semantic, render_room_solid

    model = fixture_to_spatial_model(fixture)
    room = fixture["rooms"][0]
    room_type = room.get("roomType", "living_room")
    size = 1024
    paths: dict[str, Path] = {}
    solid = render_room_solid(model, room_type, width=size, height=size)
    if solid:
        paths["whitebox"] = storage.put("whitebox.png", solid)
    semantic = render_room_semantic(model, room_type, width=size, height=size)
    if semantic:
        paths["semantic"] = storage.put("semantic.png", semantic)
    return paths


def _build_fake_renderer():
    from app.integrations.ai_render.base import AiRenderResult

    class _Fake:
        def render_scene(self, request):
            return AiRenderResult(
                image_url="fake://out.png",
                image_bytes=b"\x89PNG-fake",
                mime_type="image/png",
                width=1024,
                height=1024,
                provider_request_id="fake-req",
                usage_json={"image_count": 1},
                seed=request.extra_edit_parameters.get("seed"),
            )

    return _Fake()


def _build_real_renderer(args):
    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    api_key = os.environ.get(args.api_key_env, "")
    if not api_key:
        raise SystemExit(f"环境变量 {args.api_key_env} 未设置(供应商密钥)")
    entity = AiModelConfig(
        id="spike-model", tenant_id="spike", name="spike", provider_preset="wanxiang",
        protocol="ali_multimodal", endpoint_mode="base_url",
        endpoint="https://dashscope.aliyuncs.com",
        model_id=args.model, api_key_ciphertext=secret_crypto.encrypt(api_key),
        parameters_json={"image_size": args.image_size, "timeout_seconds": 300},
    )
    return build_ai_renderer_from_model(entity)


def main() -> int:
    parser = argparse.ArgumentParser(description="阶段 0 供应商能力 spike")
    parser.add_argument("--renderer", choices=["fake", "real"], default="fake")
    parser.add_argument("--fixture", default=DEFAULT_FIXTURE)
    parser.add_argument("--out", required=True)
    parser.add_argument("--api-key-env", default="DASHSCOPE_API_KEY")
    parser.add_argument("--model", default="wan2.7-image-pro")
    parser.add_argument("--image-size", default="2048*2048")
    parser.add_argument("--control-url-base", default="",
                        help="真实调用时控制图的公网 URL 前缀(对象存储预签名);空则仅落盘")
    parser.add_argument("--style-ref-url", default="",
                        help="风格参考图公网 URL;fake 模式可空")
    args = parser.parse_args()

    out_dir = Path(args.out)
    storage = SpikeControlStorage(out_dir)
    fixture = load_fixture(FIXTURES_DIR / args.fixture)
    room_type = fixture["rooms"][0].get("roomType", "living_room")
    room_label = ROOM_LABELS.get(room_type, room_type)

    control_paths = _generate_control_images(fixture, storage)

    # 控制图 URL:真实模式需公网预签名;fake 仅占位。
    urls = {
        role: f"{args.control_url_base.rstrip('/')}/{path.name}"
        for role, path in control_paths.items()
    }
    if args.style_ref_url:
        urls["style_ref"] = args.style_ref_url
    control_maps = build_control_maps(urls)

    from app.integrations.ai_render.base import AiRenderRequest

    renderer = _build_fake_renderer() if args.renderer == "fake" else _build_real_renderer(args)

    request = AiRenderRequest(
        job_id="spike-job", scene_id="spike-scene",
        room_type=room_type, style_code="modern_minimal",
        prompt=build_primary_prompt(room_label, "现代简约"),
        control_maps=control_maps,
    )

    started = time.perf_counter()
    result = run_case(renderer, "multi-image-primary", request, out_dir,
                      notes=[f"control_maps={len(control_maps)}", f"model={args.model}"])
    _ = started

    run_meta = {
        "renderer": args.renderer,
        "model": args.model,
        "fixture": args.fixture,
        "control_roles": [m.role for m in control_maps],
        "cases": [result.__dict__],
    }
    (out_dir / "run.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(result.__dict__, ensure_ascii=False, indent=2))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
