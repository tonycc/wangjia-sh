from collections.abc import Callable
from typing import Any

from app.core.storage import Storage
from app.domains.floorplans.colored_preview import (
    compute_overlay,
    compute_room_position_labels,
    render_floorplan_lineart,
)
from app.domains.rendering.control_maps import SpatialModel
from app.domains.rendering.furniture_plan import build_room_furniture_plan
from app.integrations.ai_render.base import AiRenderAdapter, AiRenderRequest


def build_colored_prompt(
    style_name: str,
    style_prompt_config: dict[str, Any] | None,
    room_labels: list[str],
    furniture_text: str = "",
) -> str:
    """Room-accurate colored-plan prompt. ``room_labels`` are the real rooms
    (after user name overrides); a single-room plan explicitly forbids internal
    partitions so the model does not hallucinate a multi-room apartment."""
    config = style_prompt_config or {}
    style_keywords = "、".join(str(k) for k in (config.get("style_keywords") or []))
    materials = "、".join(str(m) for m in (config.get("material_keywords") or []))
    lighting = config.get("lighting")
    labels = [str(label).strip() for label in room_labels if str(label).strip()]
    sentences = [
        "一张彩色俯视室内平面图（彩平图），严格按照参考线稿的外轮廓与房间分隔来布置。",
    ]
    if len(labels) <= 1:
        only = labels[0] if labels else "整个空间"
        sentences.append(
            f"整套户型只有一个房间：{only}。只在这一个房间内按其用途摆放合适的家具，"
            "不要添加任何内部隔墙、门或房间分隔，不要把空间拆分成多个房间。"
        )
    else:
        sentences.append(
            f"按参考图的房间分隔，共有 {len(labels)} 个房间：{'、'.join(labels)}。"
            "为每个房间按其名称对应的用途摆放合适的家具，不要新增参考图以外的墙体或分隔。"
        )
    if furniture_text:
        sentences.append(furniture_text)
    sentences.append(f"装修风格：{style_name}。")
    if style_keywords:
        sentences.append(f"风格关键词：{style_keywords}。")
    if materials:
        sentences.append(f"主要材质：{materials}。")
    if lighting:
        sentences.append(f"灯光：{lighting}。")
    sentences.append("俯视正交视角，地面铺设材质，整洁清晰。")
    sentences.append("不要任何文字、标注、尺寸、数字、水印、图例。")
    return "".join(sentences)


class ColoredPreviewService:
    def __init__(
        self,
        spatial_model_provider: Callable[[str], SpatialModel],
        renderer: AiRenderAdapter,
        storage: Storage,
        canvas_size: int = 1280,
    ) -> None:
        self.spatial_model_provider = spatial_model_provider
        self.renderer = renderer
        self.storage = storage
        self.canvas_size = canvas_size

    def generate(
        self,
        plan_id: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
        room_name_overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        model = self.spatial_model_provider(plan_id)
        lineart, transform = render_floorplan_lineart(model, self.canvas_size)
        overlay = compute_overlay(model, transform, room_name_overrides)
        overrides = room_name_overrides or {}
        position_labels = compute_room_position_labels(model, overrides)
        room_labels = []
        furniture_lines = []
        for room in model.rooms:
            if len(room.polygon) < 3:
                continue
            tagged = position_labels.get(
                room.id, overrides.get(room.id) or room.name or room.room_type
            )
            room_labels.append(tagged)
            line = build_room_furniture_plan(tagged, room, model.openings).to_prompt_text()
            if line:
                furniture_lines.append(line)
        furniture_text = "".join(furniture_lines)
        result = self.renderer.render_scene(
            AiRenderRequest(
                job_id=f"colored-{plan_id}",
                scene_id=plan_id,
                room_type="floorplan",
                style_code="colored_preview",
                prompt=build_colored_prompt(
                    style_name, style_prompt_config, room_labels, furniture_text
                ),
                control_image_bytes=lineart,
            )
        )
        stored = self.storage.put_bytes(
            f"floorplans/{plan_id}/colored-preview.png",
            result.mime_type,
            result.image_bytes or b"",
        )
        return {
            "image_url": stored.url,
            "canvas": {"width": transform.width, "height": transform.height},
            "overlay": overlay,
        }
