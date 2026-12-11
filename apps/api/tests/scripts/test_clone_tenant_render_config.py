from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import secret_crypto
from app.core.storage import StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.identity.models import Tenant
from app.domains.styles.seed import seed_default_style_templates
from scripts.clone_tenant_render_config import clone_tenant_render_config

TARGET_TENANT_ID = "tenant-uuid-gz-zhengyu"
TARGET_TENANT_CODE = "gz-zhengyu"


@dataclass
class _FakeStorage:
    objects: dict[str, bytes] = field(default_factory=dict)
    copy_calls: list[tuple[str, str, str]] = field(default_factory=list)
    deleted_paths: list[str] = field(default_factory=list)
    fail_on_call: int | None = None

    def copy_object(
        self,
        source_path: str,
        destination_path: str,
        content_type: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        self.copy_calls.append((source_path, destination_path, content_type))
        if self.fail_on_call is not None and len(self.copy_calls) == self.fail_on_call:
            raise RuntimeError("simulated storage copy failure")
        data = self.objects.get(source_path, b"fake-png")
        self.objects[destination_path] = data
        return StorageObject(
            path=destination_path,
            url=f"https://storage.test/{destination_path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def delete_object(self, path: str) -> None:
        self.deleted_paths.append(path)
        self.objects.pop(path, None)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        seed_default_style_templates(session)
        session.add_all(
            [
                Tenant(
                    id=DEFAULT_TENANT_ID,
                    code=DEFAULT_TENANT_ID,
                    name="系统默认租户",
                    status="active",
                ),
                Tenant(
                    id=TARGET_TENANT_ID,
                    code=TARGET_TENANT_CODE,
                    name="广州正宇",
                    status="active",
                ),
            ]
        )
        session.commit()
        yield session
    finally:
        session.close()


def _seed_source_data(db: Session, storage: _FakeStorage) -> None:
    db.add_all(
        [
            db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key="wechat",
                value_json={
                    "wechat_app_id": "wx-src-appid",
                    "wechat_app_secret": secret_crypto.encrypt("wx-src-secret"),
                },
            ),
            db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key="kujiale",
                value_json={
                    "kujiale_mode": "real",
                    "kujiale_app_key": secret_crypto.encrypt("kjl-key"),
                    "kujiale_app_secret": secret_crypto.encrypt("kjl-secret"),
                },
            ),
            db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key="quota",
                value_json={"daily_free_quota": 5},
            ),
        ]
    )
    db.add_all(
        [
            AiModelConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                name="主渲染模型",
                provider_preset="wanxiang",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="wan2.7-image-pro",
                api_key_ciphertext=secret_crypto.encrypt("ai-secret-1"),
                parameters_json={"quality": "high"},
                is_default=True,
                verification_status="passed",
            ),
            AiModelConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                name="质检模型",
                provider_preset="openai",
                protocol="openai_compatible",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="gpt-4o-mini",
                api_key_ciphertext=secret_crypto.encrypt("ai-secret-2"),
                parameters_json={},
                is_default=False,
                verification_status="passed",
            ),
        ]
    )
    ref_paths = [
        ("style-modern-minimal", "living", 1, "a" * 64, "active"),
        ("style-modern-minimal", "living", 2, "b" * 64, "draft"),
    ]
    for template_id, room_family, rev, digest, ref_status in ref_paths:
        obj_path = (
            f"style-references/{DEFAULT_TENANT_ID}/{template_id}/{room_family}/"
            f"r{rev}-{digest[:16]}.png"
        )
        storage.objects[obj_path] = f"png-{rev}".encode()
        db.add(
            db_models.StyleReferenceAsset(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                style_template_id=template_id,
                room_family=room_family,
                object_path=obj_path,
                content_hash=digest,
                mime_type="image/png",
                width=1024,
                height=768,
                byte_size=len(storage.objects[obj_path]),
                revision=rev,
                status=ref_status,
                source_name=f"ref-{rev}.png",
            )
        )
    db.commit()


