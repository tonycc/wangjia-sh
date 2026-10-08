"""一期编辑器文档合同；服务端只检查结构，不推导几何。"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Coordinate = Annotated[float, Field(ge=-1_000_000, le=1_000_000, allow_inf_nan=False)]
Dimension = Annotated[float, Field(gt=0, le=100_000, allow_inf_nan=False)]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]


class PlanValue(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanPoint(PlanValue):
    x: Coordinate
    y: Coordinate


class PlanSource(PlanValue):
    kujialePlanId: Identifier
    structureSnapshotId: UUID


class PlanWall(PlanValue):
    a: Identifier
    b: Identifier
    thickness: Annotated[float, Field(ge=0, le=10_000, allow_inf_nan=False)]
    bottom: Coordinate
    top: Coordinate
    structure: Literal["load_bearing", "partition", "unknown", "virtual"]

    @model_validator(mode="after")
    def heights(self) -> Self:
        if self.top <= self.bottom:
            raise ValueError("墙顶必须高于墙底")
        if (self.structure == "virtual") != (self.thickness == 0):
            raise ValueError("仅虚拟分区线使用零厚度")
        return self


class PlanOpening(PlanValue):
    wallId: Identifier
    offset: Coordinate
    width: Dimension
    sill: Coordinate
    head: Coordinate
    kind: Literal["swing_door", "sliding_door", "opening", "window"]
    hinge: Literal["start", "end"] | None = None
    swingSide: Literal["left", "right"] | None = None

    @model_validator(mode="after")
    def heights(self) -> Self:
        if self.head <= self.sill:
            raise ValueError("洞口顶必须高于下沿")
        return self


class PlanStructuralElement(PlanValue):
    kind: Literal["pillar", "floor_hole", "beam"]
    polygon: list[PlanPoint] = Field(min_length=3, max_length=2000)
    bottom: Coordinate | None = None
    top: Coordinate | None = None


class PlanRoom(PlanValue):
    type: Identifier
    name: str = Field(max_length=128)
    floorMaterialId: Identifier
    floorElevation: Coordinate = 0
    ceilingHeight: Dimension = 2800
    anchor: PlanPoint


class PlanFurniture(PlanValue):
    categoryId: Identifier
    presetId: Identifier
    x: Coordinate
    y: Coordinate
    rotation: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)]
    width: Dimension
    depth: Dimension
    height: Dimension
    locked: bool
    origin: Literal["auto", "user"]


class PlanMeasurement(PlanValue):
    a: PlanPoint
    b: PlanPoint


class PlanDocument(PlanValue):
    schemaVersion: Literal[1]
    catalogVersion: Identifier
    generatorVersion: Identifier
    name: str = Field(min_length=1, max_length=128)
    source: PlanSource
    nodes: dict[Identifier, PlanPoint] = Field(max_length=5000)
    walls: dict[Identifier, PlanWall] = Field(max_length=5000)
    openings: dict[Identifier, PlanOpening] = Field(max_length=1000)
    structuralElements: dict[Identifier, PlanStructuralElement] = Field(max_length=1000)
    rooms: dict[Identifier, PlanRoom] = Field(max_length=200)
    furniture: dict[Identifier, PlanFurniture] = Field(max_length=2000)
    measurements: dict[Identifier, PlanMeasurement] = Field(max_length=500)

    @model_validator(mode="after")
    def references_and_size(self) -> Self:
        for collection in (
            self.nodes,
            self.walls,
            self.openings,
            self.structuralElements,
            self.rooms,
            self.furniture,
            self.measurements,
        ):
            if any(key in {"__proto__", "constructor", "prototype"} for key in collection):
                raise ValueError("实体 ID 不能使用保留名称")
        for wall in self.walls.values():
            if wall.a not in self.nodes or wall.b not in self.nodes:
                raise ValueError("墙引用了不存在的节点")
        if any(o.wallId not in self.walls for o in self.openings.values()):
            raise ValueError("洞口引用了不存在的墙")
        if len(self.model_dump_json().encode("utf-8")) > 1_048_576:
            raise ValueError("方案正文不能超过 1 MB")
        return self


class SavePlanDocument(PlanValue):
    plan_id: Identifier
    document: PlanDocument
    base_revision: int = Field(ge=0, le=2_147_483_646)
    upload_id: UUID
    structure_snapshot_id: UUID | None = None

    @model_validator(mode="after")
    def source_matches(self) -> Self:
        if self.plan_id != self.document.source.kujialePlanId:
            raise ValueError("请求户型与正文来源不一致")
        # 墓碑判断先于数据库快照校验；只在这里校验请求自身的自洽性。
        if self.structure_snapshot_id is not None and (
            self.structure_snapshot_id != self.document.source.structureSnapshotId
        ):
            raise ValueError("请求快照与正文来源不一致")
        return self


class PlanWriteResult(PlanValue):
    id: UUID
    acknowledged_revision: int
    current_revision: int


class PlanDocumentResult(PlanValue):
    id: UUID
    revision: int
    document: PlanDocument
    updated_at: datetime


class PlanDocumentListItem(PlanValue):
    id: UUID
    plan_id: str
    name: str
    community_name: str
    area_square_meters: float
    revision: int
    updated_at: datetime


class PlanDocumentErrorDetail(PlanValue):
    code: Literal[
        "revision_conflict",
        "instance_conflict",
        "instance_deleted",
        "not_found",
        "source_mismatch",
        "snapshot_required",
    ]
    current_revision: int | None = None
    instance_id: UUID | None = None
    source: PlanSource | None = None


class PlanDocumentError(PlanValue):
    detail: PlanDocumentErrorDetail
