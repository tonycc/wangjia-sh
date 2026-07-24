"""渲染尺寸契约对象测试(阶段 A / Task A2,设计 §6.3)。

只依赖纯值对象与纯函数,不触数据库/网络/供应商,故无需额外 fixture。
"""

from dataclasses import FrozenInstanceError

import pytest

from app.domains.rendering.size_contract import (
    RESIZE_POLICY_V1,
    SizeContract,
    build_size_contract,
)


def _assert_multiple_of_16(size: tuple[int, int]) -> None:
    width, height = size
    assert width % 16 == 0, f"width {width} not multiple of 16"
    assert height % 16 == 0, f"height {height} not multiple of 16"


class TestSquareImageSize:
    """方图 "2048*2048":1:1 贯穿三尺寸。"""

    def test_requested_output_uses_parsed_pixels(self) -> None:
        contract = build_size_contract("2048*2048")
        assert contract.requested_output == (2048, 2048)

    def test_logical_viewport_long_edge_and_square(self) -> None:
        contract = build_size_contract("2048*2048", long_edge=1280)
        assert contract.logical_viewport == (1280, 1280)

    def test_provider_input_multiple_of_16(self) -> None:
        contract = build_size_contract("2048*2048")
        _assert_multiple_of_16(contract.provider_input)

    def test_aspect_ratio_is_one(self) -> None:
        contract = build_size_contract("2048*2048")
        assert contract.aspect_ratio == pytest.approx(1.0)


class TestLandscapeImageSize:
    """横图 "2048*1024":2:1 宽高比贯穿三个尺寸。"""

    def test_requested_output(self) -> None:
        contract = build_size_contract("2048*1024")
        assert contract.requested_output == (2048, 1024)

    def test_logical_viewport_long_edge_and_ratio(self) -> None:
        contract = build_size_contract("2048*1024", long_edge=1280)
        width, height = contract.logical_viewport
        assert width == 1280
        assert width / height == pytest.approx(2.0, rel=1e-2)

    def test_provider_input_keeps_ratio_and_alignment(self) -> None:
        contract = build_size_contract("2048*1024")
        _assert_multiple_of_16(contract.provider_input)
        width, height = contract.provider_input
        assert width / height == pytest.approx(2.0, rel=1e-2)

    def test_aspect_ratio(self) -> None:
        contract = build_size_contract("2048*1024")
        assert contract.aspect_ratio == pytest.approx(2.0)


class TestPortraitImageSize:
    """竖图 "1024*2048":宽高比 0.5。"""

    def test_requested_output(self) -> None:
        contract = build_size_contract("1024*2048")
        assert contract.requested_output == (1024, 2048)

    def test_logical_viewport_long_edge_and_ratio(self) -> None:
        contract = build_size_contract("1024*2048", long_edge=1280)
        width, height = contract.logical_viewport
        assert height == 1280
        assert width / height == pytest.approx(0.5, rel=1e-2)

    def test_provider_input_multiple_of_16(self) -> None:
        contract = build_size_contract("1024*2048")
        _assert_multiple_of_16(contract.provider_input)

    def test_aspect_ratio(self) -> None:
        contract = build_size_contract("1024*2048")
        assert contract.aspect_ratio == pytest.approx(0.5)


class TestNamedAndFallbackSizes:
    """命名档位与回退路径。"""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("1K", (1024, 1024)), ("2K", (2048, 2048)), ("4K", (4096, 4096))],
    )
    def test_named_tier_maps_to_square(self, value: str, expected: tuple[int, int]) -> None:
        contract = build_size_contract(value)
        assert contract.requested_output == expected

    @pytest.mark.parametrize("value", ["auto", "garbage", "", None])
    def test_unparseable_falls_back_to_square(self, value: str | None) -> None:
        contract = build_size_contract(value)  # type: ignore[arg-type]
        width, height = contract.requested_output
        assert width == height

    def test_fallback_requested_output_uses_long_edge(self) -> None:
        contract = build_size_contract("auto", long_edge=1280)
        assert contract.requested_output == (1280, 1280)

    def test_x_separator_accepted(self) -> None:
        contract = build_size_contract("1024x1024")
        assert contract.requested_output == (1024, 1024)


class TestAlignmentInvariants:
    """provider_input / logical_viewport 宽高均为 16 的倍数(供应商对齐要求)。"""

    @pytest.mark.parametrize(
        "value",
        ["2048*2048", "2048*1024", "1024*2048", "1280*720", "2K", "auto"],
    )
    def test_both_sizes_aligned(self, value: str) -> None:
        contract = build_size_contract(value)
        _assert_multiple_of_16(contract.logical_viewport)
        _assert_multiple_of_16(contract.provider_input)


class TestValueObjectSemantics:
    """frozen / aspect_ratio / to_dict / policy version。"""

    def test_frozen(self) -> None:
        contract = build_size_contract("2048*2048")
        with pytest.raises(FrozenInstanceError):
            contract.requested_output = (1, 1)  # type: ignore[misc]

    def test_resize_policy_version_constant(self) -> None:
        contract = build_size_contract("2048*2048")
        assert contract.resize_policy_version == RESIZE_POLICY_V1
        assert isinstance(RESIZE_POLICY_V1, str)
        assert RESIZE_POLICY_V1

    def test_to_dict_contains_three_sizes_and_policy(self) -> None:
        contract = build_size_contract("2048*1024", long_edge=1280)
        payload = contract.to_dict()
        assert (
            payload["logical_viewport"] == list(contract.logical_viewport)
            or payload["logical_viewport"] == contract.logical_viewport
        )
        assert (
            payload["provider_input"] == list(contract.provider_input)
            or payload["provider_input"] == contract.provider_input
        )
        assert (
            payload["requested_output"] == list(contract.requested_output)
            or payload["requested_output"] == contract.requested_output
        )
        assert payload["resize_policy_version"] == RESIZE_POLICY_V1

    def test_dataclass_is_size_contract_instance(self) -> None:
        contract = build_size_contract("2048*2048")
        assert isinstance(contract, SizeContract)
