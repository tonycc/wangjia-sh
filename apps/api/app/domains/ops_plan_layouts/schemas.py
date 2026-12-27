from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.plan_documents.schemas import (
    Identifier,
    PlanFurniture,
    PlanOpening,
    PlanPoint,
    PlanRoom,
    PlanWall,
)

_RESERVED_KEYS = frozenset({"__proto__", "constructor", "prototype"})


class PlanRoomOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    type: Identifier
    wallMaterialId: Identifier | None = None
    wallFaceMaterials: dict[Identifier, Identifier | None] | None = Field(
        default=None, max_length=200
    )

    @model_validator(mode="after")
    def wall_face_material_keys(self) -> Self:
        if self.wallFaceMaterials and _RESERVED_KEYS.intersection(self.wallFaceMaterials):
            raise ValueError("墙面材质键不能使用保留名称")
        return self


class PlanStructureOverride(BaseModel):
    """墙体/结构编辑后的覆盖快照（与 PlanDocument 同源几何语义）。"""

    model_config = ConfigDict(extra="forbid")

    nodes: dict[Identifier, PlanPoint] = Field(max_length=5000)
    walls: dict[Identifier, PlanWall] = Field(max_length=5000)
    openings: dict[Identifier, PlanOpening] = Field(max_length=1000)
    rooms: dict[Identifier, PlanRoom] = Field(max_length=200)

    @model_validator(mode="after")
    def references_and_size(self) -> Self:
        for collection in (self.nodes, self.walls, self.openings, self.rooms):
            if _RESERVED_KEYS.intersection(collection):
                raise ValueError("实体 ID 不能使用保留名称")
        for wall in self.walls.values():
            if wall.a not in self.nodes or wall.b not in self.nodes:
                raise ValueError("墙引用了不存在的节点")
        if any(opening.wallId not in self.walls for opening in self.openings.values()):
            raise ValueError("洞口引用了不存在的墙")
        if len(self.model_dump_json().encode("utf-8")) > 1_048_576:
            raise ValueError("结构覆盖正文不能超过 1 MB")
        return self


class PlanLayoutSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schemaVersion: Literal[1]
    catalogVersion: Identifier
    generatorVersion: Identifier
    furniture: dict[Identifier, PlanFurniture] = Field(max_length=2000)
    rooms: dict[Identifier, PlanRoomOverride] | None = Field(default=None, max_length=200)
    structure: PlanStructureOverride | None = Field(default=None)

    @model_validator(mode="after")
    def furniture_ids(self) -> Self:
        if _RESERVED_KEYS.intersection(self.furniture):
            raise ValueError("家具 ID 不能使用保留名称")
        if self.rooms is not None and _RESERVED_KEYS.intersection(self.rooms):
            raise ValueError("空间 ID 不能使用保留名称")
        return self


class OpsPlanLayoutEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: PlanLayoutSeed | None
    version: int | None

    @model_validator(mode="after")
    def seed_matches_version(self) -> Self:
        if (self.seed is None) != (self.version is None):
            raise ValueError("seed 与 version 必须同时存在或同时为空")
        return self


class WritePlanLayoutSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int | None = Field(default=None, ge=1)
    seed: PlanLayoutSeed


class WritePlanLayoutResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None


class OpsPlanLayoutListItem(BaseModel):
    """已保存运营布局的列表行；展示字段来自同户型最近一次结构快照 / 酷家乐缓存。"""

    model_config = ConfigDict(extra="forbid")

    layout_id: str
    plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    thumbnail_url: str | None = None
    version: int
    furniture_count: int
    updated_at: str


class OpsPlanLayoutListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    start: int
    num: int
    items: list[OpsPlanLayoutListItem] = Field(default_factory=list)
