"""渲染错误码分组模块测试(阶段 A / Task A1)。

只依赖纯常量与纯函数,不触数据库/网络,故无需额外 fixture。
"""

import pytest

from app.domains.rendering import error_codes


class TestPrefixConstants:
    """八大分组前缀常量存在且与 §11.1 的分组命名一致。"""

    @pytest.mark.parametrize(
        ("attr", "value"),
        [
            ("PREFIX_INPUT", "input"),
            ("PREFIX_CAPABILITY", "capability"),
            ("PREFIX_PROVIDER", "provider"),
            ("PREFIX_ASSET", "asset"),
            ("PREFIX_QUALITY_TECHNICAL", "quality_technical"),
            ("PREFIX_QUALITY_STRUCTURE", "quality_structure"),
            ("PREFIX_QUALITY_EDIT", "quality_edit"),
            ("PREFIX_SYSTEM", "system"),
        ],
    )
    def test_prefix_constant(self, attr: str, value: str) -> None:
        assert getattr(error_codes, attr) == value


class TestCodeConstants:
    """具体稳定码常量:常量名 = 码值大写,码值 = 分组前缀 + 语义后缀。"""

    @pytest.mark.parametrize(
        ("attr", "value"),
        [
            # input_*:结构/空间/布局/机位输入错误
            ("INPUT_STRUCTURE_EMPTY", "input_structure_empty"),
            ("INPUT_STRUCTURE_ROOM_MISSING", "input_structure_room_missing"),
            ("INPUT_STRUCTURE_ROOM_INVALID", "input_structure_room_invalid"),
            ("INPUT_STRUCTURE_TYPE_UNKNOWN", "input_structure_type_unknown"),
            ("INPUT_CONTROL_MAP_FAILED", "input_control_map_failed"),
            (
                "INPUT_CONTROL_MAP_SIGNATURE_FAILED",
                "input_control_map_signature_failed",
            ),
            (
                "INPUT_CONTROL_MAP_OBJECT_UNREADABLE",
                "input_control_map_object_unreadable",
            ),
            ("INPUT_STYLE_REFERENCE_MISSING", "input_style_reference_missing"),
            ("INPUT_VIEWPORT_MISMATCH", "input_viewport_mismatch"),
            # capability_*:模型与控制信号不兼容
            ("CAPABILITY_CONTROL_ROLE_UNSUPPORTED", "capability_control_role_unsupported"),
            ("CAPABILITY_MULTI_IMAGE_UNSUPPORTED", "capability_multi_image_unsupported"),
            (
                "CAPABILITY_STYLE_REFERENCE_REQUIRES_EDIT",
                "capability_style_reference_requires_edit",
            ),
            # provider_*:超时、限流、5xx、请求失败、响应缺失
            ("PROVIDER_TIMEOUT", "provider_timeout"),
            ("PROVIDER_RATE_LIMITED", "provider_rate_limited"),
            ("PROVIDER_ERROR", "provider_error"),
            # asset_*:文件损坏、尺寸、存储、URL
            ("ASSET_EMPTY", "asset_empty"),
            ("ASSET_DIMENSIONS_INVALID", "asset_dimensions_invalid"),
            # quality_technical_*:空白、纯色、线框、过曝
            ("QUALITY_TECHNICAL_BLANK", "quality_technical_blank"),
            ("QUALITY_TECHNICAL_WIREFRAME_LEAK", "quality_technical_wireframe_leak"),
            # system_*:数据库、租约、对象存储、内部异常
            ("SYSTEM_INTERNAL", "system_internal"),
        ],
    )
    def test_code_constant(self, attr: str, value: str) -> None:
        assert getattr(error_codes, attr) == value


