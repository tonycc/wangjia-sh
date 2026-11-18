"""Fixed multi-category sample catalog for ASSET-MODEL-003 acceptance.

Every entry is generated procedurally at image-build time by
``generate_sample_library.py``. No third-party model or texture is ever
committed to Git, so the whole set is license-free by construction.
"""

from __future__ import annotations

from dataclasses import dataclass

SAMPLE_SET_VERSION = "design-model-sample-set-v2"

# Output formats understood by the converter boundary. ``zip-fbx`` and
# ``zip-obj`` are packaged into a ZIP by the acceptance runner; the Blender
# generator only emits the FBX/OBJ payload plus MTL/texture companions.
_FORMATS = frozenset({"fbx", "obj", "zip-fbx", "zip-obj"})


@dataclass(frozen=True, slots=True)
class SampleSpec:
    name: str
    semantic_category: str
    builder: str
    format: str
    unit: str = "m"
    textured: bool = False
    # 网格挂在带旋转与缩放的根空节点下，世界变换保持不变（模拟 3ds Max 导出的 FBX）。
    rooted: bool = False
    # MTL 用 Windows 反斜杠引用 maps 子目录里的贴图（模拟 Windows 上导出的 OBJ 包）。
    windows_texture_path: bool = False
    expect_error: str | None = None
    expected_bounds: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.format not in _FORMATS:
            raise ValueError(f"unsupported sample format: {self.format}")
        if self.unit not in {"m", "cm", "mm"}:
            raise ValueError(f"unsupported sample unit: {self.unit}")
        if self.expect_error is not None and self.expected_bounds is not None:
            raise ValueError("negative samples cannot declare expected bounds")
        if self.rooted and self.format not in {"fbx", "zip-fbx"}:
            raise ValueError("rooted samples must be FBX")
        if self.windows_texture_path and not (self.textured and self.format == "zip-obj"):
            raise ValueError("windows texture paths require a textured OBJ ZIP sample")


SAMPLE_SPECS: tuple[SampleSpec, ...] = (
    SampleSpec(
        name="sofa-fbx",
        semantic_category="sofa",
        builder="sofa",
        format="fbx",
        expected_bounds=((-1.0, 0.0, -0.45), (1.0, 0.82, 0.45)),
        notes="双人沙发：底座、靠背、双坐垫、双扶手、四脚，多部件二进制 FBX。",
    ),
    SampleSpec(
        name="chair-fbx-zip",
        semantic_category="chair",
        builder="chair",
        format="zip-fbx",
        expected_bounds=((-0.22, 0.0, -0.21), (0.22, 0.88, 0.21)),
        notes="餐椅：座面、靠背与四腿，验证 ZIP 解包后的 FBX 路径。",
    ),
    SampleSpec(
        name="table-obj",
        semantic_category="table",
        builder="table",
        format="obj",
        unit="cm",
        expected_bounds=((-0.7, 0.0, -0.4), (0.7, 0.75, 0.4)),
        notes="餐桌：OBJ 无单位元数据，以厘米导出，验证 cm -> m 归一化。",
    ),
    SampleSpec(
        name="bed-obj-zip",
        semantic_category="bed",
        builder="bed",
        format="zip-obj",
        unit="mm",
        textured=True,
        expected_bounds=((-0.8, 0.0, -1.0), (0.8, 1.0, 1.0)),
        notes="床架：毫米单位 OBJ + MTL + 本地程序化贴图，验证 mm 归一化与纹理保留。",
    ),
    SampleSpec(
        name="wardrobe-fbx",
        semantic_category="wardrobe",
        builder="wardrobe",
        format="fbx",
        expected_bounds=((-0.92, 0.0, -0.3925), (0.92, 2.1, 0.3925)),
        notes="衣柜：高柜体、双柜门与顶板，验证 2 米以上类别的 bounds 上限。",
    ),
    SampleSpec(
        name="lighting-obj",
        semantic_category="lighting",
        builder="lighting",
        format="obj",
        expected_bounds=((-0.2, 0.0, -0.2), (0.2, 1.55, 0.2)),
        notes="落地灯：UV 球灯罩、圆锥灯柱、圆柱底座，验证曲面网格。",
    ),
    SampleSpec(
        name="coffee-table-heavy-fbx",
        semantic_category="coffee_table",
        builder="coffee_table",
        format="fbx",
        expected_bounds=((-0.6, 0.0, -0.35), (0.6, 0.43, 0.35)),
        notes="高细分茶几：约 9.9 万三角形，强制 LOD1/LOD2 收敛到 5 万/1.5 万以内。",
    ),
    SampleSpec(
        name="table-rooted-fbx",
        semantic_category="table",
        builder="table",
        format="fbx",
        rooted=True,
        expected_bounds=((-0.7, 0.0, -0.4), (0.7, 0.75, 0.4)),
        notes="回归：部件挂在旋转 90° 且缩放 0.5 的根空节点下，派生必须保留根节点变换。",
    ),
    SampleSpec(
        name="bed-obj-zip-windows-path",
        semantic_category="bed",
        builder="bed",
        format="zip-obj",
        unit="cm",
        textured=True,
        windows_texture_path=True,
        expected_bounds=((-0.8, 0.0, -1.0), (0.8, 1.0, 1.0)),
        notes="回归：MTL 以 maps\\ 反斜杠引用贴图（Windows 导出），派生必须找到并保留贴图。",
    ),
    SampleSpec(
        name="animated-chair-fbx",
        semantic_category="chair",
        builder="animated_chair",
        format="fbx",
        expect_error="DERIVATION_STATIC_MESH_REQUIRED",
        notes="负样本：带关键帧动画的椅子，必须被静态网格门禁拒绝。",
    ),
    SampleSpec(
        name="multi-model-zip",
        semantic_category="table",
        builder="table",
        format="zip-obj",
        unit="cm",
        expect_error="SOURCE_ARCHIVE_MODEL_COUNT_INVALID",
        notes="负样本：ZIP 内含 OBJ 与 FBX 两个主模型，准入阶段必须拒绝。",
    ),
)

SAMPLE_SPEC_BY_NAME = {spec.name: spec for spec in SAMPLE_SPECS}
