from pydantic import BaseModel, Field


class FloorPlanSearchResult(BaseModel):
    plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    thumbnail_url: str | None = None


class FloorPlanSnapshot(BaseModel):
    id: str
    source_plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    raw_snapshot_url: str | None = None


class StructureSnapshot(BaseModel):
    id: str
    floor_plan_snapshot_id: str
    rooms: list[dict] = Field(default_factory=list)
    walls: list[dict] = Field(default_factory=list)
    openings: list[dict] = Field(default_factory=list)
    element_mesh_summary: list[dict] = Field(default_factory=list)
    raw_snapshot_url: str | None = None


class CreateSnapshotResponse(BaseModel):
    floor_plan_snapshot: FloorPlanSnapshot
    structure_snapshot: StructureSnapshot


class ColoredPreviewRoomLabel(BaseModel):
    id: str
    name: str
    area_text: str
    cx: int
    cy: int


class ColoredPreviewCompass(BaseModel):
    cx: int
    cy: int


class ColoredPreviewOverlay(BaseModel):
    rooms: list[ColoredPreviewRoomLabel]
    compass: ColoredPreviewCompass


class ColoredPreviewCanvas(BaseModel):
    width: int
    height: int


class ColoredPreviewResponse(BaseModel):
    image_url: str
    canvas: ColoredPreviewCanvas
    overlay: ColoredPreviewOverlay


class ColoredPreviewRoomOverride(BaseModel):
    room_id: str
    name: str


class ColoredPreviewRequest(BaseModel):
    style_template_id: str
    room_name_overrides: list[ColoredPreviewRoomOverride] = Field(default_factory=list)
