"""L4 托管硬约束能力 spike(OPT4-2,协议见 docs/eval/l4-hard-constraint-spike.md)。

对三个锚点场景(reference 模式已知失败点)以 LiblibAI ControlNet 出图,人工判定
"硬约束能否钳住方位"。不写死底模/控制模型:UUID 经 CLI 传入(平台模型库选定)。

    uv run python scripts/spike_l4_controlnet.py --out runs/l4-spike \\
        --access-key <AK> --secret-key <SK> \\
        --checkpoint <SDXL底模UUID> --control-model <lineart-ControlNet-UUID> \\
        [--lora <室内LoRA-UUID>] [--control-weights 0.8,1.0]

关键点:preprocessor=0(None)——控制图已是矢量级干净线稿,直喂不二次提边;
controlMode 默认 2(ControlNet 优先)——本 spike 目的是测硬约束上限。
sourceImage 默认 base64 data-uri;供应商若要求公网 URL,用 --url-map(alias:room_id→URL)。
"""

import argparse
import base64
import hashlib
import hmac
import json
import sys
import time
import uuid as uuid_lib
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import fixture_to_spatial_model, load_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
BASE_URL = "https://openapi.liblibai.cloud"
TEXT2IMG_URI = "/api/generate/webui/text2img"
STATUS_URI = "/api/generate/webui/status"
# 查模型版本信息(0 积分):路径存在两种流传写法,依次探测
MODEL_VERSION_URIS = ("/api/model/version/get", "/api/model/version")
# 旗舰/星流 ultra:平台内置控制(controlType=line/depth/pose),无需 ControlNet 模型 UUID。
# 第三方 ControlNet 在平台的上架状态不稳定(MistoLine 2026-07-07 实测不可用),
# ultra 内置控制不受此影响 → spike 首选路径。
ULTRA_URI = "/api/generate/webui/text2img/ultra"
DEFAULT_ULTRA_TEMPLATE = "5d7e67009b344550bc1aa6ccbfa1d7f4"
# 经典 1.5/XL 进阶模式模板(全参数,含 controlNet)
DEFAULT_TEMPLATE = "e10adc3949ba59abbe56e057f20f883e"
# 锚点场景:三臂 AB 的已知失败点(客厅正对门曾被画成窗 = 方位钳制试金石)
DEFAULT_SCENES = "cache-l-3r-01:22,cache-l-8r-02:342,cache-x-11r-05:107"
# 终态:5 成功 / 6 失败 / 10 过期
_TERMINAL_STATUS = {5, 6, 10}

_ROOM_LABELS = {
    "master_bedroom": "master bedroom",
    "bedroom": "bedroom",
    "living_room": "living room",
    "dining_room": "dining room",
    "kitchen": "kitchen",
    "bathroom": "bathroom",
}

PROMPT_TEMPLATE = (
    "photorealistic interior design render of a {label}, modern minimalist style, "
    "natural daylight, realistic materials and textures, high detail, empty room "
    "with clean finishes, no people, no text"
)
NEGATIVE_PROMPT = (
    "cartoon, anime, illustration, painting, sketch, lowres, blurry, deformed, "
    "extra doors, extra windows, text, watermark, people"
)


def sign_query(
    uri: str, secret_key: str, *, timestamp: str | None = None, nonce: str | None = None
) -> dict[str, str]:
    """LiblibAI AK/SK 签名:HMAC-SHA1(uri&timestamp&nonce) → urlsafe base64 去填充。"""
    ts = timestamp or str(int(time.time() * 1000))
    nc = nonce or uuid_lib.uuid4().hex
    content = "&".join((uri, ts, nc))
    digest = hmac.new(secret_key.encode(), content.encode(), hashlib.sha1).digest()
    signature = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return {"Signature": signature, "Timestamp": ts, "SignatureNonce": nc}


def signed_url(uri: str, access_key: str, secret_key: str) -> str:
    query = sign_query(uri, secret_key)
    return (
        f"{BASE_URL}{uri}?AccessKey={access_key}"
        f"&Signature={query['Signature']}&Timestamp={query['Timestamp']}"
        f"&SignatureNonce={query['SignatureNonce']}"
    )


