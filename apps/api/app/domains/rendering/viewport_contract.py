"""R3 单一相机与视口合同。

合同由后端构建；小程序只允许在保持视口配方不变时微调平面 eye/target。
camera_hash 不包含自身及预览资产指纹，因此同一相机在预览上传前后身份稳定。
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.rendering.camera_composition import (
    CameraSelection,
    select_composed_camera,
)
from app.domains.rendering.control_maps import RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.size_contract import SizeContract, build_size_contract

CAMERA_VIEWPORT_CONTRACT_VERSION = "camera-viewport-v2"
CAMERA_VIEWPORT_HASH_VERSION = "camera-viewport-hash-v1"
CAMERA_VIEWPORT_OUTPUT_SIZE = (1200, 800)
CAMERA_VIEWPORT_OUTPUT_SIZE_TEXT = "1200*800"
CAMERA_VIEWPORT_CROP_POLICY = "none"
CAMERA_VIEWPORT_DISPLAY_SIZE = (750, 500)
SYSTEM_BEST_CAMERA_PRESET_VERSION = "system-best-v3"
CAMERA_EYE_HEIGHT_MM = 1500.0
CAMERA_TARGET_HEIGHT_MM = 1200.0
CAMERA_NEAR_MM = 50.0
CAMERA_FAR_MM = 50_000.0


class ViewportPoint3Mm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    z: float


class ViewportSize(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int = Field(gt=0)
    height: int = Field(gt=0)


class CameraViewportContractV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["camera-viewport-v2"] = CAMERA_VIEWPORT_CONTRACT_VERSION
    hash_version: Literal["camera-viewport-hash-v1"] = CAMERA_VIEWPORT_HASH_VERSION
    camera_preset_id: str
    camera_hash: str
    eye_mm: ViewportPoint3Mm
    target_mm: ViewportPoint3Mm
    up: ViewportPoint3Mm = ViewportPoint3Mm(x=0.0, y=1.0, z=0.0)
    fov_horizontal_deg: float = Field(gt=1.0, lt=179.0)
    near_mm: float = Field(gt=0.0)
    far_mm: float = Field(gt=0.0)
    logical_viewport: ViewportSize
    provider_input: ViewportSize
    requested_output: ViewportSize
    display_size: ViewportSize
    resize_policy_version: str
    crop_policy: Literal["none"] = CAMERA_VIEWPORT_CROP_POLICY
    structure_hash: str
    layout_revision: int = Field(ge=0)
    preview_asset_id: str | None = None
    preview_content_hash: str | None = None

    @property
    def camera_xy(self) -> CameraXY:
        return (
            (self.eye_mm.x, self.eye_mm.z),
            (self.target_mm.x, self.target_mm.z),
        )


def render_size_contract() -> SizeContract:
    """R3 新任务唯一尺寸合同；不再从供应商默认 ``2K`` 推导方图。"""

    return build_size_contract(
        CAMERA_VIEWPORT_OUTPUT_SIZE_TEXT,
        long_edge=CAMERA_VIEWPORT_OUTPUT_SIZE[0],
    )


def _rounded(value: float) -> float:
    return round(float(value), 3)


def _size(size: tuple[int, int]) -> ViewportSize:
    return ViewportSize(width=size[0], height=size[1])


def camera_viewport_hash(contract: CameraViewportContractV2) -> str:
    def number(value: float) -> str:
        return f"{float(value):.3f}"

    payload = [
        contract.version,
        contract.hash_version,
        contract.camera_preset_id,
        number(contract.eye_mm.x),
        number(contract.eye_mm.y),
        number(contract.eye_mm.z),
        number(contract.target_mm.x),
        number(contract.target_mm.y),
        number(contract.target_mm.z),
        number(contract.up.x),
        number(contract.up.y),
        number(contract.up.z),
        number(contract.fov_horizontal_deg),
        number(contract.near_mm),
        number(contract.far_mm),
        f"{contract.logical_viewport.width}x{contract.logical_viewport.height}",
        f"{contract.provider_input.width}x{contract.provider_input.height}",
        f"{contract.requested_output.width}x{contract.requested_output.height}",
        f"{contract.display_size.width}x{contract.display_size.height}",
        contract.resize_policy_version,
        contract.crop_policy,
        contract.structure_hash,
        contract.layout_revision,
    ]
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_camera_viewport_contract(
    *,
    room: RoomGeometry,
    spatial_model: SpatialModel,
    layout: FurnitureLayout,
    structure_hash: str,
    layout_revision: int,
    camera_preset_id: str,
    camera_xy: CameraXY | None = None,
    preview_asset_id: str | None = None,
    preview_content_hash: str | None = None,
) -> CameraViewportContractV2:
    contract, _ = build_camera_viewport_selection(
        room=room,
        spatial_model=spatial_model,
        layout=layout,
        structure_hash=structure_hash,
        layout_revision=layout_revision,
        camera_preset_id=camera_preset_id,
        camera_xy=camera_xy,
        preview_asset_id=preview_asset_id,
        preview_content_hash=preview_content_hash,
    )
    return contract


def build_camera_viewport_selection(
    *,
    room: RoomGeometry,
    spatial_model: SpatialModel,
    layout: FurnitureLayout,
    structure_hash: str,
    layout_revision: int,
    camera_preset_id: str,
    camera_xy: CameraXY | None = None,
    preview_asset_id: str | None = None,
    preview_content_hash: str | None = None,
) -> tuple[CameraViewportContractV2, CameraSelection]:
    size_contract = render_size_contract()
    width, height = size_contract.logical_viewport
    selection = select_composed_camera(
        room=room,
        spatial_model=spatial_model,
        layout=layout,
        width=width,
        height=height,
        eye_height=CAMERA_EYE_HEIGHT_MM / 1000,
        camera_xy=camera_xy,
    )
    camera = selection.camera
    contract = CameraViewportContractV2(
        camera_preset_id=camera_preset_id,
        camera_hash="",
        eye_mm=ViewportPoint3Mm(
            x=_rounded(camera.eye[0] * 1000),
            y=_rounded(camera.eye[1] * 1000),
            z=_rounded(camera.eye[2] * 1000),
        ),
        target_mm=ViewportPoint3Mm(
            x=_rounded(camera.target[0] * 1000),
            y=_rounded(camera.target[1] * 1000),
            z=_rounded(camera.target[2] * 1000),
        ),
        up=ViewportPoint3Mm(
            x=_rounded(camera.up[0]),
            y=_rounded(camera.up[1]),
            z=_rounded(camera.up[2]),
        ),
        fov_horizontal_deg=_rounded(math.degrees(camera.fov_horizontal_rad)),
        near_mm=CAMERA_NEAR_MM,
        far_mm=CAMERA_FAR_MM,
        logical_viewport=_size(size_contract.logical_viewport),
        provider_input=_size(size_contract.provider_input),
        requested_output=_size(size_contract.requested_output),
        display_size=_size(CAMERA_VIEWPORT_DISPLAY_SIZE),
        resize_policy_version=size_contract.resize_policy_version,
        structure_hash=structure_hash,
        layout_revision=layout_revision,
        preview_asset_id=preview_asset_id,
        preview_content_hash=preview_content_hash,
    )
    return (
        contract.model_copy(update={"camera_hash": camera_viewport_hash(contract)}),
        selection,
    )


def validate_camera_viewport_contract(contract: CameraViewportContractV2) -> None:
    if contract.camera_hash != camera_viewport_hash(contract):
        raise ValueError("camera viewport hash mismatch")
    if contract.near_mm >= contract.far_mm:
        raise ValueError("camera viewport near must be less than far")
    expected_size = render_size_contract()
    expected = (
        expected_size.logical_viewport,
        expected_size.provider_input,
        expected_size.requested_output,
    )
    actual = (
        (contract.logical_viewport.width, contract.logical_viewport.height),
        (contract.provider_input.width, contract.provider_input.height),
        (contract.requested_output.width, contract.requested_output.height),
    )
    if (
        actual != expected
        or contract.resize_policy_version != expected_size.resize_policy_version
        or contract.crop_policy != CAMERA_VIEWPORT_CROP_POLICY
        or (
            contract.display_size.width,
            contract.display_size.height,
        )
        != CAMERA_VIEWPORT_DISPLAY_SIZE
    ):
        raise ValueError("camera viewport size/crop recipe unsupported")


__all__ = [
    "CAMERA_VIEWPORT_CONTRACT_VERSION",
    "CAMERA_VIEWPORT_OUTPUT_SIZE",
    "CAMERA_VIEWPORT_OUTPUT_SIZE_TEXT",
    "SYSTEM_BEST_CAMERA_PRESET_VERSION",
    "CameraViewportContractV2",
    "build_camera_viewport_contract",
    "build_camera_viewport_selection",
    "camera_viewport_hash",
    "render_size_contract",
    "validate_camera_viewport_contract",
]
