"""OPT4-4 两臂 AB:单模型(A) vs 双模型串联(B),人工对比决策配方。

A 臂 = liblib ultra + solid 控制图(OPT4-3 定稿单模型)。
B 臂 = A 的产出图 → wan2.7 edit 低强度精修(补家具/材质/门扇),验"结构保住 + 美观增益"。
B 是 A 的精修版(同一 liblib 底图),故每场景一次 liblib + 一次 wan,A/B 直接对照。

**key 全从管理端配置的模型读**(按协议查 DB + build_ai_renderer_from_model 自动解密),
命令行不传 key。liblib 需控制图公网 URL:先 --controls-only 出 solid 图 → 上图床 →
写 url-map → 实跑。wan edit 那跳用 A 图 base64,不需图床。

    # 1. 出 solid 控制图(0 调用)
    uv run python scripts/run_l4_ab.py --controls-only --out runs/l4-ab
    # 2. 上图床,写 runs/l4-ab/url-map.json(键 alias:room_id)
    # 3. 跑两臂(key 自动从 DB 读)
    uv run python scripts/run_l4_ab.py --out runs/l4-ab --url-map runs/l4-ab/url-map.json
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import fixture_to_spatial_model, load_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "eval" / "fixtures"
DEFAULT_SCENES = "cache-l-3r-01:22,cache-l-8r-02:342,cache-x-11r-05:107"

# A 臂风格(现代简约);OPT4-4 用带家具正式 prompt——对比 spike 刻意的 empty room
STYLE_CONFIG = {
    "style_keywords": ["现代简约", "极简", "留白"],
    "material_keywords": ["原木", "浅色乳胶漆", "哑光金属"],
    "lighting": "自然采光为主,暖白灯光辅助",
}
# B 臂精修 prompt(wan2.7 edit):强调保持结构 + 补家具软装
REFINE_PROMPT = (
    "这是一张室内空间效果图。请在严格保持墙体、门、窗的位置与房间结构布局完全不变的前提下，"
    "为空间补充符合现代简约风格的家具与软装（沙发、桌椅、灯具、地毯、绿植等），"
    "丰富材质质感与光影层次，使画面更真实、精致、有居住感。不要移动、增加或删减任何门窗。"
)
REFINE_NEGATIVE = "改变门窗位置、增减门窗、结构错乱、变形、低质量、文字、水印、人物"


def parse_scene_specs(text: str) -> list[tuple[str, str]]:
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


def target_room(alias: str, room_id: str):
    fixture = load_fixture(FIXTURES_DIR / f"{alias}.json")
    model = fixture_to_spatial_model(fixture)
    room = next((r for r in model.rooms if str(r.id) == str(room_id)), None)
    if room is None:
        raise SystemExit(f"{alias} 中找不到 room_id={room_id}")
    return model, room


def solid_control(
    model: Any, room: Any, width: int, height: int, furniture_style: str = "none"
) -> bytes:
    from app.domains.rendering.semantic_map import render_room_solid

    # LI-4 硬约束:furniture_style 非 none 则求解布局 + 叠加家具体块钉住摆位
    furniture_layout = None
    if furniture_style != "none":
        from app.domains.rendering.furniture_layout import solve_room_layout

        furniture_layout = solve_room_layout(
            room, "l4-ab", room_label=room.room_type or room.name,
            openings=model.openings,
        )
    png = render_room_solid(
        model, room.room_type or room.name, width, height, room_id=room.id,
        furniture_layout=furniture_layout, furniture_style=furniture_style,
    )
    if png is None:
        raise SystemExit(f"{room.id} solid 控制图渲染失败")
    return png


def a_arm_prompt(model: Any, room: Any, width: int, height: int) -> tuple[str, str]:
    """A 臂 prompt = 生产 RenderPromptBuilder(solid 控制图 + 可见开口摘要 + 带家具)。"""
    from app.domains.rendering.control_maps import select_target_room
    from app.domains.rendering.perspective import visible_openings
    from app.domains.rendering.prompt import RenderPromptBuilder

    target = select_target_room(model.rooms, room.id, room.room_type)
    visible_ids = None
    if target is not None:
        visible_ids = {vo.id for vo in visible_openings(model, target, width, height)}
    built = RenderPromptBuilder().build(
        model=model, room_type=room.room_type or room.name, style_name="现代简约",
        style_prompt_config=STYLE_CONFIG, has_control_image=True, room_id=room.id,
        visible_opening_ids=visible_ids, render_mode="reference", control_map_style="solid",
    )
    return built.prompt, built.negative_prompt


def load_renderer_by_protocol(
    session: Any, protocol: str, tenant_id: str, name: str | None = None
) -> tuple[Any, Any]:
    """按协议(+可选 name)从 DB 取管理端配置的模型,构造适配器(key 自动解密)。"""
    from sqlalchemy import select

    from app.domains.ai_models.models import AiModelConfig
    from app.integrations.ai_render.factory import build_ai_renderer_from_model

    stmt = select(AiModelConfig).where(
        AiModelConfig.protocol == protocol, AiModelConfig.tenant_id == tenant_id
    )
    if name:
        stmt = stmt.where(AiModelConfig.name == name)
    entities = list(session.scalars(stmt).all())
    if not entities:
        raise SystemExit(
            f"未找到协议 {protocol} 的模型(tenant={tenant_id})——先在管理端配置"
        )
    if len(entities) > 1:
        defaults = [e for e in entities if e.is_default]
        if len(defaults) == 1:
            entities = defaults
        else:
            names = "、".join(e.name for e in entities)
            raise SystemExit(f"协议 {protocol} 有多个模型({names}),用 --{protocol}-name 指定")
    return build_ai_renderer_from_model(entities[0]), entities[0]


def run_ab(args: argparse.Namespace) -> None:
    from app.integrations.ai_render.base import (
        AiRenderControlMap,
        AiRenderError,
        AiRenderRequest,
    )

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scenes = parse_scene_specs(args.scenes)
    fstyle = getattr(args, "furniture_style", "none")
    fsuffix = "" if fstyle == "none" else f"-{fstyle}"   # 控制图/A/B 文件名变体后缀
    kvariant = "" if fstyle == "none" else f":{fstyle}"  # url-map 键变体(复用 spike 图床)

    # controls-only:仅出 solid 控制图供上图床,不调 API 不读 DB
    if args.controls_only:
        for alias, room_id in scenes:
            model, room = target_room(alias, room_id)
            png = solid_control(model, room, args.width, args.height, fstyle)
            name = f"{alias}-r{room_id}-control{fsuffix}.png"
            (out / name).write_bytes(png)
            print(f"[l4-ab] 控制图 -> {out / name}  (url-map 键: {alias}:{room_id}{kvariant})")
        print("[l4-ab] 上图床后写 url-map(按上面打印的键),去掉 --controls-only 实跑")
        return

    url_map: dict[str, str] = {}
    if args.url_map:
        url_map = json.loads(Path(args.url_map).read_text(encoding="utf-8"))

    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        liblib_renderer, liblib_entity = load_renderer_by_protocol(
            session, "liblib_ultra", args.tenant_id, args.liblib_ultra_name
        )
        wan_renderer, wan_entity = load_renderer_by_protocol(
            session, "ali_multimodal", args.tenant_id, args.ali_multimodal_name
        )
    finally:
        session.close()
    print(f"[l4-ab] A=liblib:{liblib_entity.name}  B精修=wan:{wan_entity.name}")

    probes: list[dict[str, Any]] = []
    for alias, room_id in scenes:
        key = f"{alias}:{room_id}{kvariant}"
        model, room = target_room(alias, room_id)
        control_png = solid_control(model, room, args.width, args.height, fstyle)
        (out / f"{alias}-r{room_id}-control{fsuffix}.png").write_bytes(control_png)
        if key not in url_map:
            print(f"[l4-ab] ⚠ {key} 缺 url-map,跳过(liblib 需控制图公网 URL)")
            probes.append({"scene": key, "error": "missing control url"})
            continue

        probe: dict[str, Any] = {"scene": key}
        try:
            if args.sleep > 0:
                time.sleep(args.sleep)
            a_prompt, a_negative = a_arm_prompt(model, room, args.width, args.height)
            started = time.perf_counter()
            a_result = liblib_renderer.render_scene(AiRenderRequest(
                job_id="l4-ab", scene_id=key, room_type=room.room_type or "room",
                style_code="modern_minimal", prompt=a_prompt, negative_prompt=a_negative,
                control_maps=[AiRenderControlMap(
                    name="control", url=url_map[key], content_type="image/png",
                    size_bytes=len(control_png), role="lineart",
                )],
            ))
            probe["a_ms"] = int((time.perf_counter() - started) * 1000)
            probe["a_usage"] = a_result.usage_json
            if a_result.image_bytes:
                (out / f"{alias}-r{room_id}-A{fsuffix}.png").write_bytes(a_result.image_bytes)
        except AiRenderError as error:
            probe["a_error"] = str(error)
            probes.append(probe)
            print(f"[l4-ab] {key} A 臂失败: {error}")
            continue

        try:
            if args.sleep > 0:
                time.sleep(args.sleep)
            started = time.perf_counter()
            b_result = wan_renderer.render_scene(AiRenderRequest(
                job_id="l4-ab", scene_id=key, room_type=room.room_type or "room",
                style_code="modern_minimal", prompt=args.refine_prompt,
                negative_prompt=REFINE_NEGATIVE, control_image_bytes=a_result.image_bytes,
            ))
            probe["b_ms"] = int((time.perf_counter() - started) * 1000)
            probe["b_usage"] = b_result.usage_json
            if b_result.image_bytes:
                (out / f"{alias}-r{room_id}-B{fsuffix}.png").write_bytes(b_result.image_bytes)
            print(f"[l4-ab] {key}: A {probe.get('a_ms')}ms + B {probe.get('b_ms')}ms")
        except AiRenderError as error:
            probe["b_error"] = str(error)
            print(f"[l4-ab] {key} B 臂精修失败: {error}")
        probes.append(probe)

    for renderer in (liblib_renderer, wan_renderer):
        close = getattr(renderer, "close", None)
        if callable(close):
            close()
    (out / "probes.json").write_text(
        json.dumps(probes, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[l4-ab] 产物在 {out};判定:B vs A —— ①门窗方位保住? ②丰满/美观增益? ③时延成本值不值")


def main() -> None:
    from app.core.tenancy import DEFAULT_TENANT_ID

    parser = argparse.ArgumentParser(description="OPT4-4 single vs two-model AB")
    parser.add_argument("--out", default="runs/l4-ab")
    parser.add_argument("--scenes", default=DEFAULT_SCENES)
    parser.add_argument("--controls-only", action="store_true",
                        help="只出 solid 控制图后退出(供上图床,0 调用)")
    parser.add_argument("--url-map", default="", help="JSON:{alias:room_id → 控制图公网URL}")
    parser.add_argument("--furniture-style",
                        choices=["none", "footprint", "wireframe", "filled"],
                        default="none",
                        help="LI-4 硬约束:家具体块进 A 的 solid 控制图钉住摆位(键/文件名带变体,"
                             "可复用 spike 图床)。none=OPT4-3 定稿单模型控制图")
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--liblib-ultra-name", default="", help="A 臂模型名(同协议多个时指定)")
    parser.add_argument("--ali-multimodal-name", default="", help="B 臂精修模型名(同上)")
    parser.add_argument("--refine-prompt", default=REFINE_PROMPT)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--sleep", type=float, default=6.0, help="每次调用前 pace 秒(防限流)")
    run_ab(parser.parse_args())


if __name__ == "__main__":
    main()