def parse_scene_specs(text: str) -> list[tuple[str, str]]:
    """"alias:room_id,alias:room_id" → [(alias, room_id), ...]"""
    specs: list[tuple[str, str]] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        alias, _, room_id = part.partition(":")
        if not alias or not room_id:
            raise ValueError(f"scene spec 需为 alias:room_id 形式: {part!r}")
        specs.append((alias, room_id))
    return specs


def source_image_value(control_png: bytes, *, raw_b64: bool = False) -> str:
    encoded = base64.b64encode(control_png).decode("ascii")
    return encoded if raw_b64 else f"data:image/png;base64,{encoded}"


def build_payload(
    *,
    template_uuid: str,
    checkpoint: str,
    prompt: str,
    source_image: str,
    control_model: str,
    control_weight: float,
    width: int,
    height: int,
    seed: int,
    steps: int,
    cfg_scale: float,
    sampler: int,
    control_mode: int,
    preprocessor: int = 0,
    lora: str | None = None,
    lora_weight: float = 0.8,
    control_end_step: float = 1.0,
) -> dict[str, Any]:
    """进阶模式 text2img 请求体(字段名与 LiblibAI schema 对齐)。"""
    generate_params: dict[str, Any] = {
        "checkPointId": checkpoint,
        "prompt": prompt,
        "negativePrompt": NEGATIVE_PROMPT,
        "clipSkip": 2,
        "sampler": sampler,
        "steps": steps,
        "cfgScale": cfg_scale,
        "width": width,
        "height": height,
        "imgCount": 1,
        "randnSource": 0,
        "seed": seed,
        "restoreFaces": 0,
        "controlNet": [
            {
                "unitOrder": 0,
                "sourceImage": source_image,
                "width": width,
                "height": height,
                # None=0:控制图已是干净线稿,禁二次提边(spike 文档 2.0 节"必避的坑")
                "preprocessor": preprocessor,
                "model": control_model,
                "controlWeight": control_weight,
                "startingControlStep": 0.0,
                # <1.0 = 收尾阶段释放控制:对付"控制线被具象化"(spike 首轮失败模式)
                "endingControlStep": control_end_step,
                "pixelPerfect": 0,
                "controlMode": control_mode,
                "resizeMode": 0,
            }
        ],
    }
    if lora:
        generate_params["additionalNetwork"] = [{"modelId": lora, "weight": lora_weight}]
    return {"templateUuid": template_uuid, "generateParams": generate_params}


def build_ultra_payload(
    *,
    template_uuid: str,
    prompt: str,
    control_image: str,
    control_type: str,
    width: int,
    height: int,
) -> dict[str, Any]:
    """星流/旗舰 ultra 简参模式:内置控制,仅 controlType + controlImage(无强度旋钮)。"""
    return {
        "templateUuid": template_uuid,
        "generateParams": {
            "prompt": prompt,
            "imageSize": {"width": width, "height": height},
            "imgCount": 1,
            "controlnet": {"controlType": control_type, "controlImage": control_image},
        },
    }


def room_prompt(room_type: str | None, room_name: str | None) -> str:
    label = _ROOM_LABELS.get((room_type or "").strip().lower())
    if label is None:
        label = (room_name or room_type or "room").strip() or "room"
    return PROMPT_TEMPLATE.format(label=label)


_SIDE_PHRASES = {
    "left": "on the left wall",
    "front": "on the wall straight ahead",
    "right": "on the right wall",
}


def scene_prompt(model: Any, room: Any, width: int, height: int) -> str:
    """房间基础 prompt + 可见开口摘要(对齐生产 prompt 工厂的图文一致设计)。

    ②′ 轮发现:消隐控制图钳制变松(客厅正对门丢失)。生产链路 prompt 本就注入
    "仅当前机位可见开口"摘要,spike 之前是素 prompt,不代表生产形态——补齐。
    """
    from scripts.eval_lib import visible_openings

    base = room_prompt(room.room_type, room.name)
    visible = visible_openings(model, room, width, height)
    if not visible:
        return base
    phrases = []
    for vo in visible:
        kind = "window" if vo.kind == "window" else "doorway"
        phrases.append(f"a {kind} {_SIDE_PHRASES.get(vo.orientation, '')}".strip())
    return (
        f"{base}. The view contains exactly {len(visible)} wall openings: "
        f"{'; '.join(phrases)}. Every opening marked by the reference lines must "
        "appear at its exact position; do not add or remove any door or window"
    )


