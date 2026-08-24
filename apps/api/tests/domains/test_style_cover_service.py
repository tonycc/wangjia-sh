import base64
import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import (
    StorageDownload,
    StorageObject,
    StorageObjectNotFoundError,
    StorageObjectStat,
)
from app.db import models as db_models
from app.db.base import Base
from app.domains.styles.cover_service import (
    StyleCoverConflictError,
    StyleCoverGarbageCollector,
    StyleCoverService,
    StyleCoverStorageError,
)
from app.domains.styles.seed import seed_default_style_templates


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}
        self.metadata: dict[str, dict[str, str]] = {}
        self.fail_put = False

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        del public_read
        if self.fail_put:
            raise RuntimeError("storage down")
        self.objects[path] = (content_type, data)
        self.metadata[path] = dict(metadata or {})
        return StorageObject(
            path=path, url=f"memory://{path}", content_type=content_type, size_bytes=len(data)
        )

    def stat_object(self, path: str) -> StorageObjectStat:
        if path not in self.objects:
            raise StorageObjectNotFoundError(path)
        content_type, data = self.objects[path]
        return StorageObjectStat(
            path=path,
            content_type=content_type,
            size_bytes=len(data),
            metadata=dict(self.metadata.get(path, {})),
        )

    def open_object(self, path: str) -> StorageDownload:
        content_type, data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data), content_type=content_type, content_length=len(data)
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.example/{path}?expires={expires_seconds}"

    def delete_object(self, path: str) -> None:
        self.objects.pop(path, None)
        self.metadata.pop(path, None)


def _png(color=(10, 20, 30)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (320, 256), color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def template_id(db_session: Session) -> str:
    seed_default_style_templates(db_session)
    db_session.commit()
    return db_session.scalars(select(db_models.StyleTemplate.id)).first()


def _svc(db_session, storage) -> StyleCoverService:
    return StyleCoverService(db_session=db_session, storage=storage)


def _set(svc, tid, color, expected):
    return svc.set_cover(
        style_template_id=tid,
        image_base64=_png(color),
        mime_type="image/png",
        expected_cover_content_hash=expected,
        source_name=None,
        source_url=None,
        license_name="内部授权",
        identity_user_id=None,
        client_id="c",
        client_type="web",
        trace_id="t",
    )


def test_storage_write_failure_leaves_db_unchanged(db_session, template_id):
    storage = _MemoryStorage()
    storage.fail_put = True
    svc = _svc(db_session, storage)
    with pytest.raises(StyleCoverStorageError):
        _set(svc, template_id, (1, 1, 1), None)
    db_session.rollback()
    t = db_session.get(db_models.StyleTemplate, template_id)
    assert t.active_cover_asset_id is None
    assert db_session.scalars(select(db_models.StyleTemplateCoverAsset)).all() == []


def test_conflict_does_not_switch_pointer(db_session, template_id):
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    r1 = _set(svc, template_id, (2, 2, 2), None)
    db_session.commit()
    with pytest.raises(StyleCoverConflictError):
        _set(svc, template_id, (3, 3, 3), None)  # stale expected
    db_session.rollback()
    t = db_session.get(db_models.StyleTemplate, template_id)
    assert t.active_cover_asset.content_hash == r1.content_hash


def test_replace_marks_previous_retired_and_reactivation_clears(db_session, template_id):
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    r1 = _set(svc, template_id, (4, 4, 4), None)
    db_session.commit()
    r2 = _set(svc, template_id, (5, 5, 5), r1.content_hash)
    db_session.commit()
    old = db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id)
    new = db_session.get(db_models.StyleTemplateCoverAsset, r2.cover_asset_id)
    assert old.retired_at is not None
    assert new.retired_at is None
    # 重新激活 r1：清 retired，r2 变 retired
    r1b = _set(svc, template_id, (4, 4, 4), r2.content_hash)
    db_session.commit()
    assert r1b.cover_asset_id == r1.cover_asset_id
    db_session.refresh(old)
    db_session.refresh(new)
    assert old.retired_at is None
    assert new.retired_at is not None


def test_gc_deletes_only_retired_past_retention(db_session, template_id):
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    r1 = _set(svc, template_id, (6, 6, 6), None)
    db_session.commit()
    _set(svc, template_id, (7, 7, 7), r1.content_hash)
    db_session.commit()
    old = db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id)
    # 未到保留期：不删
    now = datetime.now(UTC)
    old.retired_at = now - timedelta(days=1)
    db_session.commit()
    gc = StyleCoverGarbageCollector(db_session, storage, retention_days=7, now=now)
    report = gc.collect()
    assert report["deleted"] == 0
    assert r1.object_path in storage.objects
    # 超过保留期：删除对象与行
    old.retired_at = now - timedelta(days=8)
    db_session.commit()
    report = gc.collect()
    assert report["deleted"] == 1
    assert r1.object_path not in storage.objects
    assert db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id) is None


def test_gc_skips_reactivated_asset(db_session, template_id):
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    r1 = _set(svc, template_id, (8, 8, 8), None)
    db_session.commit()
    old = db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id)
    # 人为置 retired 但仍是 active（并发指针切回场景）：GC 必须重验跳过
    old.retired_at = datetime.now(UTC) - timedelta(days=30)
    db_session.commit()
    gc = StyleCoverGarbageCollector(db_session, storage, retention_days=7)
    report = gc.collect()
    assert report["skipped_active"] == 1
    assert r1.object_path in storage.objects
    assert db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id) is not None


def test_audit_event_written(db_session, template_id):
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    _set(svc, template_id, (9, 9, 9), None)
    db_session.commit()
    events = db_session.scalars(
        select(db_models.IdentityAuditEvent).where(
            db_models.IdentityAuditEvent.action == "style_template.cover.set"
        )
    ).all()
    assert len(events) == 1
    assert events[0].result == "success"
    assert events[0].target_id == template_id
    assert events[0].subject_scope == "platform"


def test_cover_asset_isolated_from_ai_reference_selection(db_session, template_id):
    """#8 §9 隔离不变量：全局封面不进入 style_reference_assets 查询/AI eligibility。"""
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    _set(svc, template_id, (11, 11, 11), None)
    db_session.commit()
    # cover asset 表与 reference asset 表完全分离
    cover_rows = db_session.scalars(select(db_models.StyleTemplateCoverAsset)).all()
    ref_rows = db_session.scalars(select(db_models.StyleReferenceAsset)).all()
    assert len(cover_rows) == 1
    assert len(ref_rows) == 0
    # StyleReferenceAsset 表没有任何指向 cover object_path 的行
    cover_path = cover_rows[0].object_path
    leak = db_session.scalars(
        select(db_models.StyleReferenceAsset).where(
            db_models.StyleReferenceAsset.object_path == cover_path
        )
    ).all()
    assert leak == []
