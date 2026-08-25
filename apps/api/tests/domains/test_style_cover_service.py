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
    COVER_RETENTION_DAYS,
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
        self.mtimes: dict[str, datetime] = {}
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
        self.mtimes[path] = datetime.now(UTC)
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
        self.mtimes.pop(path, None)

    def list_object_stats(self, prefix: str) -> list[tuple[str, datetime]]:
        from datetime import UTC as _UTC

        base = prefix.rstrip("/") + "/"
        return [
            (p, self.mtimes.get(p, datetime.now(_UTC))) for p in self.objects if p.startswith(base)
        ]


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


def test_gc_reactivation_race_preserves_reactivated_asset(db_session, template_id):
    # P2-4：模拟 GC 候选加载后、删除前资产被重新激活的竞态。原子条件 DELETE 的
    # NOT EXISTS 子查询在删除瞬间命中 active 引用 → 影响 0 行 → 不删行也不删对象，
    # 且不会 SET NULL 刚设置的 active pointer。
    storage = _MemoryStorage()
    svc = _svc(db_session, storage)
    r1 = _set(svc, template_id, (8, 8, 8), None)
    db_session.commit()
    template = db_session.get(db_models.StyleTemplate, template_id)
    old = db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id)
    # 先真正退役（指针切走），成为 GC 候选
    template.active_cover_asset_id = None
    old.retired_at = datetime.now(UTC) - timedelta(days=30)
    db_session.commit()
    # GC 候选已确定，但删除瞬间该资产被重新激活（并发 set_cover 指回）
    template.active_cover_asset_id = old.id
    db_session.commit()
    gc = StyleCoverGarbageCollector(db_session, storage, retention_days=7)
    report = gc.collect()
    # 行未被删除（CAS 命中 re-activation），对象保留，active pointer 未被清掉
    assert report["deleted"] == 0
    assert report["skipped_active"] == 1
    assert r1.object_path in storage.objects
    assert db_session.get(db_models.StyleTemplateCoverAsset, old.id) is not None
    assert db_session.get(db_models.StyleTemplate, template_id).active_cover_asset_id == old.id


def test_set_cover_after_retired_gc_rewrite_keeps_pointer_valid(
    db_session, db_session_factory, template_id
):
    # P1-a 端到端闭环：retired 资产被 GC 删除行+对象后，set_cover 复用同 hash 建
    # 新 asset 行；持模板锁后的重 stat 发现对象缺失 → 重写，active pointer 指向
    # 存在对象而非 404。覆盖"GC 插入到第二次 stat 与 asset 查询之间"的交错结果。
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session, storage=storage, audit_session_factory=db_session_factory
    )
    color = (8, 8, 8)
    r1 = _set(svc, template_id, color, None)
    db_session.commit()
    template = db_session.get(db_models.StyleTemplate, template_id)
    old = db_session.get(db_models.StyleTemplateCoverAsset, r1.cover_asset_id)
    # 真正退役（指针切走）并超保留期 → 成为 GC 候选
    template.active_cover_asset_id = None
    old.retired_at = datetime.now(UTC) - timedelta(days=30)
    db_session.commit()
    # GC 删除 retired 行+对象（持模板锁）
    gc = StyleCoverGarbageCollector(db_session, storage, retention_days=7)
    report = gc.collect()
    db_session.commit()
    assert report["deleted"] == 1
    assert r1.object_path not in storage.objects
    # set_cover 复用同 hash：持锁重 stat 发现对象缺失 → 重写，建行，active pointer 有效
    r2 = _set(svc, template_id, color, None)
    db_session.commit()
    assert r2.object_path in storage.objects
    t = db_session.get(db_models.StyleTemplate, template_id)
    assert t.active_cover_asset_id == r2.cover_asset_id
    assert db_session.get(db_models.StyleTemplateCoverAsset, r2.cover_asset_id) is not None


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
        e for e in _audit_events(db_session_factory) if e.action == "style_template.cover.set"
    ]
    results = {e.result for e in events}
    assert "success" in results
    assert "conflict" in results  # 冲突审计未被回滚