def _target_room(alias: str, room_id: str):
    fixture = load_fixture(FIXTURES_DIR / f"{alias}.json")
    model = fixture_to_spatial_model(fixture)
    room = next((r for r in model.rooms if str(r.id) == str(room_id)), None)
    if room is None:
        raise SystemExit(f"{alias} 中找不到 room_id={room_id}")
    return model, room


def render_control(alias: str, room_id: str, width: int, height: int) -> tuple[bytes, str]:
    """锚点场景 lineart 控制图(与三臂 AB 同代码路径);返回 (png, prompt)。"""
    from app.domains.rendering.perspective import render_room_wireframe

    model, room = _target_room(alias, room_id)
    png = render_room_wireframe(
        model, room.room_type or room.name, width, height, room_id=room.id
    )
    if png is None:
        raise SystemExit(f"{alias}:{room_id} 控制图渲染失败")
    return png, scene_prompt(model, room, width, height)


def render_control_clean(alias: str, room_id: str, width: int, height: int) -> tuple[bytes, str]:
    """消隐净化线框:外壳白面占 z-buffer 只留 z-test 描边(隐藏线剔除),开口框单独
    内插到内壁面、带门窗级深度偏置强制可见,最后描边加粗。

    spike 首轮失败模式 = 控制线具象化(金框/黑线雕塑),元凶主要是生产线框图里被墙
    挡住的隐藏线。注意不能直接把语义图调色板涂白:门窗面片会压制描边、开口原始线段
    又在墙中心线之后,开口矩形会消失(首版自检翻车)。故:①外壳(地/顶/墙,不含门窗片)
    白面消隐;②房间边 z-test 描边;③开口矩形用 _opening_inset 内插 + 偏置画线。
    spike 专用,量产化留给 OPT4-3。
    """
    from app.domains.rendering import semantic_map as sm
    from app.domains.rendering.control_maps import RasterCanvas
    from app.domains.rendering.perspective import camera_basis, camera_for_room
    from app.domains.rendering.room_openings import openings_for_room

    model, room = _target_room(alias, room_id)
    room_type = room.room_type or room.name
    ceiling_height = 2.8
    camera = camera_for_room(room, width, height, eye_height=1.5)
    basis = camera_basis(camera)
    canvas = RasterCanvas(width, height, (255, 255, 255))
    zbuffer = [0.0] * (width * height)

    # ① 外壳白面占 z-buffer(过滤门窗片:它们只会压制描边,开口框走 ③)
    for tri, _color, is_opening in sm._assemble_faces(model, room, ceiling_height):
        if is_opening:
            continue
        sm._raster_triangle(canvas, zbuffer, tri, (255, 255, 255), camera, basis, width, height)

    # ② 房间边 z-test 描边 = 消隐线(复用产线 _draw_zline/_EDGE_DEPTH_BIAS,OPT4-3 后单一权威)
    from app.domains.rendering.perspective import build_room_edges

    for start, end in build_room_edges(model, room_type, ceiling_height, room_id=room.id):
        sm._draw_zline(
            canvas, zbuffer, start, end, camera, basis, width, height,
            bias=sm._EDGE_DEPTH_BIAS,
        )

    # ③ 开口矩形:内插至内壁面(墙中心线在墙后,直画会被 ① 剔除),偏置稳赢墙面
    polygon = room.polygon
    n = len(polygon)
    centroid = (
        sum(p.x for p in polygon) / n / 1000,
        sum(p.y for p in polygon) / n / 1000,
    )
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        low, high = sm._opening_height_range(opening.kind, ceiling_height)
        offset = sm._opening_inset(a, b, centroid)
        corners = [
            sm._to_world(a, low, offset), sm._to_world(b, low, offset),
            sm._to_world(b, high, offset), sm._to_world(a, high, offset),
        ]
        for i in range(4):
            sm._draw_zline(
                canvas, zbuffer, corners[i], corners[(i + 1) % 4],
                camera, basis, width, height, bias=sm._OPENING_DEPTH_BIAS,
            )

    sm._dilate_black(canvas, radius=1)
    return canvas.to_png(), scene_prompt(model, room, width, height)


def _post_json(client: Any, url: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = client.post(url, json=payload)
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}: {response.text[:300]}")
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError("响应不是 JSON 对象")
    if data.get("code") != 0:
        raise RuntimeError(f"API code={data.get('code')} msg={data.get('msg')}")
    return data.get("data") or {}


