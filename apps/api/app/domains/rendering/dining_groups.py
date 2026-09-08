"""餐区组合内部合同；变换结果是提案，必须通过全房几何复验后才能保存。"""

import hashlib
import json
import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(min_length=1, pattern=r"\S")]
PositiveMm = Annotated[float, Field(gt=0, allow_inf_nan=False)]
FiniteMm = Annotated[float, Field(allow_inf_nan=False)]


def dining_group_id(room_id: str, table_slot_id: str) -> str:
    """编码结构化身份，不拆解已有 slot，不受分隔符或模型排序影响。"""
    if not room_id.strip() or not table_slot_id.strip():
        raise ValueError("餐区必须有房间与餐桌槽位身份")
    payload = json.dumps([room_id, table_slot_id], ensure_ascii=False, separators=(",", ":"))
    return "dining:" + hashlib.sha256(payload.encode()).hexdigest()


def dining_chair_slot_id(group_id: str, seat_index: int) -> str:
    if not group_id.strip() or type(seat_index) is not int or seat_index < 0:
        raise ValueError("餐椅必须有组合身份与非负整数座位索引")
    return f"{group_id}:seat:{seat_index}"


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class DiningMember(_Contract):
    slot_id: Identifier
    required_category: Literal["dining_table", "dining_chair", "dining_set"]
    parent_slot_id: Identifier | None = None
    seat_index: int | None = Field(default=None, ge=0)
    status: Literal["selected", "skipped"]
    x_mm: FiniteMm
    y_mm: FiniteMm
    orientation_deg: FiniteMm
    width_mm: PositiveMm
    depth_mm: PositiveMm
    height_mm: PositiveMm

    @model_validator(mode="after")
    def _member_identity(self) -> Self:
        if self.required_category == "dining_chair":
            if self.parent_slot_id is None or self.seat_index is None:
                raise ValueError("独立餐椅必须引用餐桌和稳定座位索引")
        elif self.parent_slot_id is not None or self.seat_index is not None:
            raise ValueError("餐桌或完整套组不得引用父槽位或座位索引")
        return self


class DiningGroup(_Contract):
    contract_version: Literal["dining-group-v1"] = "dining-group-v1"
    group_id: Identifier
    room_id: Identifier
    table_slot_id: Identifier
    zone_id: Identifier | None = None
    zone_type_code: Literal["dining"] | None = None
    spatial_context_hash: Identifier
    layout_revision: int = Field(ge=0)
    mode: Literal["independent", "complete_set"]
    members: tuple[DiningMember, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _group_relationships(self) -> Self:
        if self.group_id != dining_group_id(self.room_id, self.table_slot_id):
            raise ValueError("餐区组合身份与房间/餐桌不匹配")
        if (self.zone_id is None) != (self.zone_type_code is None):
            raise ValueError("餐区引用与用途必须同时提供或同时缺省")
        ids = [member.slot_id for member in self.members]
        if len(set(ids)) != len(ids):
            raise ValueError("餐区成员槽位重复")
        roots = [m for m in self.members if m.slot_id == self.table_slot_id]
        root_category = "dining_table" if self.mode == "independent" else "dining_set"
        if len(roots) != 1 or roots[0].required_category != root_category:
            raise ValueError("餐区缺少匹配模式的唯一餐桌/完整套组")
        if self.mode == "complete_set" and len(self.members) != 1:
            raise ValueError("完整套组不得另生成独立餐椅")
        for member in self.members:
            if member.slot_id == self.table_slot_id:
                continue
            if (
                member.required_category != "dining_chair"
                or member.parent_slot_id != self.table_slot_id
                or member.seat_index is None
                or member.slot_id != dining_chair_slot_id(self.group_id, member.seat_index)
            ):
                raise ValueError("餐椅类别、父槽位或稳定身份不匹配")
            if member.status == "selected" and roots[0].status != "selected":
                raise ValueError("不得选入没有餐桌的餐椅")
        return self

    def canonical_payload(self) -> dict:
        """成员序列不影响身份；跳过的座位也保留原索引。"""
        payload = self.model_dump(mode="json")
        payload["members"] = sorted(
            payload["members"],
            key=lambda m: -1 if m["seat_index"] is None else m["seat_index"],
        )
        return payload


class DiningGroupMove(_Contract):
    expected_layout_revision: int = Field(ge=0)
    expected_spatial_context_hash: Identifier
    table_x_mm: FiniteMm
    table_y_mm: FiniteMm
    table_orientation_deg: FiniteMm


def propose_dining_group_move(group: DiningGroup, move: DiningGroupMove) -> DiningGroup:
    """整组刚体变换，不扩权修改单椅，不更新持久修订，不声称几何已通过。"""
    if (
        move.expected_layout_revision != group.layout_revision
        or move.expected_spatial_context_hash != group.spatial_context_hash
    ):
        raise ValueError("餐区修订或空间上下文已变化，请重新确认布局")
    table = next(member for member in group.members if member.slot_id == group.table_slot_id)
    delta = math.radians(move.table_orientation_deg % 360 - table.orientation_deg % 360)
    cosine, sine = math.cos(delta), math.sin(delta)
    members = []
    for member in group.members:
        dx, dy = member.x_mm - table.x_mm, member.y_mm - table.y_mm
        payload = member.model_dump()
        payload.update(
            x_mm=move.table_x_mm + dx * cosine - dy * sine,
            y_mm=move.table_y_mm + dx * sine + dy * cosine,
            orientation_deg=(member.orientation_deg % 360 + math.degrees(delta)) % 360,
        )
        # 不使用 model_copy(update=...) 绕过有限值校验（大坐标运算可能溢出）。
        members.append(DiningMember.model_validate(payload))
    payload = group.model_dump()
    payload["members"] = tuple(members)
    return DiningGroup.model_validate(payload)


def dining_member_snapshot(item) -> dict | None:
    """冻结实际成员及其上下文/姿态；旧单体不增加新合同。"""
    if item is None or item.group_id is None:
        return None
    return {
        key: getattr(item, key)
        for key in (
            "group_id",
            "parent_slot_id",
            "seat_index",
            "dining_rule_version",
            "slot_id",
            "required_category",
            "room_type_code",
            "zone_id",
            "zone_type_code",
            "spatial_context_hash",
            "x_mm",
            "y_mm",
            "width_mm",
            "depth_mm",
            "height_mm",
            "orientation_deg",
        )
    }