def test_dry_run_reports_counts_without_mutating_db_or_storage(db_session: Session) -> None:
    storage = _FakeStorage()
    _seed_source_data(db_session, storage)

    report = clone_tenant_render_config(
        db_session,
        storage,
        source_tenant_ref=DEFAULT_TENANT_ID,
        target_tenant_ref=TARGET_TENANT_CODE,
        apply=False,
    )

    assert report.mode == "dry-run"
    assert report.target_tenant_id == TARGET_TENANT_ID
    assert report.admin_configs_copied == ["kujiale", "quota", "wechat"]
    assert report.ai_models_copied == ["主渲染模型", "质检模型"]
    assert report.style_references_copied == 2
    assert report.objects_copied == 0
    assert storage.copy_calls == []
    assert (
        db_session.scalars(
            select(db_models.AdminConfig).where(db_models.AdminConfig.tenant_id == TARGET_TENANT_ID)
        ).all()
        == []
    )


def test_apply_clones_all_items_and_is_idempotent(db_session: Session) -> None:
    storage = _FakeStorage()
    _seed_source_data(db_session, storage)

    first = clone_tenant_render_config(
        db_session,
        storage,
        source_tenant_ref=DEFAULT_TENANT_ID,
        target_tenant_ref=TARGET_TENANT_CODE,
        apply=True,
    )

    assert first.mode == "apply"
    assert first.admin_configs_copied == ["kujiale", "quota", "wechat"]
    assert first.ai_models_copied == ["主渲染模型", "质检模型"]
    assert first.style_references_copied == 2
    assert first.objects_copied == 2
    assert len(storage.copy_calls) == 2

    target_cfgs = {
        row.key: row
        for row in db_session.scalars(
            select(db_models.AdminConfig).where(db_models.AdminConfig.tenant_id == TARGET_TENANT_ID)
        ).all()
    }
    assert set(target_cfgs) == {"kujiale", "quota", "wechat"}
    assert secret_crypto.decrypt(target_cfgs["wechat"].value_json["wechat_app_secret"]) == (
        "wx-src-secret"
    )

    target_models = db_session.scalars(
        select(AiModelConfig).where(AiModelConfig.tenant_id == TARGET_TENANT_ID)
    ).all()
    assert len(target_models) == 2
    defaults = [m for m in target_models if m.is_default]
    assert len(defaults) == 1 and defaults[0].name == "主渲染模型"
    assert secret_crypto.decrypt(defaults[0].api_key_ciphertext) == "ai-secret-1"

    target_refs = db_session.scalars(
        select(db_models.StyleReferenceAsset).where(
            db_models.StyleReferenceAsset.tenant_id == TARGET_TENANT_ID
        )
    ).all()
    assert len(target_refs) == 2
    assert all(
        ref.object_path.startswith(f"style-references/{TARGET_TENANT_ID}/")
        for ref in target_refs
    )
    assert all(ref.object_path in storage.objects for ref in target_refs)

    # 再次执行完全幂等
    second = clone_tenant_render_config(
        db_session,
        storage,
        source_tenant_ref=DEFAULT_TENANT_ID,
        target_tenant_ref=TARGET_TENANT_CODE,
        apply=True,
    )
    assert second.admin_configs_copied == []
    assert second.admin_configs_skipped == ["kujiale", "quota", "wechat"]
    assert second.ai_models_copied == []
    assert second.ai_models_skipped == ["主渲染模型", "质检模型"]
    assert second.style_references_copied == 0
    assert second.style_references_skipped == 2
    assert second.objects_copied == 0
    assert len(storage.copy_calls) == 2


def test_overwrite_configs_updates_existing_admin_config(db_session: Session) -> None:
    storage = _FakeStorage()
    _seed_source_data(db_session, storage)
    db_session.add(
        db_models.AdminConfig(
            id=str(uuid4()),
            tenant_id=TARGET_TENANT_ID,
            key="quota",
            value_json={"daily_free_quota": 1},
        )
    )
    db_session.commit()

    report = clone_tenant_render_config(
        db_session,
        storage,
        source_tenant_ref=DEFAULT_TENANT_ID,
        target_tenant_ref=TARGET_TENANT_CODE,
        apply=True,
        overwrite_configs=True,
    )

    assert report.admin_configs_overwritten == ["quota"]
    row = db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == TARGET_TENANT_ID,
            db_models.AdminConfig.key == "quota",
        )
    )
    assert row is not None and row.value_json == {"daily_free_quota": 5}


