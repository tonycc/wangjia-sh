import pytest

from app.core.config import Settings
from app.integrations.kujiale.factory import (
    KujialeConfigurationError,
    LazyKujialeAdapter,
    build_kujiale_adapter,
)
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.kujiale.real import RealKujialeAdapter


def _cfg(**changes: object) -> Settings:
    values: dict[str, object] = {
        "kujiale_mode": "mock",
        "kujiale_app_key": None,
        "kujiale_app_secret": None,
        "kujiale_appuid": None,
    }
    values.update(changes)
    return Settings(**values)


def test_build_mock_adapter() -> None:
    adapter = build_kujiale_adapter(_cfg(kujiale_mode="mock"))

    assert isinstance(adapter, MockKujialeAdapter)


def test_build_real_adapter_with_credentials() -> None:
    adapter = build_kujiale_adapter(
        _cfg(
            kujiale_mode="real",
            kujiale_app_key="app-key",
            kujiale_app_secret="app-secret",
            kujiale_appuid="uid-1",
        )
    )

    assert isinstance(adapter, RealKujialeAdapter)


def test_build_real_adapter_missing_credentials_raises() -> None:
    with pytest.raises(KujialeConfigurationError) as excinfo:
        build_kujiale_adapter(_cfg(kujiale_mode="real"))

    assert excinfo.value.reason == "missing_credentials"


def test_build_unsupported_mode_raises() -> None:
    # 直改 DB / 存量脏值可能落非法模式,工厂仍需防御(Settings 允许任意字符串)
    cfg = _cfg()
    object.__setattr__(cfg, "kujiale_mode", "sandbox")

    with pytest.raises(KujialeConfigurationError) as excinfo:
        build_kujiale_adapter(cfg)

    assert excinfo.value.reason == "unsupported_mode"


def test_lazy_adapter_defers_construction() -> None:
    build_count = {"value": 0}

    def builder() -> MockKujialeAdapter:
        build_count["value"] += 1
        return MockKujialeAdapter()

    lazy = LazyKujialeAdapter(builder)
    assert build_count["value"] == 0  # 构造时不建

    # 首次方法访问触发构建
    lazy.get_floorplan("kjl-sz-sunshine-a2")
    assert build_count["value"] == 1

    # 再次访问复用,不重复构建
    lazy.get_floorplan("kjl-sz-sunshine-a2")
    assert build_count["value"] == 1


def test_lazy_adapter_close_without_build_is_noop() -> None:
    build_count = {"value": 0}

    def builder() -> MockKujialeAdapter:
        build_count["value"] += 1
        return MockKujialeAdapter()

    lazy = LazyKujialeAdapter(builder)
    lazy.close()

    assert build_count["value"] == 0  # close 未触发构建


def test_lazy_adapter_close_delegates_after_build() -> None:
    close_calls = {"value": 0}

    class ClosableAdapter:
        def close(self) -> None:
            close_calls["value"] += 1

        def get_floorplan(self, plan_id: str) -> str:
            return plan_id

    lazy = LazyKujialeAdapter(lambda: ClosableAdapter())
    lazy.get_floorplan("plan-1")  # 触发构建
    lazy.close()

    assert close_calls["value"] == 1
