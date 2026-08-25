"""STYLE-COVER-001-P1-b/P1-4：contract migration 删列前 preflight 门禁测试。"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.db import models as db_models  # noqa: E402
from app.db.base import Base  # noqa: E402
from scripts.contract_preflight import _BLOCKING_KEYS, collect_preflight  # noqa: E402


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # 仅建本测试涉及的三张表（R2 已删 cover_reference_asset_id model 列，
    # 故 style_templates 表需手动补回 legacy 列以模拟删列前的生产库）
    Base.metadata.create_all(
        engine,
        tables=[
            db_models.StyleTemplate.__table__,
            db_models.StyleReferenceAsset.__table__,
            db_models.StyleTemplateCoverAsset.__table__,
        ],
    )
    with engine.begin() as conn:
        conn.execute(
            text("ALTER TABLE style_templates ADD COLUMN cover_reference_asset_id VARCHAR(36)")
        )
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _uuid() -> str:
    return str(uuid.uuid4())


def _seed_cover_state(session, *, with_active: bool, hash_match: bool) -> None:
    """种入 style_template + legacy reference + 可选 active cover（真实列名）。"""
    tid = _uuid()
    ref_id = _uuid()
    session.execute(
        text(
            "INSERT INTO style_templates (id, code, name, description, enabled, "
            "prompt_config, active_cover_asset_id, cover_reference_asset_id, "
            "created_at, updated_at) "
            "VALUES (:id, :code, 'n', 'd', 1, '{}', NULL, NULL, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": tid, "code": f"c-{tid[:8]}"},
    )
    session.execute(
        text(
            "INSERT INTO style_reference_assets (id, tenant_id, style_template_id, "
            "room_family, object_path, content_hash, mime_type, width, height, byte_size, "
            "revision, status, created_at, updated_at) "
            "VALUES (:id, 'default', :tid, 'living', 'p', 'h-legacy', 'image/png', "
            "1, 1, 1, 1, 'ready', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": ref_id, "tid": tid},
    )
    active_id = None
    if with_active:
        active_id = _uuid()
        active_hash = "h-legacy" if hash_match else "h-other"
        session.execute(
            text(
                "INSERT INTO style_template_cover_assets (id, style_template_id, "
                "object_path, content_hash, mime_type, width, height, byte_size, "
                "source_type, created_at, updated_at) "
                "VALUES (:id, :tid, :op, :h, 'image/png', 1, 1, 1, 'legacy_backfill', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": active_id, "tid": tid, "op": f"p2-{active_id[:6]}", "h": active_hash},
        )
    session.execute(
        text(
            "UPDATE style_templates SET cover_reference_asset_id = :ref, "
            "active_cover_asset_id = :act WHERE id = :tid"
        ),
        {"ref": ref_id, "act": active_id, "tid": tid},
    )
    session.commit()


def test_preflight_passes_after_backfill_with_legacy_retained(db_session):
    # P1-4：backfill 完成态——legacy FK 保留（双读 fallback）、active 已建、hash 一致。
    # legacy_non_null>0 是信息项，不阻断删列。
    _seed_cover_state(db_session, with_active=True, hash_match=True)
    report = collect_preflight(db_session)
    assert report["legacy_non_null"] == 1  # 信息项，非失败
    assert report["active_pointer_missing"] == 0
    assert report["hash_mismatch"] == 0
    assert not any(report[k] for k in _BLOCKING_KEYS)  # 无阻断项


def test_preflight_fails_when_active_pointer_missing(db_session):
    # backfill 未完成：有 legacy 引用但无 active pointer → 阻断
    _seed_cover_state(db_session, with_active=False, hash_match=True)
    report = collect_preflight(db_session)
    assert report["active_pointer_missing"] == 1


def test_preflight_fails_on_hash_mismatch(db_session):
    # active 与 legacy content_hash 不一致 → 阻断
    _seed_cover_state(db_session, with_active=True, hash_match=False)
    report = collect_preflight(db_session)
    assert report["hash_mismatch"] == 1
