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
def db_session_factory():
    # StaticPool 共享连接：独立审计事务（P2-1）与业务 session 可见同一内存库
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory


@pytest.fixture
def db_session(db_session_factory) -> Session:
    session = db_session_factory()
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


def _audit_events(factory):
    from app.domains.identity.models import IdentityAuditEvent

    s = factory()
    try:
        return s.scalars(select(IdentityAuditEvent)).all()
    finally:
        s.close()


def test_conflict_audit_persists_via_isolated_transaction(
    db_session, db_session_factory, template_id
):
    # P2-1：冲突审计走独立事务，业务 rollback 后审计仍落库
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    _set(svc, template_id, (8, 8, 8), None)
    db_session.commit()
    with pytest.raises(StyleCoverConflictError):
        _set(svc, template_id, (9, 9, 9), None)  # stale expected → conflict
    db_session.rollback()  # 模拟请求级回滚
    events = [
        e for e in _audit_events(db_session_factory)
        if e.action == "style_template.cover.set"
    ]
    results = {e.result for e in events}
    assert "success" in results
    assert "conflict" in results  # 冲突审计未被回滚


def test_orphan_object_compensated_on_template_not_found(
    db_session, db_session_factory
):
    # P2-4：模板不存在 → 本次新建对象被补偿删除，不留 GC 盲区孤儿
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    from app.domains.styles.cover_service import StyleCoverNotFoundError

    with pytest.raises(StyleCoverNotFoundError):
        _set(svc, "missing-template", (11, 11, 11), None)
    # 新建对象已被补偿删除
    assert storage.objects == {}


def test_orphan_object_compensated_on_conflict(
    db_session, db_session_factory, template_id
):
    # P2-4：CAS 冲突 → 本次新建对象被补偿删除
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    r1 = _set(svc, template_id, (12, 12, 12), None)
    db_session.commit()
    before = set(storage.objects.keys())
    with pytest.raises(StyleCoverConflictError):
        _set(svc, template_id, (13, 13, 13), None)  # 新对象 + stale expected
    after = set(storage.objects.keys())
    assert after == before  # 冲突新建对象已补偿，无新增孤儿
    assert r1.object_path in storage.objects  # 原对象保留


def test_failure_audit_on_validation_and_storage(
    db_session, db_session_factory, template_id
):
    # P2-1：图片校验与 storage 失败均记录 failure 审计
    from app.domains.styles.cover_service import StyleCoverValidationError

    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    # license 缺失 → validation failure
    with pytest.raises(StyleCoverValidationError):
        svc.set_cover(
            style_template_id=template_id, image_base64=_png((1, 2, 3)),
            mime_type="image/png", expected_cover_content_hash=None,
            source_name=None, source_url=None, license_name=None,
            identity_user_id=None, client_id="c", client_type="web", trace_id="t",
        )
    # storage 失败
    storage.fail_put = True
    with pytest.raises(StyleCoverStorageError):
        _set(svc, template_id, (2, 3, 4), None)
    events = [
        e for e in _audit_events(db_session_factory)
        if e.action == "style_template.cover.set" and e.result == "failure"
    ]
    codes = {e.error_code for e in events}
    assert "style_cover_validation_failed" in codes
    assert "style_cover_storage_failed" in codes
