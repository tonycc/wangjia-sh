"""AI 渲染协议能力矩阵(OPT1-11 / 方案 F3 最小版)。

声明每个协议支持哪些控制图 role、是否支持编辑式调用、单次可传几张控制图。
配置模型时据此拦截错配(edit 配到不支持的协议、role 配到不支持的协议),避免运行时才炸。
现两协议均支持两 role + 编辑 + 单图;矩阵的价值在拦未来错配 + 给 OPT2-4 留维度扩展位
(depth / style_ref / 多图 / strength 届时加维度)。
"""

from dataclasses import dataclass, field

CONTROL_MAP_ROLES = frozenset({"lineart", "semantic"})


@dataclass(frozen=True)
class ProtocolCapabilities:
    roles: frozenset[str] = field(default_factory=frozenset)
    supports_edit: bool = False
    max_control_images: int = 1


CAPABILITIES: dict[str, ProtocolCapabilities] = {
    "openai_images": ProtocolCapabilities(
        roles=CONTROL_MAP_ROLES, supports_edit=True, max_control_images=1
    ),
    "ali_multimodal": ProtocolCapabilities(
        roles=CONTROL_MAP_ROLES, supports_edit=True, max_control_images=1
    ),
    # L4 托管硬约束(OPT4-3):内置线稿控制(controlType=line),solid 控制图归 lineart role;
    # ultra 简参无编辑模式,单控制图
    "liblib_ultra": ProtocolCapabilities(
        roles=frozenset({"lineart"}), supports_edit=False, max_control_images=1
    ),
}


def get_capabilities(protocol: str) -> ProtocolCapabilities | None:
    return CAPABILITIES.get(protocol)
