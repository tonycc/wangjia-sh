"""AI 渲染协议能力矩阵(OPT1-11 / 方案 F3 / 阶段 0 spike)。

声明每个协议支持哪些控制图 role、是否支持编辑式调用、单次可传几张控制图,
以及定点编辑与 seed 能力。配置模型时据此拦截错配(edit 配到不支持的协议、
role 配到不支持的协议),避免运行时才炸。
supports_bbox_edit / supports_mask_edit / supports_seed 初值为文档推断,
spike 实测后回填(见 2026-07-24 阶段 0 计划 Task 4)。
"""

from dataclasses import dataclass, field

CONTROL_MAP_ROLES = frozenset({"lineart", "semantic"})


@dataclass(frozen=True)
class ProtocolCapabilities:
    roles: frozenset[str] = field(default_factory=frozenset)
    supports_edit: bool = False
    max_control_images: int = 1
    supports_multi_image: bool = False
    supports_bbox_edit: bool = False
    supports_mask_edit: bool = False
    supports_seed: bool = False


CAPABILITIES: dict[str, ProtocolCapabilities] = {
    "openai_images": ProtocolCapabilities(
        roles=CONTROL_MAP_ROLES, supports_edit=True, max_control_images=1
    ),
    # ali_multimodal 覆盖 wan2.7 / qwen-image 等多模态编辑模型。阶段 0 spike 实测
    # (wan2.7-image-pro, 2026-07-24):多图 messages 顺序输入 ✅、bbox_list 定点编辑 ✅
    # (结构 [图][框][坐标] 三层)、mask ❌、seed ❌(仅 wan2.5-i2i / qwen-image 支持)。
    # bbox 为"引导重绘"而非"冻结保护区":相机/大结构稳定,但地板纹理/墙色/陈设会重绘,
    # 故协议级标记支持,保护区漂移须靠质量闸前后比较拦截(设计 §10.4)。
    "ali_multimodal": ProtocolCapabilities(
        roles=CONTROL_MAP_ROLES,
        supports_edit=True,
        max_control_images=9,
        supports_multi_image=True,
        supports_bbox_edit=True,
        supports_mask_edit=False,
        supports_seed=False,
    ),
    # L4 托管硬约束(OPT4-3):内置线稿控制(controlType=line),solid 控制图归 lineart role;
    # ultra 简参无编辑模式,单控制图
    "liblib_ultra": ProtocolCapabilities(
        roles=frozenset({"lineart"}), supports_edit=False, max_control_images=1
    ),
}


def get_capabilities(protocol: str) -> ProtocolCapabilities | None:
    return CAPABILITIES.get(protocol)
