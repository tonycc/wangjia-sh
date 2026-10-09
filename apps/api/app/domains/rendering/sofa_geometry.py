"""经审核的 L 型沙发几何合同；轴为布局面宽 u、朝前 v，单位毫米。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SofaGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    version: Literal["sofa-geometry-v1"] = "sofa-geometry-v1"
    shape: Literal["l_shaped"] = "l_shaped"
    chaise_side: Literal["left", "right"]
    source_ref: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    confirmed: Literal[True]
    width_mm: float = Field(gt=0)
    depth_mm: float = Field(gt=0)
    height_mm: float = Field(gt=0)
    main_depth_mm: float = Field(gt=0)
    chaise_width_mm: float = Field(gt=0)
    default_orientation_deg: float = Field(default=0)

    @model_validator(mode="after")
    def validate_shape(self):
        if self.main_depth_mm >= self.depth_mm or self.chaise_width_mm >= self.width_mm:
            raise ValueError("L 型沙发主体进深与贵妃宽度必须小于总尺寸")
        return self

    def local_points(self) -> list[tuple[float, float]]:
        w, d = self.width_mm / 2, self.depth_mm / 2
        # 从沙发正面看，左贵妃位于 +u；反向不得靠名称猜测。
        points = [
            (-w, -d),
            (w, -d),
            (w, d),
            (w - self.chaise_width_mm, d),
            (w - self.chaise_width_mm, -d + self.main_depth_mm),
            (-w, -d + self.main_depth_mm),
        ]
        return points if self.chaise_side == "left" else [(-u, v) for u, v in points]

    def validate_dimensions(self, dimensions, yaw=None):
        if dimensions is None or any(
            abs(a - b) > 1
            for a, b in zip(
                dimensions,
                (self.width_mm, self.depth_mm, self.height_mm),
                strict=True,
            )
        ):
            raise ValueError("L 型沙发审核尺寸与当前模型不一致")
        if yaw is not None and abs((yaw - self.default_orientation_deg + 180) % 360 - 180) > 0.001:
            raise ValueError("L 型沙发模型朝向已变，需重新审核")