def query_model_version(client: Any, args: argparse.Namespace, version_uuid: str) -> dict[str, Any]:
    """按 versionUuid 查模型版本信息(名称/baseAlgo/商用授权),不消耗积分。"""
    last: Exception | None = None
    for uri in MODEL_VERSION_URIS:
        try:
            return _post_json(
                client,
                signed_url(uri, args.access_key, args.secret_key),
                {"versionUuid": version_uuid},
            )
        except Exception as error:  # noqa: BLE001 — 路径探测,记录后试下一个
            last = error
    raise RuntimeError(f"查询模型版本失败({version_uuid}): {last}")


def verify_uuids(client: Any, args: argparse.Namespace) -> None:
    """--verify-only:逐个核验 UUID(底模/LoRA 可查;ControlNet 模型若不在此接口范围,
    以首次提交的报错为准)。"""
    targets = [
        ("checkpoint", args.checkpoint),
        ("control-model", args.control_model),
        ("lora", args.lora),
    ]
    for label, version_uuid in targets:
        if not version_uuid:
            continue
        try:
            data = query_model_version(client, args, version_uuid)
            print(f"[l4-spike] {label} {version_uuid}: "
                  f"{json.dumps(data, ensure_ascii=False)}")
        except RuntimeError as error:
            print(f"[l4-spike] {label} {version_uuid}: 查询失败 — {error}")


def submit(client: Any, args: argparse.Namespace, payload: dict[str, Any]) -> str:
    uri = ULTRA_URI if getattr(args, "api", "webui") == "ultra" else TEXT2IMG_URI
    retries = int(getattr(args, "retries", 3))
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            data = _post_json(
                client, signed_url(uri, args.access_key, args.secret_key), payload
            )
            generate_uuid = data.get("generateUuid")
            if not generate_uuid:
                raise RuntimeError(f"提交未返回 generateUuid: {data}")
            return str(generate_uuid)
        except RuntimeError as error:
            # 试用配额 QPS 低,429 退避重跑;参数类错误(code=100000 等)立即抛出
            if "429" not in str(error) or attempt >= retries:
                raise
            last = error
            time.sleep(10.0 * (2**attempt))
    raise last  # pragma: no cover — 防御性,循环内必 return/raise


def poll(client: Any, args: argparse.Namespace, generate_uuid: str) -> dict[str, Any]:
    deadline = time.monotonic() + args.timeout
    while True:
        data = _post_json(
            client,
            signed_url(STATUS_URI, args.access_key, args.secret_key),
            {"generateUuid": generate_uuid},
        )
        status = int(data.get("generateStatus") or 0)
        if status in _TERMINAL_STATUS:
            return data
        if time.monotonic() > deadline:
            raise RuntimeError(f"轮询超时({args.timeout}s),末态 status={status}")
        time.sleep(args.poll_interval)


def download_image(client: Any, url: str) -> bytes:
    response = client.get(url)
    if response.status_code != 200:
        raise RuntimeError(f"下载失败 HTTP {response.status_code}")
    return response.content


def control_filename(args: argparse.Namespace, alias: str, room_id: str) -> str:
    style = getattr(args, "control_style", "lineart")
    suffix = "" if style == "lineart" else f"-{style}"
    furniture = getattr(args, "furniture_style", "none")
    if furniture != "none":
        suffix += f"-{furniture}"
    return f"{alias}-r{room_id}-control{suffix}.png"


def url_map_key(args: argparse.Namespace, alias: str, room_id: str) -> str:
    """url-map 键。带 furniture-style 变体,使一个 map 同时装多档控制图 URL
    (同 alias:room_id 的 footprint/wireframe/filled 是不同图,不能共用一个 URL)。"""
    key = f"{alias}:{room_id}"
    furniture = getattr(args, "furniture_style", "none")
    if furniture != "none":
        key = f"{key}:{furniture}"
    return key