class TestToGroupedCode:
    """旧码 → 新分组码映射,不破坏现有消费方(旧码原样保留在映射键里)。"""

    @pytest.mark.parametrize(
        ("old_code", "expected"),
        [
            # 结构类(structure_validation.py)→ input 组
            ("structure_empty", "input_structure_empty"),
            ("structure_room_missing", "input_structure_room_missing"),
            ("structure_room_invalid", "input_structure_room_invalid"),
            ("structure_unknown_type", "input_structure_type_unknown"),
            ("style_reference_missing", "input_style_reference_missing"),
            ("input_camera_contract_invalid", "input_viewport_mismatch"),
            # pipeline 控制图失败 → input 组
            ("control_map_failed", "input_control_map_failed"),
            # provider 类:现泄露 Python 异常类名 → provider 组
            ("AiRenderError", "provider_error"),
            ("AiRenderTimeoutError", "provider_timeout"),
            ("AiRenderTransientError", "provider_error"),
            ("AiRenderRetryExhaustedError", "provider_error"),
            ("AiRenderCircuitOpenError", "provider_rate_limited"),
            ("AiRenderCapacityError", "provider_rate_limited"),
            # 质检类(quality.py)→ asset / quality_technical 组
            ("asset_empty", "asset_empty"),
            ("asset_missing", "asset_missing"),
            ("asset_url_missing", "asset_url_missing"),
            ("asset_url_unreachable", "asset_url_unreachable"),
            ("asset_dimensions_invalid", "asset_dimensions_invalid"),
            ("scene_asset_missing", "asset_scene_asset_missing"),
            ("blank_or_solid_image", "quality_technical_blank"),
            ("wireframe_leak", "quality_technical_wireframe_leak"),
            ("quality_rejected", "quality_technical_rejected"),
        ],
    )
    def test_legacy_code_maps_to_grouped_code(self, old_code: str, expected: str) -> None:
        assert error_codes.to_grouped_code(old_code) == expected

    def test_already_grouped_code_passes_through(self) -> None:
        """新码(已带分组前缀)经过映射保持不变(幂等)。"""
        assert error_codes.to_grouped_code("input_structure_empty") == "input_structure_empty"
        assert error_codes.to_grouped_code("provider_timeout") == "provider_timeout"

    def test_unknown_code_maps_to_system_internal(self) -> None:
        """未知码不静默透传:统一落入 system_internal,避免裸异常名再泄露给消费方。"""
        assert error_codes.to_grouped_code("some_unseen_code") == "system_internal"
        assert error_codes.to_grouped_code("") == "system_internal"


class TestGroupOf:
    """group_of 返回码所属分组(与 PREFIX_* 常量取值一致)。"""

    @pytest.mark.parametrize(
        ("code", "expected_group"),
        [
            ("input_structure_empty", "input"),
            ("input_control_map_failed", "input"),
            ("capability_control_role_unsupported", "capability"),
            ("capability_multi_image_unsupported", "capability"),
            ("provider_timeout", "provider"),
            ("provider_rate_limited", "provider"),
            ("asset_empty", "asset"),
            ("asset_dimensions_invalid", "asset"),
            ("quality_technical_blank", "quality_technical"),
            ("quality_structure_room_drift", "quality_structure"),
            ("quality_edit_local_drift", "quality_edit"),
            ("system_internal", "system"),
        ],
    )
    def test_group_of_grouped_code(self, code: str, expected_group: str) -> None:
        assert error_codes.group_of(code) == expected_group

    @pytest.mark.parametrize(
        ("legacy_code", "expected_group"),
        [
            ("structure_room_missing", "input"),
            ("AiRenderTimeoutError", "provider"),
            ("blank_or_solid_image", "quality_technical"),
            ("asset_url_unreachable", "asset"),
            ("unknown_code", "system"),
        ],
    )
    def test_group_of_legacy_code_via_mapping(self, legacy_code: str, expected_group: str) -> None:
        """旧码也能取分组:先经 to_grouped_code 归一,再按前缀取组。"""
        assert error_codes.group_of(legacy_code) == expected_group
