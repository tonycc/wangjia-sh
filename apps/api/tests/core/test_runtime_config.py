from app.core.runtime_config import (
    MANAGED_CONFIG,
    get_effective_config,
    invalidate_cache,
)


class _FakeRow:
    def __init__(self, key, value_json):
        self.key = key
        self.value_json = value_json


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows, raise_exc=False):
        self._rows = rows
        self._raise = raise_exc

    def scalars(self, _stmt):
        if self._raise:
            raise RuntimeError("db down")
        return _FakeScalars(self._rows)


def setup_function() -> None:
    invalidate_cache()


def test_no_overrides_returns_env_defaults() -> None:
    cfg = get_effective_config(_FakeDB([]), tenant_id="t-none")
    assert cfg.daily_free_quota == 1  # env default


def test_db_override_takes_effect() -> None:
    rows = [_FakeRow("quota", {"daily_free_quota": 9})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-quota")
    assert cfg.daily_free_quota == 9


def test_render_pipeline_can_be_resolved_from_tenant_runtime_config() -> None:
    rows = [
        _FakeRow(
            "rendering",
            {"render_pipeline": "pbr", "pbr_base_pipeline_enabled": True},
        )
    ]

    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-pbr")

    assert cfg.render_pipeline == "pbr"
    # 部署能力是环境级安全门，历史租户 JSON 的同名字段不再参与覆盖。
    assert cfg.pbr_base_pipeline_enabled is False


def test_secret_override_passes_through_for_runtime() -> None:
    from app.core import secret_crypto

    rows = [
        _FakeRow(
            "wechat",
            {
                "wechat_app_secret": secret_crypto.encrypt("wx-secret"),
            },
        )
    ]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-ai")
    assert cfg.wechat_app_secret == "wx-secret"


def test_secret_fields_resolve_under_field_names() -> None:
    # DB 键名与 Settings 字段名一致,解析器直接读取(无映射表)。
    from app.core import secret_crypto

    rows = [
        _FakeRow("wechat", {"wechat_app_secret": secret_crypto.encrypt("wx-secret")}),
        _FakeRow("kujiale", {
            "kujiale_app_key": secret_crypto.encrypt("ak-1"),
            "kujiale_app_secret": secret_crypto.encrypt("as-1"),
        }),
    ]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-fields")
    assert cfg.wechat_app_secret == "wx-secret"
    assert cfg.kujiale_app_key == "ak-1"
    assert cfg.kujiale_app_secret == "as-1"


def test_secret_stored_as_ciphertext_is_decrypted() -> None:
    from app.core import secret_crypto

    token = secret_crypto.encrypt("wx-real-secret")
    rows = [_FakeRow("wechat", {"wechat_app_secret": token})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-dec")
    assert cfg.wechat_app_secret == "wx-real-secret"


def test_undecryptable_secret_degrades_to_default() -> None:
    rows = [_FakeRow("wechat", {"wechat_app_secret": "not-a-valid-token"})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-bad")
    assert cfg.wechat_app_secret is None  # 跳过损坏密钥 → 回退默认


def test_unmanaged_field_is_not_overridable() -> None:
    rows = [_FakeRow("quota", {"jwt_secret_key": "hacked"})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-unmanaged")
    assert cfg.jwt_secret_key != "hacked"  # not in registry → ignored


def test_db_error_falls_back_to_env() -> None:
    cfg = get_effective_config(_FakeDB([], raise_exc=True), tenant_id="t-err")
    assert cfg.daily_free_quota == 1


def test_registry_fields_all_exist_on_settings() -> None:
    from app.core.config import Settings

    s = Settings()
    for fields in MANAGED_CONFIG.values():
        for f in fields:
            assert hasattr(s, f.name), f.name


def test_registry_has_wechat_group_with_secret_app_secret() -> None:
    fields = {f.name: f for f in MANAGED_CONFIG["wechat"]}
    assert set(fields) == {
        "wechat_app_id",
        "wechat_app_secret",
        "wechat_subscribe_template_render_done",
    }
    assert fields["wechat_app_secret"].secret is True
    assert fields["wechat_app_id"].secret is False