def render_scene_control(
    args: argparse.Namespace, alias: str, room_id: str
) -> tuple[bytes, str]:
    style = getattr(args, "control_style", "lineart")
    if style == "clean":
        return render_control_clean(alias, room_id, args.width, args.height)
    if style == "solid":
        # solid 已产线化(OPT4-3 T1):调产线实现,spike 与生产共用同一权威版本
        from app.domains.rendering.semantic_map import render_room_solid

        model, room = _target_room(alias, room_id)
        # LI-4 硬约束 spike:furniture-style 非 none 则求解布局 + 叠加家具体块钉住摆位
        furniture_style = getattr(args, "furniture_style", "none")
        furniture_layout = None
        if furniture_style != "none":
            from app.domains.rendering.furniture_layout import solve_room_layout

            furniture_layout = solve_room_layout(
                room, "spike",
                room_label=room.room_type or room.name,
                openings=model.openings,
            )
        png = render_room_solid(
            model, room.room_type or room.name, args.width, args.height, room_id=room.id,
            furniture_layout=furniture_layout, furniture_style=furniture_style,
        )
        if png is None:
            raise SystemExit(f"{alias}:{room_id} solid 控制图渲染失败")
        return png, scene_prompt(model, room, args.width, args.height)
    return render_control(alias, room_id, args.width, args.height)


def run_scene(
    client: Any,
    args: argparse.Namespace,
    out: Path,
    alias: str,
    room_id: str,
    weight: float,
    url_map: dict[str, str],
) -> dict[str, Any]:
    key = url_map_key(args, alias, room_id)
    furniture = getattr(args, "furniture_style", "none")
    variant = "" if furniture == "none" else f"-{furniture}"
    label = f"{alias}-r{room_id}-w{weight}{variant}"
    control_png, prompt = render_scene_control(args, alias, room_id)
    (out / control_filename(args, alias, room_id)).write_bytes(control_png)
    if key in url_map:
        source_image = url_map[key]
    else:
        source_image = source_image_value(control_png, raw_b64=args.b64_raw)
    if args.api == "ultra":
        payload = build_ultra_payload(
            template_uuid=args.ultra_template,
            prompt=prompt,
            control_image=source_image,
            control_type=args.control_type,
            width=args.width,
            height=args.height,
        )
    else:
        payload = build_payload(
            template_uuid=args.template,
            checkpoint=args.checkpoint,
            prompt=prompt,
            source_image=source_image,
            control_model=args.control_model,
            control_weight=weight,
            width=args.width,
            height=args.height,
            seed=args.seed,
            steps=args.steps,
            cfg_scale=args.cfg,
            sampler=args.sampler,
            control_mode=args.control_mode,
            preprocessor=args.preprocessor,
            lora=args.lora or None,
            lora_weight=args.lora_weight,
            control_end_step=args.control_end_step,
        )
    started = time.perf_counter()
    generate_uuid = submit(client, args, payload)
    data = poll(client, args, generate_uuid)
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    probe: dict[str, Any] = {
        "label": label, "scene": key, "control_weight": weight,
        "generate_uuid": generate_uuid, "elapsed_ms": elapsed_ms,
        "generate_status": data.get("generateStatus"),
        "generate_msg": data.get("generateMsg"),
        "points_cost": data.get("pointsCost"),
        "account_balance": data.get("accountBalance"),
        "images": [],
    }
    for index, image in enumerate(data.get("images") or []):
        image_url = image.get("imageUrl") if isinstance(image, dict) else None
        if not image_url:
            continue
        path = out / f"{label}-{index}.png"
        path.write_bytes(download_image(client, image_url))
        probe["images"].append({
            "path": str(path), "seed": image.get("seed"),
            "audit_status": image.get("auditStatus"),
        })
    return probe


def _resolve_liblib_credentials(tenant_id: str, name: str | None) -> tuple[str, str]:
    """从管理端配置的 liblib_ultra 模型读 AK/SK(密文自动解密),凭据不落命令行。

    复用 run_l4_ab 的选择逻辑(协议 + 可选 name + is_default 消歧),但只取明文凭据
    做 spike 自签名(不构造 renderer)。"""
    from sqlalchemy import select

    from app.core import secret_crypto
    from app.db.session import SessionLocal
    from app.domains.ai_models.models import AiModelConfig
    from app.integrations.ai_render.liblib_ultra import split_credentials

    session = SessionLocal()
    try:
        stmt = select(AiModelConfig).where(
            AiModelConfig.protocol == "liblib_ultra",
            AiModelConfig.tenant_id == tenant_id,
        )
        if name:
            stmt = stmt.where(AiModelConfig.name == name)
        entities = list(session.scalars(stmt).all())
        if not entities:
            raise SystemExit(
                f"未找到 liblib_ultra 模型(tenant={tenant_id})——先在管理端配置"
            )
        if len(entities) > 1:
            defaults = [entity for entity in entities if entity.is_default]
            if len(defaults) == 1:
                entities = defaults
            else:
                names = "、".join(entity.name for entity in entities)
                raise SystemExit(
                    f"有多个 liblib_ultra 模型({names}),用 --liblib-ultra-name 指定"
                )
        plaintext = secret_crypto.decrypt(entities[0].api_key_ciphertext)
        return split_credentials(plaintext)
    finally:
        session.close()


