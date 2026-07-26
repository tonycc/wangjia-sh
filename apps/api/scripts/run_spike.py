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


def _upload_control_images(control_paths: dict[str, Path], style_ref_url: str) -> dict[str, str]:
    """真实模式:把控制图传对象存储,换预签名公网 URL(控制图给外部模型的标准链路)。"""
    from app.core.config import get_settings
    from app.core.storage import build_storage

    storage_backend = build_storage(get_settings())
    urls: dict[str, str] = {}
    for role, path in control_paths.items():
        object_path = f"_spike/{int(time.time())}/{path.name}"
        storage_backend.put_bytes(object_path, "image/png", path.read_bytes())
        urls[role] = storage_backend.signed_url(object_path, expires_seconds=3600)
    if style_ref_url:
        urls["style_ref"] = style_ref_url
    return urls


def _run_bbox_repair(renderer, out_dir: Path, args):
    """以主渲染输出为底图,bbox 定点把门改成白色推拉门,验证保护区域不漂移。

    bbox_list 与输入图一一对应:这里只传 1 张底图,故只 1 个框。
    坐标基于 2048×2048 输出,门大约在左墙 x[560,1030] y[600,1400]。
    """
    from app.integrations.ai_render.base import AiRenderControlMap, AiRenderRequest

    primary_png = out_dir / "multi-image-primary.png"
    if not primary_png.exists():
        return None
    from app.core.config import get_settings
    from app.core.storage import build_storage

    backend = build_storage(get_settings())
    object_path = f"_spike/{int(time.time())}/base-for-repair.png"
    backend.put_bytes(object_path, "image/png", primary_png.read_bytes())
    base_url = backend.signed_url(object_path, expires_seconds=3600)

    from app.domains.rendering.recovery_contracts import RepairRegionV1
    from app.domains.rendering.repair import build_typed_repair_request

    # 业务层构造类型化 repair 请求；适配器边界负责转为供应商三层 bbox_list。
    x1, y1, x2, y2 = 560, 600, 1030, 1400
    region = RepairRegionV1(
        target_object_id="spike-door",
        source="instance_expected",
        source_asset_content_hash="0" * 64,
        normalized_bbox=(x1 / 2048, y1 / 2048, x2 / 2048, y2 / 2048),
        pixel_bbox=(x1, y1, x2, y2),
        source_width=2048,
        source_height=2048,
        padding_policy_version="repair-padding-v1",
    )
    repair = build_typed_repair_request(
        source_asset_content_hash="0" * 64,
        region=region,
        object_name="木门",
        model_config_hash="0" * 64,
    )
    request = AiRenderRequest(
        job_id="spike-repair", scene_id="spike-repair",
        room_type="living_room", style_code="modern_minimal",
        prompt="把图1中框选区域的木门改成白色极简推拉门,其余部分保持完全不变。",
        control_maps=[
            AiRenderControlMap(
                name="base", url=base_url, content_type="image/png",
                size_bytes=0, role="base_image",
            )
        ],
        repair=repair,
    )
    bbox = [[x1, y1, x2, y2]]
    return run_case(renderer, "bbox-repair", request, out_dir,
                    notes=[f"bbox={bbox}", "目标:门→白色推拉门,保护区不漂移"])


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
                seed=None,
            )

    return _Fake()


def _build_real_renderer(args):
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    if args.use_default_model:
        from sqlalchemy import select

        from app.db.session import SessionLocal
        from app.domains.ai_models.models import AiModelConfig
        from app.integrations.ai_render.capabilities import get_capabilities

        session = SessionLocal()
        try:
            # 选租户下支持 edit 且匹配 --model 的模型(跳过 liblib 等无 edit 的默认)。
            candidates = session.scalars(
                select(AiModelConfig).where(AiModelConfig.tenant_id == args.tenant_id)
            ).all()
            entity = next(
                (
                    e for e in candidates
                    if e.model_id == args.model
                    and (caps := get_capabilities(e.protocol)) is not None
                    and caps.supports_edit
                    and e.api_key_ciphertext
                ),
                None,
            )
            if entity is None:
                raise SystemExit(
                    f"租户 {args.tenant_id} 无支持 edit 且 model_id={args.model} 的模型;"
                    f"现有: {[(e.model_id, e.protocol) for e in candidates]}"
                )
            return build_ai_renderer_from_model(entity)
        finally:
            session.close()

    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig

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
    parser.add_argument("--use-default-model", action="store_true",
                        help="从 DB 读租户默认模型(复用配置中心加密密钥),免 --api-key-env")
    parser.add_argument("--tenant-id", default="default")
    parser.add_argument("--model", default="wan2.7-image-pro")
    parser.add_argument("--image-size", default="2048*2048")
    parser.add_argument("--control-url-base", default="",
                        help="真实调用时控制图的公网 URL 前缀(对象存储预签名);空则仅落盘")
    parser.add_argument("--style-ref-url", default="",
                        help="风格参考图公网 URL;fake 模式可空")
    parser.add_argument("--bbox-case", action="store_true",
                        help="真实模式下追加 bbox 局部修复用例")
    args = parser.parse_args()

    out_dir = Path(args.out)
    storage = SpikeControlStorage(out_dir)
    fixture = load_fixture(FIXTURES_DIR / args.fixture)
    room_type = fixture["rooms"][0].get("roomType", "living_room")
    room_label = ROOM_LABELS.get(room_type, room_type)

    control_paths = _generate_control_images(fixture, storage)

    # 控制图 URL:真实模式需公网预签名(适配器只接受公网 https);fake 仅占位。
    if args.renderer == "real":
        urls = _upload_control_images(control_paths, args.style_ref_url)
    else:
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

    cases = [result]

    # bbox 局部修复用例:以主渲染输出为底图,给一个 bbox 定点修改,验证保护区域不漂移。
    if args.renderer == "real" and result.ok and args.bbox_case:
        repair = _run_bbox_repair(renderer, out_dir, args)
        if repair is not None:
            cases.append(repair)

    run_meta = {
        "renderer": args.renderer,
        "model": args.model,
        "fixture": args.fixture,
        "control_roles": [m.role for m in control_maps],
        "cases": [c.__dict__ for c in cases],
    }
    (out_dir / "run.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps([c.__dict__ for c in cases], ensure_ascii=False, indent=2))
    return 0 if all(c.ok for c in cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