def test_clear_cover_not_found_records_failure_audit(db_session, db_session_factory):
    # P2-b：清除封面 404 → 独立事务 failure 审计落库（业务回滚不影响）
    from app.domains.styles.cover_service import StyleCoverNotFoundError

    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    with pytest.raises(StyleCoverNotFoundError):
        svc.clear_cover(
            style_template_id="missing-template",
            expected_cover_content_hash=None,
            identity_user_id="iu-1",
            client_id="admin-web",
            client_type="web",
            trace_id="trace-clear",
        )
    db_session.rollback()
    events = [
        e for e in _audit_events(db_session_factory)
        if e.action == "style_template.cover.clear"
    ]
    assert len(events) == 1
    assert events[0].result == "failure"
    assert events[0].error_code == "style_template_not_found"
    assert events[0].target_id == "missing-template"


def test_orphan_object_retained_then_gc_on_template_not_found(db_session, db_session_factory):
    # P1-2：模板不存在 → 本次新建对象**不做同步删除**（避免误删并发胜者同 hash 对象），
    # 由并发安全 GC 的 object-only 孤儿对账回收。
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    from app.domains.styles.cover_service import StyleCoverNotFoundError

    with pytest.raises(StyleCoverNotFoundError):
        _set(svc, "missing-template", (11, 11, 11), None)
    # 不同步删除：孤儿对象仍存在
    assert len(storage.objects) == 1
    orphan_path = next(iter(storage.objects.keys()))
    # 回溯 mtime 使其超过保留期，GC 孤儿对账可回收
    storage.mtimes[orphan_path] = datetime.now(UTC) - timedelta(days=COVER_RETENTION_DAYS + 1)
    gc = StyleCoverGarbageCollector(db_session=db_session, storage=storage)
    report = gc.collect()
    assert report["orphan_deleted"] == 1
    assert storage.objects == {}


def test_gc_skips_orphan_reused_by_concurrent_set_cover(
    db_session, db_session_factory, template_id
):
    # P1-c：孤儿对象被并发 set_cover 复用（同 hash → stat 复用，不刷新 mtime）。
    # 真实竞态：asset 行在 GC 收集 known_paths 之后、删除前才建。GC 持模板锁
    # 重验命中新建 asset 行引用 → 跳过删除，active pointer 不指向不存在对象。
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    from app.domains.styles.cover_service import StyleCoverNotFoundError

    color = (21, 22, 23)
    # 制造孤儿：对不存在模板 set_cover → 对象残留、DB 无行
    with pytest.raises(StyleCoverNotFoundError):
        _set(svc, "missing-t2", color, None)
    db_session.rollback()
    assert len(storage.objects) == 1
    orphan_path = next(iter(storage.objects.keys()))

    # 把孤儿对象重挂到真实模板路径（模拟并发 set_cover 复用同一 hash）
    reused_path = f"style-covers/{template_id}/{orphan_path.split('/')[2]}"
    storage.objects[reused_path] = storage.objects.pop(orphan_path)
    storage.metadata[reused_path] = storage.metadata.pop(orphan_path)
    # 孤儿 mtime 已超保留期（GC 候选）；复用不刷新 mtime
    storage.mtimes[reused_path] = datetime.now(UTC) - timedelta(days=COVER_RETENTION_DAYS + 1)

    # 交错钩子：known_paths 收集后，另一 session 并发 set_cover 复用并建 active 行
    def reuse_orphan():
        s2 = db_session_factory()
        try:
            svc2 = StyleCoverService(
                db_session=s2, storage=storage, audit_session_factory=db_session_factory
            )
            svc2.set_cover(
                style_template_id=template_id,
                image_base64=_png(color),
                mime_type="image/png",
                expected_cover_content_hash=None,
                source_name=None,
                source_url=None,
                license_name="内部授权",
                identity_user_id="iu-1",
                client_id="admin-web",
                client_type="web",
                trace_id="t-reuse",
            )
            s2.commit()
        finally:
            s2.close()

    gc = StyleCoverGarbageCollector(
        db_session=db_session, storage=storage, orphan_known_paths_hook=reuse_orphan
    )
    report = gc.collect()
    # 持锁重验命中并发建的 asset 行 → 不删正在复用对象
    assert reused_path in storage.objects
    assert report["orphan_deleted"] == 0
    template = db_session.get(db_models.StyleTemplate, template_id)
    assert template.active_cover_asset_id is not None


