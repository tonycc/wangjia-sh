"""户型方案文档结构（方案出图请求携带）；服务端只检查结构，不推导几何。"""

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
    # 整间房的墙面材质；缺省或 null 为默认外观，不校验是否在目录中。
    wallMaterialId: Identifier | None = None
    # 单面墙材质覆盖，键为 "{wallId}:left" 或 "{wallId}:right"，优先于 wallMaterialId；null 表示跟随整间房。
    wallFaceMaterials: dict[Identifier, Identifier | None] | None = Field(default=None, max_length=200)
    floorElevation: Coordinate = 0
    ceilingHeight: Dimension = 2800
    anchor: PlanPoint

    @model_validator(mode="after")
    def wall_face_material_keys(self) -> Self:
        if self.wallFaceMaterials and any(
            key in {"__proto__", "constructor", "prototype"} for key in self.wallFaceMaterials
        ):
            raise ValueError("墙面材质键不能使用保留名称")
        return self


class PlanFurniture(PlanValue):
    categoryId: Identifier
    presetId: Identifier
    x: Coordinate
    y: Coordinate
    rotation: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)]
    width: Dimension
    depth: Dimension
    height: Dimension
    # 家具底部到所在房间地面的高度（mm），缺省为落地。
    elevation: Annotated[float, Field(ge=0, le=4000, allow_inf_nan=False)] | None = None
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
