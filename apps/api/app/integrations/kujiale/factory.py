"""Kujiale adapter factory.

Builds a mock or real adapter from effective runtime config (env + AdminConfig
overrides). Raises a plain domain error so callers in FastAPI routes and Celery
workers can each map it to their own semantics — the factory never imports the
web framework.
"""

from collections.abc import Callable
from typing import Any

from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.kujiale.real import RealKujialeAdapter


class KujialeConfigurationError(Exception):
    """Kujiale adapter cannot be built from the current config.

    reason is a stable machine code: "missing_credentials" | "unsupported_mode".
    """

    def __init__(self, reason: str, message: str) -> None:
        self.reason = reason
        super().__init__(message)


def build_kujiale_adapter(cfg: Any) -> KujialeAdapter:
    mode = cfg.kujiale_mode
    if mode == "mock":
        return MockKujialeAdapter()
    if mode == "real":
        if not cfg.kujiale_app_key or not cfg.kujiale_app_secret:
            raise KujialeConfigurationError(
                "missing_credentials",
                "酷家乐服务未配置",
            )
        return RealKujialeAdapter.from_settings(cfg)
    raise KujialeConfigurationError(
        "unsupported_mode",
        f"未知的酷家乐模式: {mode}",
    )


class LazyKujialeAdapter:
    """Defers adapter construction until the first real call.

    The render-job and admin services only touch the adapter on the cold
    plan_id fallback path (creating snapshots for a plan without a reusable
    one). Eager construction would make a real-mode misconfiguration explode
    every render endpoint and the expire beat, even those that never call
    Kujiale. This wrapper narrows the blast radius to the paths that actually
    use the adapter, while satisfying the KujialeAdapter protocol structurally.
    """

    def __init__(self, builder: Callable[[], KujialeAdapter]) -> None:
        self._builder = builder
        self._adapter: KujialeAdapter | None = None

    def _get(self) -> KujialeAdapter:
        if self._adapter is None:
            self._adapter = self._builder()
        return self._adapter

    def __getattr__(self, name: str) -> Any:
        # __getattr__ only fires for attributes not found normally, so internal
        # attributes (_builder/_adapter/_get) never recurse here.
        return getattr(self._get(), name)

    def close(self) -> None:
        # No-op when never built: do not construct an adapter (and its HTTP
        # client) merely to close it.
        if self._adapter is None:
            return
        close = getattr(self._adapter, "close", None)
        if callable(close):
            close()