def main() -> None:
    from app.core.tenancy import DEFAULT_TENANT_ID

    parser = argparse.ArgumentParser(description="L4 hosted ControlNet capability spike")
    parser.add_argument("--out", default="runs/l4-spike")
    parser.add_argument("--access-key", default="",
                        help="LiblibAI AccessKey(或用 --use-default-model 从 DB 读)")
    parser.add_argument("--secret-key", default="",
                        help="LiblibAI SecretKey(或用 --use-default-model 从 DB 读)")
    parser.add_argument("--use-default-model", action="store_true",
                        help="从管理端配置的 liblib_ultra 模型自动读 AK/SK,凭据不上命令行")
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--liblib-ultra-name", default=None,
                        help="多个 liblib_ultra 模型时按名称消歧")
    parser.add_argument("--verify-only", action="store_true",
                        help="只核验 UUID(0 积分,查模型版本信息后退出)")
    parser.add_argument("--api", choices=["ultra", "webui"], default="ultra",
                        help="ultra=星流内置控制(免UUID,spike 首选);webui=进阶模式(可调强度)")
    parser.add_argument("--control-type", default="line",
                        help="ultra 内置控制类型(line=线稿轮廓/depth/pose)")
    parser.add_argument("--control-style", choices=["lineart", "clean", "solid"],
                        default="lineart",
                        help="控制图风格:lineart=生产线框(全边线);clean=消隐净化;"
                             "solid=消隐+门实心黑矩形(开口信号加权)")
    parser.add_argument("--furniture-style",
                        choices=["none", "footprint", "wireframe", "filled"],
                        default="none",
                        help="LI-4 硬约束 spike(仅 --control-style solid 生效):家具体块进控制图"
                             "钉住摆位。none=不画(OPT4-2 定稿);footprint=地面占位框(最轻);"
                             "wireframe=3D 盒线框(中);filled=盒面灰填充(强)")
    parser.add_argument("--controls-only", action="store_true",
                        help="只渲染控制图后退出(供上图床;不调 API 不耗积分)")
    parser.add_argument("--ultra-template", default=DEFAULT_ULTRA_TEMPLATE)
    parser.add_argument("--checkpoint", default="", help="webui:SDXL 写实底模 UUID")
    parser.add_argument("--control-model", default="", help="webui:ControlNet 模型 UUID")
    parser.add_argument("--lora", default="", help="室内 LoRA UUID(可选)")
    parser.add_argument("--lora-weight", type=float, default=0.8)
    parser.add_argument("--template", default=DEFAULT_TEMPLATE)
    parser.add_argument("--scenes", default=DEFAULT_SCENES, help="alias:room_id 逗号分隔")
    parser.add_argument("--control-weights", default="0.8,1.0", help="强度档位,逗号分隔")
    parser.add_argument("--control-mode", type=int, default=2,
                        help="0 均衡/1 prompt 优先/2 ControlNet 优先(默认,测上限)")
    parser.add_argument("--preprocessor", type=int, default=0, help="0=None 直喂线稿(默认)")
    parser.add_argument("--control-end-step", type=float, default=1.0,
                        help="webui:控制释放点(<1.0 抑制控制线具象化,建议 0.8)")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--steps", type=int, default=30)
    parser.add_argument("--cfg", type=float, default=7.0)
    parser.add_argument("--sampler", type=int, default=15, help="15=DPM++ 2M Karras")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--poll-interval", type=float, default=5.0)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--sleep", type=float, default=6.0, help="每次提交前 pace 秒(防 429)")
    parser.add_argument("--retries", type=int, default=3, help="429 退避重试次数")
    parser.add_argument("--b64-raw", action="store_true",
                        help="sourceImage 用裸 base64(默认 data-uri)")
    parser.add_argument("--url-map", default="",
                        help="JSON 文件:{alias:room_id → 公网URL},供应商拒收 base64 时用")
    args = parser.parse_args()

    # 控制图不调 API,无需凭据;实跑(verify/出图)时从 DB 读或命令行取 AK/SK
    if not args.controls_only:
        if args.use_default_model:
            args.access_key, args.secret_key = _resolve_liblib_credentials(
                args.tenant_id, args.liblib_ultra_name
            )
        elif not (args.access_key and args.secret_key):
            parser.error(
                "实跑需凭据:--use-default-model(从管理端 liblib_ultra 模型读)"
                " 或 --access-key/--secret-key;仅出控制图用 --controls-only"
            )

    import httpx

    # trust_env=False:不走 HTTPS_PROXY 等环境代理——国内 API 经代理出口会被 TLS 掐断
    # (2026-07-07 实测:Clash 127.0.0.1:7897 下三场景全 SSL EOF,直连正常)
    if args.verify_only:
        client = httpx.Client(timeout=30.0, trust_env=False)
        try:
            verify_uuids(client, args)
        finally:
            client.close()
        return
    if args.controls_only:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        template: dict[str, str] = {}
        for alias, room_id in parse_scene_specs(args.scenes):
            png, _ = render_scene_control(args, alias, room_id)
            name = control_filename(args, alias, room_id)
            (out / name).write_bytes(png)
            key = url_map_key(args, alias, room_id)
            template[key] = ""
            print(f"[l4-spike] 控制图 -> {out / name}  (url-map 键: {key})")
        # 合并:多次 --controls-only(不同 --furniture-style)累积键到同一模板,
        # 匹配"for fs in ... do"的分档跑法,不互相覆盖
        tmpl = out / "url-map.template.json"
        merged: dict[str, str] = {}
        if tmpl.exists():
            merged = json.loads(tmpl.read_text(encoding="utf-8"))
        merged.update(template)
        tmpl.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"[l4-spike] url-map 模板 -> {tmpl}")
        print("[l4-spike] 上图床后把每个键的值填成公网直链,另存为 url-map.json 再实跑")
        return
    if args.api == "webui" and not (args.checkpoint and args.control_model):
        parser.error("webui 模式需 --checkpoint 与 --control-model(或先用 --verify-only)")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    url_map: dict[str, str] = {}
    if args.url_map:
        url_map_path = Path(args.url_map)
        if not url_map_path.exists():
            raise SystemExit(
                f"url-map 文件不存在: {args.url_map}。先用 --controls-only 出图(会生成"
                " url-map.template.json),上图床把每个键填成公网直链、另存为该文件再实跑"
            )
        raw_map = json.loads(url_map_path.read_text(encoding="utf-8"))
        url_map = {key: str(value).strip() for key, value in raw_map.items()}

    scenes = parse_scene_specs(args.scenes)
    if args.api == "ultra":
        weights = [1.0]  # ultra 无强度旋钮,每场景一发;强度对照走 webui 模式
    else:
        weights = [float(w) for w in args.control_weights.split(",") if w.strip()]
    probes: list[dict[str, Any]] = []
    client = httpx.Client(timeout=60.0, trust_env=False)
    try:
        for alias, room_id in scenes:
            for weight in weights:
                label = f"{alias}:{room_id} w={weight}"
                if args.sleep > 0:
                    time.sleep(args.sleep)
                try:
                    probe = run_scene(client, args, out, alias, room_id, weight, url_map)
                    status = probe["generate_status"]
                    cost = probe.get("points_cost")
                    print(f"[l4-spike] {label}: status={status} "
                          f"{probe['elapsed_ms']}ms pointsCost={cost}")
                except Exception as error:  # noqa: BLE001 — spike 记录失败,不中断其余探测
                    probes.append({"scene": f"{alias}:{room_id}",
                                   "control_weight": weight, "error": str(error)})
                    print(f"[l4-spike] {label}: FAILED {error}")
                else:
                    probes.append(probe)

    finally:
        client.close()

    snapshot = {k: v for k, v in vars(args).items() if k not in {"access_key", "secret_key"}}
    (out / "probes.json").write_text(
        json.dumps({"args": snapshot, "probes": probes}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[l4-spike] outputs in {out}")
    print("[l4-spike] 判定(docs/eval/l4-hard-constraint-spike.md §三):"
          "客厅(cache-l-8r-02:342)正对门必须是门;5开口召回≥4/5 且方位全对;"
          "记录高低强度档的美观度差异。")


if __name__ == "__main__":
    main()