def test_orphan_object_retained_on_conflict_then_gc(db_session, db_session_factory, template_id):
    # P1-2：CAS 冲突 → 新建对象不同步删除；胜者对象保留，冲突孤儿由 GC 回收
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session,
        storage=storage,
        audit_session_factory=db_session_factory,
    )
    r1 = _set(svc, template_id, (12, 12, 12), None)
    db_session.commit()
    with pytest.raises(StyleCoverConflictError):
        _set(svc, template_id, (13, 13, 13), None)  # 新对象 + stale expected
    # 胜者对象与冲突孤儿均保留（无同步删除）
    assert r1.object_path in storage.objects
    assert len(storage.objects) == 2
    orphan = next(p for p in storage.objects if p != r1.object_path)
    storage.mtimes[orphan] = datetime.now(UTC) - timedelta(days=COVER_RETENTION_DAYS + 1)
    gc = StyleCoverGarbageCollector(db_session=db_session, storage=storage)
    report = gc.collect()
    assert report["orphan_deleted"] == 1
    # 胜者封面不受影响（未被误删）
    assert r1.object_path in storage.objects
    assert len(storage.objects) == 1


def test_failure_audit_on_validation_and_storage(db_session, db_session_factory, template_id):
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
            style_template_id=template_id,
            image_base64=_png((1, 2, 3)),
            mime_type="image/png",
            expected_cover_content_hash=None,
            source_name=None,
            source_url=None,
            license_name=None,
            identity_user_id=None,
            client_id="c",
            client_type="web",
            trace_id="t",
        )
    # storage 失败
    storage.fail_put = True
    with pytest.raises(StyleCoverStorageError):
        _set(svc, template_id, (2, 3, 4), None)
    events = [
        e
        for e in _audit_events(db_session_factory)
        if e.action == "style_template.cover.set" and e.result == "failure"
    ]
    codes = {e.error_code for e in events}
    assert "style_cover_validation_failed" in codes
    assert "style_cover_storage_failed" in codes


def test_set_cover_restats_and_rewrites_after_gc_deletes_orphan(
    db_session, db_session_factory, template_id
):
    # P1-5（GC 先获锁顺序）：孤儿对象已存在（mtime 超期）。set_cover 步 1 stat 复用
    # 该孤儿；随后 GC 先获模板锁、删除对象；set_cover 持锁后建 asset 行前重 stat
    # 发现对象缺失 → 重写，active pointer 指向存在对象而非 404。
    storage = _MemoryStorage()
    svc = StyleCoverService(
        db_session=db_session, storage=storage, audit_session_factory=db_session_factory
    )
    from app.domains.styles.cover_service import StyleCoverNotFoundError

    color = (31, 32, 33)
    # 制造孤儿（对不存在模板 set_cover → 对象残留、DB 无行）
    with pytest.raises(StyleCoverNotFoundError):
        _set(svc, "missing-t3", color, None)
    db_session.rollback()
    assert len(storage.objects) == 1
    orphan_path = next(iter(storage.objects.keys()))
    # 重挂到真实模板路径（set_cover 将 stat 复用同 hash 对象）
    reused_path = f"style-covers/{template_id}/{orphan_path.split('/')[2]}"
    storage.objects[reused_path] = storage.objects.pop(orphan_path)
    storage.metadata[reused_path] = storage.metadata.pop(orphan_path)
    storage.mtimes[reused_path] = datetime.now(UTC) - timedelta(days=COVER_RETENTION_DAYS + 1)

    # 钩子：模拟 GC 在 set_cover 步 1（复用孤儿对象）完成、持锁重 stat 之前删除对象。
    # 每次 _put_or_reuse_object 含 2 次 stat（探测+校验），步 1 用掉第 1、2 次；
    # 在第 2 次（步 1 校验 stat）返回后删除对象，持锁后的重 stat 将发现缺失并重写。
    original_stat = storage.stat_object
    state = {"calls": 0}

    def stat_then_gc_delete(path):
        result = original_stat(path)
        state["calls"] += 1
        if state["calls"] == 2 and path == reused_path:
            # 模拟 GC 先获锁删除了孤儿对象（在步 1 校验通过之后）
            storage.objects.pop(reused_path, None)
            storage.metadata.pop(reused_path, None)
            storage.mtimes.pop(reused_path, None)
        return result

    storage.stat_object = stat_then_gc_delete

    r = _set(svc, template_id, color, None)
    db_session.commit()
    # 重 stat 发现缺失后已重写 → 对象存在、active pointer 有效
    assert reused_path in storage.objects
    assert r.object_path == reused_path
    template = db_session.get(db_models.StyleTemplate, template_id)
    assert template.active_cover_asset_id is not None
