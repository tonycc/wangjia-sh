from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.plan_documents.schemas import Identifier, PlanFurniture

_RESERVED_FURNITURE_IDS = frozenset({"__proto__", "constructor", "prototype"})


class PlanLayoutSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schemaVersion: Literal[1]
    catalogVersion: Identifier
    generatorVersion: Identifier
    furniture: dict[Identifier, PlanFurniture] = Field(max_length=2000)

    @model_validator(mode="after")
    def furniture_ids(self) -> Self:
        if _RESERVED_FURNITURE_IDS.intersection(self.furniture):
            raise ValueError("家具 ID 不能使用保留名称")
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
