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


def test_secret_override_passes_through_for_runtime() -> None:
    from app.core import secret_crypto

    rows = [
        _FakeRow("ai_providers", {
            "ai_render_provider": "wanxiang",
            "wanxiang_api_key": secret_crypto.encrypt("sk-x"),
        })
    ]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-ai")
    assert cfg.ai_render_provider == "wanxiang"
    assert cfg.wanxiang_api_key == "sk-x"


def test_stored_key_bridges_secret_to_settings_field() -> None:
    # admin 把 openai key 存为 "api_key"，库迈尔存为 "app_key"/"app_secret"，
    # 解析器需经 stored_key 映射回 Settings 字段名。
    from app.core import secret_crypto

    rows = [
        _FakeRow("ai_providers", {"api_key": secret_crypto.encrypt("sk-openai")}),
        _FakeRow("kujiale", {
            "app_key": secret_crypto.encrypt("ak-1"),
            "app_secret": secret_crypto.encrypt("as-1"),
        }),
    ]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-bridge")
    assert cfg.openai_api_key == "sk-openai"
    assert cfg.kujiale_app_key == "ak-1"
    assert cfg.kujiale_app_secret == "as-1"


def test_secret_stored_as_ciphertext_is_decrypted() -> None:
    from app.core import secret_crypto

    token = secret_crypto.encrypt("sk-real-wanxiang")
    rows = [_FakeRow("ai_providers", {"wanxiang_api_key": token})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-dec")
    assert cfg.wanxiang_api_key == "sk-real-wanxiang"


def test_undecryptable_secret_degrades_to_default() -> None:
    rows = [_FakeRow("ai_providers", {"wanxiang_api_key": "not-a-valid-token"})]
    cfg = get_effective_config(_FakeDB(rows), tenant_id="t-bad")
    assert cfg.wanxiang_api_key is None  # 跳过损坏密钥 → 回退默认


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