def test_downgrades_default_model_and_excess_active_references(db_session: Session) -> None:
    storage = _FakeStorage()
    _seed_source_data(db_session, storage)
    db_session.add(
        AiModelConfig(
            id=str(uuid4()),
            tenant_id=TARGET_TENANT_ID,
            name="已有默认模型",
            provider_preset="wanxiang",
            protocol="ali_multimodal",
            endpoint_mode="base_url",
            endpoint="https://api.example.com/v1",
            model_id="wan2.7-image-pro",
            api_key_ciphertext=secret_crypto.encrypt("existing-key"),
            parameters_json={},
            is_default=True,
            verification_status="passed",
        )
    )
    for rev in (1, 2, 3):
        db_session.add(
            db_models.StyleReferenceAsset(
                id=str(uuid4()),
                tenant_id=TARGET_TENANT_ID,
                style_template_id="style-modern-minimal",
                room_family="living",
                object_path=(
                    f"style-references/{TARGET_TENANT_ID}/style-modern-minimal/living/r{rev}-existing.png"
                ),
                content_hash=f"{rev}" * 64,
                mime_type="image/png",
                width=1024,
                height=768,
                byte_size=10,
                revision=rev,
                status="active",
            )
        )
    db_session.commit()

    report = clone_tenant_render_config(
        db_session,
        storage,
        source_tenant_ref=DEFAULT_TENANT_ID,
        target_tenant_ref=TARGET_TENANT_CODE,
        apply=True,
    )

    assert report.ai_models_default_downgraded == ["主渲染模型"]
    assert report.style_references_downgraded_to_draft == 1
    cloned_default = db_session.scalar(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == TARGET_TENANT_ID,
            AiModelConfig.name == "主渲染模型",
        )
    )
    assert cloned_default is not None and cloned_default.is_default is False


def test_storage_copy_failure_rolls_back_db_and_cleans_copied_objects(db_session: Session) -> None:
    storage = _FakeStorage(fail_on_call=2)
    _seed_source_data(db_session, storage)

    with pytest.raises(RuntimeError, match="simulated storage copy failure"):
        clone_tenant_render_config(
            db_session,
            storage,
            source_tenant_ref=DEFAULT_TENANT_ID,
            target_tenant_ref=TARGET_TENANT_CODE,
            apply=True,
        )

    assert len(storage.deleted_paths) == 1
    assert storage.deleted_paths[0].startswith(f"style-references/{TARGET_TENANT_ID}/")
    assert (
        db_session.scalars(
            select(db_models.AdminConfig).where(db_models.AdminConfig.tenant_id == TARGET_TENANT_ID)
        ).all()
        == []
    )
    assert (
        db_session.scalars(
            select(db_models.StyleReferenceAsset).where(
                db_models.StyleReferenceAsset.tenant_id == TARGET_TENANT_ID
            )
        ).all()
        == []
    )


def test_rejects_invalid_source_or_target_tenants(db_session: Session) -> None:
    storage = _FakeStorage()
    with pytest.raises(ValueError, match="未找到租户"):
        clone_tenant_render_config(
            db_session, storage, source_tenant_ref=DEFAULT_TENANT_ID, target_tenant_ref="missing"
        )
    with pytest.raises(ValueError, match="不能相同"):
        clone_tenant_render_config(
            db_session,
            storage,
            source_tenant_ref=DEFAULT_TENANT_ID,
            target_tenant_ref=DEFAULT_TENANT_ID,
        )

    target = db_session.get(Tenant, TARGET_TENANT_ID)
    assert target is not None
    target.status = "disabled"
    db_session.commit()
    with pytest.raises(ValueError, match="未启用"):
        clone_tenant_render_config(
            db_session,
            storage,
            source_tenant_ref=DEFAULT_TENANT_ID,
            target_tenant_ref=TARGET_TENANT_CODE,
        )
