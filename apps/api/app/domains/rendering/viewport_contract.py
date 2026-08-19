"""用户选择相机与视口合同。

合同由后端按用户提交的完整相机构建。
camera_hash 不包含自身及预览资产指纹，因此同一相机在预览上传前后身份稳定。
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.rendering.control_maps import RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.perspective import (
    CameraPlacementError,
    CameraXY,
    camera_obstacles_for_layout,
    structural_camera_obstacles,
    validate_user_camera,
)
from app.domains.rendering.size_contract import SizeContract, build_size_contract

CAMERA_VIEWPORT_CONTRACT_VERSION = "camera-viewport-v2"
CAMERA_VIEWPORT_HASH_VERSION = "camera-viewport-hash-v1"
CAMERA_VIEWPORT_OUTPUT_SIZE = (960, 1280)
CAMERA_VIEWPORT_OUTPUT_SIZE_TEXT = "960*1280"
CAMERA_VIEWPORT_CROP_POLICY = "none"
CAMERA_VIEWPORT_DISPLAY_SIZE = (750, 1000)
USER_SELECTED_CAMERA_PRESET_VERSION = "user-selected-v1"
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
    """新任务唯一 3:4 竖版尺寸合同；不读取供应商模型的默认画幅。"""

    return build_size_contract(
        CAMERA_VIEWPORT_OUTPUT_SIZE_TEXT,
        long_edge=max(CAMERA_VIEWPORT_OUTPUT_SIZE),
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
    camera_xy: CameraXY,
    eye_height_mm: float,
    target_height_mm: float,
    fov_horizontal_deg: float,
    preview_asset_id: str | None = None,
    preview_content_hash: str | None = None,
    validate_placement: bool = True,
) -> CameraViewportContractV2:
    if validate_placement:
        invalid_reason = validate_user_camera(
            camera_xy,
            room.polygon,
            eye_height_mm=eye_height_mm,
            target_height_mm=target_height_mm,
            fov_horizontal_deg=fov_horizontal_deg,
            obstacles=[
                *camera_obstacles_for_layout(layout),
                *structural_camera_obstacles(spatial_model, room),
            ],
        )
        if invalid_reason is not None:
            raise CameraPlacementError(invalid_reason)
    size_contract = render_size_contract()
    (eye_x, eye_z), (target_x, target_z) = camera_xy
    contract = CameraViewportContractV2(
        camera_preset_id=camera_preset_id,
        camera_hash="",
        eye_mm=ViewportPoint3Mm(
            x=_rounded(eye_x),
            y=_rounded(eye_height_mm),
            z=_rounded(eye_z),
        ),
        target_mm=ViewportPoint3Mm(
            x=_rounded(target_x),
            y=_rounded(target_height_mm),
            z=_rounded(target_z),
        ),
        up=ViewportPoint3Mm(x=0.0, y=1.0, z=0.0),
        fov_horizontal_deg=_rounded(fov_horizontal_deg),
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
    return contract.model_copy(
        update={"camera_hash": camera_viewport_hash(contract)}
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
    "USER_SELECTED_CAMERA_PRESET_VERSION",
    "CameraViewportContractV2",
    "build_camera_viewport_contract",
    "camera_viewport_hash",
    "render_size_contract",
    "validate_camera_viewport_contract",
]
