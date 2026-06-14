from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel


@dataclass(frozen=True)
class RenderPrompt:
    prompt: str
    negative_prompt: str


_BASE_NEGATIVES = ["文字", "水印", "人物", "变形", "低质量", "畸变透视"]


class RenderPromptBuilder:
    def build(
        self,
        model: SpatialModel | None,
        room_type: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
        has_control_image: bool = False,
    ) -> RenderPrompt:
        config = style_prompt_config or {}
        sentences = [f"为{room_type}生成一张写实室内设计效果图。"]

        style_keywords = "、".join(self._str_list(config.get("style_keywords")))
        style_line = f"风格：{style_name}"
        if style_keywords:
            style_line += f"，关键词：{style_keywords}"
        sentences.append(style_line + "。")

        materials = "、".join(self._str_list(config.get("material_keywords")))
        if materials:
            sentences.append(f"主要材质：{materials}。")
        lighting = config.get("lighting")
        if isinstance(lighting, str) and lighting:
            sentences.append(f"灯光：{lighting}。")

        geometry = self._geometry_sentence(model, room_type)
        if geometry:
            sentences.append(geometry)

        if has_control_image:
            sentences.append(
                "严格保持参考图中的墙体、门、窗位置与房间结构；"
                "在此空间内布置合适的家具与软装。"
            )

        sentences.append(
            "要求：保留合理的房间比例与门窗位置，自然采光，材质统一，"
            "居住感真实，构图整洁，eye-level 透视视角。"
        )

        negatives = list(_BASE_NEGATIVES)
        style_negative = config.get("negative_prompt")
        if isinstance(style_negative, str) and style_negative:
            negatives.append(style_negative)

        return RenderPrompt(prompt="".join(sentences), negative_prompt="、".join(negatives))

    def _geometry_sentence(self, model: SpatialModel | None, room_type: str) -> str:
        if model is None:
            return ""
        room = self._select_room(model.rooms, room_type)
        parts: list[str] = []
        if room is not None:
            footprint = self._footprint(room.polygon)
            if footprint is not None:
                parts.append(f"约{footprint[0]:.1f}m×{footprint[1]:.1f}m")
            if room.area is not None:
                parts.append(f"面积约{room.area:.0f}㎡")
        counts = Counter(opening.kind for opening in model.openings)
        door = counts.get("door", 0)
        window = counts.get("window", 0)
        if door or window:
            parts.append(f"含{door}处门、{window}处窗")
        if not parts:
            return ""
        return "空间信息：" + "，".join(parts) + "。"

    def _select_room(
        self, rooms: list[RoomGeometry], room_type: str
    ) -> RoomGeometry | None:
        if not rooms:
            return None
        target = self._normalize(room_type)
        if not target:
            return rooms[0]
        for room in rooms:
            if self._normalize(room.room_type) == target:
                return room
        for room in rooms:
            if self._normalize(room.name) == target:
                return room
        return rooms[0]

    def _footprint(self, polygon: list[Point2D]) -> tuple[float, float] | None:
        if not polygon:
            return None
        width = max(point.x for point in polygon) - min(point.x for point in polygon)
        depth = max(point.y for point in polygon) - min(point.y for point in polygon)
        if width <= 0 or depth <= 0:
            return None
        return width / 1000, depth / 1000

    def _str_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, str) and item]

    def _normalize(self, value: str) -> str:
        return value.replace("_", "").replace(" ", "").casefold()
