from collections.abc import Sequence
from dataclasses import dataclass

from app.domains.rendering.control_maps import OpeningGeometry, RoomGeometry

# role-based catalog: 规范化房间键 → [(家具, role)]
# role: primary(床/沙发) desk(书桌) storage(衣柜/书架/电视柜) central(茶几/餐桌) fixture(厨卫沿墙)
FURNITURE_CATALOG: dict[str, list[tuple[str, str]]] = {
    "客厅": [("沙发", "primary"), ("茶几", "central"), ("电视柜", "storage")],
    "卧室": [("床", "primary"), ("床头柜", "storage"), ("衣柜", "storage")],
    "儿童房": [("儿童床", "primary"), ("书桌", "desk"), ("书架", "storage"), ("衣柜", "storage")],
    "书房": [("书桌", "desk"), ("书架", "storage"), ("座椅", "central")],
    "餐厅": [("餐桌", "central"), ("餐椅", "central"), ("餐边柜", "storage")],
    "厨房": [("橱柜", "fixture"), ("灶台", "fixture"), ("水槽", "fixture")],
    "卫生间": [("马桶", "fixture"), ("洗手台", "fixture"), ("淋浴", "fixture")],
    "阳台": [("休闲椅", "central"), ("洗衣机", "fixture")],
    "玄关": [("鞋柜", "storage")],
    "衣帽间": [("挂衣架", "storage"), ("储物柜", "storage")],
}
DEFAULT_FURNITURE: list[tuple[str, str]] = [("储物柜", "storage")]
_OPENING_BBOX_MARGIN_MM = 200.0


def _normalize_room_key(label: str) -> str:
    text = (label or "").strip()
    if "儿童" in text:
        return "儿童房"
    if "客餐" in text or "客厅" in text:
        return "客厅"
    if "餐" in text:
        return "餐厅"
    if "书房" in text:
        return "书房"
    if "卧" in text:
        return "卧室"
    if "厨" in text:
        return "厨房"
    if "卫" in text or "洗手间" in text:
        return "卫生间"
    if "阳台" in text:
        return "阳台"
    if "玄关" in text:
        return "玄关"
    if "衣帽" in text:
        return "衣帽间"
    return text


def _placement_for(role: str, has_window: bool) -> str:
    if role == "desk":
        return "紧靠窗户摆放" if has_window else "靠墙摆放"
    if role == "primary":
        return "放在远离窗户的一侧、床头靠墙" if has_window else "靠墙居中摆放"
    if role == "central":
        return "居中摆放"
    if role == "fixture":
        return "沿墙顺次排布"
    return "靠墙摆放"  # storage


def _room_has_opening(
    room: RoomGeometry, openings: Sequence[OpeningGeometry], kind: str
) -> bool:
    if not room.polygon:
        return False
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    min_x, max_x = min(xs) - _OPENING_BBOX_MARGIN_MM, max(xs) + _OPENING_BBOX_MARGIN_MM
    min_y, max_y = min(ys) - _OPENING_BBOX_MARGIN_MM, max(ys) + _OPENING_BBOX_MARGIN_MM
    for opening in openings:
        if opening.kind != kind:
            continue
        for point in opening.points:
            if min_x <= point.x <= max_x and min_y <= point.y <= max_y:
                return True
    return False


@dataclass(frozen=True)
class RoomFurniturePlan:
    room_label: str
    items: list[tuple[str, str]]
    has_door: bool

    def to_prompt_text(self) -> str:
        if not self.items:
            return ""
        parts = [f"{name}{place}" for name, place in self.items]
        text = f"{self.room_label}家具布置：" + "；".join(parts)
        if self.has_door:
            text += "；房门口留出通道、不放挡门家具"
        return text + "。"


def build_room_furniture_plan(
    room_label: str,
    room: RoomGeometry,
    openings: Sequence[OpeningGeometry],
) -> RoomFurniturePlan:
    catalog = FURNITURE_CATALOG.get(_normalize_room_key(room_label), DEFAULT_FURNITURE)
    has_window = _room_has_opening(room, openings, "window")
    has_door = _room_has_opening(room, openings, "door")
    items = [(name, _placement_for(role, has_window)) for name, role in catalog]
    return RoomFurniturePlan(room_label=room_label, items=items, has_door=has_door)
