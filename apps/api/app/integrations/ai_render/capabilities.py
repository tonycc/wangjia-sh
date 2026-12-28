"""AI 渲染协议能力矩阵(OPT1-11 / 方案 F3 / 阶段 0 spike)。

声明每个协议支持哪些控制图 role、是否支持编辑式调用、单次可传几张控制图,
以及定点编辑与 seed 能力。配置模型时据此拦截错配(edit 配到不支持的协议、
role 配到不支持的协议),避免运行时才炸。
supports_bbox_edit / supports_mask_edit / supports_seed 初值为文档推断,
spike 实测后回填(见 2026-07-24 阶段 0 计划 Task 4)。
"""

from dataclasses import dataclass, field

# 控制图 role 全局词表(设计 §7.2,与 control_bundle 的 ROLE_* 常量同源)。
# preflight 与各消费方按"asset.role in caps.roles"直接比对:未来 bundle 扩出的
# role 须先在协议 roles 里显式声明才被放行,否则 fail-closed 落入
# capability_control_role_unsupported——不做 role→信号类别的隐式映射。
# lineart 保留为历史配置值(现状 pipeline 与存量模型配置的 control_map_role 仍用它),
# 代表线稿/消隐类控制信号。
CONTROL_MAP_ROLES = frozenset(
    {
        "whitebox",
        "semantic",
        "instance",
        "depth",
        "style_ref",
        "lineart",
        "appearance_ref",
        "normal",
        "silhouette",
    }
)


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
    # ali_multimodal 覆盖 wan2.7 / qwen-image 等多模态编辑模型。阶段 0 spike 实测
    # (wan2.7-image-pro, 2026-07-24):多图 messages 顺序输入 ✅、bbox_list 定点编辑 ✅
    # (结构 [图][框][坐标] 三层)、mask ❌、seed ❌(仅 wan2.5-i2i / qwen-image 支持)。
    # bbox 为"引导重绘"而非"冻结保护区":相机/大结构稳定,但地板纹理/墙色/陈设会重绘,
    # 故协议级标记支持,保护区漂移须靠质量闸前后比较拦截(设计 §10.4)。
    # R5 在既有多图 messages 协议上启用第三张 style_ref；真实消费效果统一在
    # R8 全链路实测，R6 再收口强度等供应商能力语义。
    # M4-4(阶段 B1)新增 appearance_ref：家具级外观约束，供应商无原生协议语义（G5），
    # 靠 A1 多图顺序 + prompt 显式点名承载；效果在微信开发者工具实测收口（M4-5）。
    "ali_multimodal": ProtocolCapabilities(
        roles=frozenset(
            {
                "whitebox",
                "semantic",
                "style_ref",
                "appearance_ref",
                "depth",
                "normal",
                "silhouette",
            }
        ),
        supports_edit=True,
        max_control_images=9,
        supports_multi_image=True,
        supports_bbox_edit=True,
        supports_mask_edit=False,
        supports_seed=False,
    ),
    "openai_images": ProtocolCapabilities(
        roles=frozenset(
            {
                "whitebox",
                "semantic",
                "style_ref",
                "appearance_ref",
                "depth",
                "normal",
                "silhouette",
            }
        ),
        supports_edit=True,
        max_control_images=16,
        supports_multi_image=True,
        supports_bbox_edit=False,
        supports_mask_edit=True,
        supports_seed=False,
    ),
    "gemini_image": ProtocolCapabilities(
        roles=frozenset(
            {
                "whitebox",
                "semantic",
                "style_ref",
                "appearance_ref",
                "depth",
                "normal",
                "silhouette",
            }
        ),
        supports_edit=True,
        max_control_images=10,
        supports_multi_image=True,
        supports_bbox_edit=False,
        supports_mask_edit=False,
        supports_seed=True,
    ),
}


def get_capabilities(protocol: str) -> ProtocolCapabilities | None:
    return CAPABILITIES.get(protocol)
