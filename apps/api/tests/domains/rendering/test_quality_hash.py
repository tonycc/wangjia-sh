"""质量 hash 公共约定测试(阶段 B1 / Task B1.6,计划 B1.6 装配统一项 1/2)。

钉住的约定:

- ``canonical_json_sha256`` 是全链唯一 canonical JSON SHA-256 helper:
  UTF-8 原文(ensure_ascii=False)+ 递归键字典序 + 紧凑分隔符,与
  ``compute_report_hash`` 的序列化规则完全同源(§5.2 规则 1/2/6)。
  q0_input / q1_technical / q2_artifacts 不得再各自维护私有副本;
  非 ASCII 载荷是判别用例(旧私有 helper 用 ensure_ascii 默认 True,
  对非 ASCII 值会产出不同 hash,本测试锁死收敛后的单一语义);
- ``derive_quality_input_hash``:DB 行 ``input_hash``(唯一键分量)从
  ``report.input_hashes`` 按 ``INPUT_HASH_FIELDS`` 固定顺序派生——
  canonical 序列化 {"field": value}(缺省分量空串占位)后 SHA-256。
  派生顺序文档化:字段顺序即 ``INPUT_HASH_FIELDS`` 声明顺序,
  不是字典序(两者在 v1 词表下恰好不同,锁死防漂移);
- ``QualityReportService.save_report``:``input_hash`` 只能由报告所载
  同一组输入 hash 派生——调用方传入与派生值不符的组合 hash 直接拒绝
  (唯一键与报告内容脱钩是装配 bug,绝不静默落库)。
"""

import hashlib
import json

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.identity.models import Tenant
from app.domains.rendering.quality_report import (
    DECISION_PASS,
    INPUT_HASH_FIELDS,
    QualityReportV1,
    canonical_json_sha256,
    derive_quality_input_hash,
)
from app.domains.rendering.quality_rules.q0_input import (
    _canonical_json_sha256 as _q0_helper,
)
from app.domains.rendering.quality_rules.q1_technical import (
    _canonical_json_sha256 as _q1_helper,
)
from app.domains.rendering.quality_rules.q2_artifacts import (
    _canonical_json_sha256 as _q2_helper,
)
from app.domains.rendering.quality_service import (
    QualityReportPersistenceError,
    QualityReportService,
)

INPUT_HASHES = {
    "scene_spec_hash": "aa" * 32,
    "camera_hash": "bb" * 32,
    "layout_hash": "cc" * 32,
    "control_bundle_hash": "dd" * 32,
    "asset_content_hash": "ee" * 32,
    "quality_config_hash": "ff" * 32,
}


def _make_report(**overrides) -> QualityReportV1:
    kwargs = {
        "decision": DECISION_PASS,
        "rule_versions": {"q0_reconciliation": "q0-reconciliation-v1"},
        "input_hashes": dict(INPUT_HASHES),
        "metrics": (),
        "issues": (),
    }
    kwargs.update(overrides)
    return QualityReportV1(**kwargs)


def test_canonical_json_sha256_is_utf8_sorted_compact() -> None:
    payload = {"b": "值", "a": [1, {"x": "中"}]}
    expected = hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    assert canonical_json_sha256(payload) == expected
    # 判别用例:非 ASCII 载荷必须走 UTF-8 原文,不是 \uXXXX 转义——
    # 与 compute_report_hash 的 ensure_ascii=False 语义严格一致。
    ascii_escaped = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert canonical_json_sha256(payload) != ascii_escaped


def test_rule_modules_share_the_single_helper() -> None:
    """q0/q1/q2 的模块内别名必须全部指向契约层的同一个函数对象。"""
    assert _q0_helper is canonical_json_sha256
    assert _q1_helper is canonical_json_sha256
    assert _q2_helper is canonical_json_sha256


def test_derive_quality_input_hash_follows_declared_field_order() -> None:
    report = _make_report()
    expected = hashlib.sha256(
        json.dumps(
            {field: INPUT_HASHES[field] for field in INPUT_HASH_FIELDS},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert derive_quality_input_hash(report) == expected


def test_derive_quality_input_hash_missing_component_defaults_empty() -> None:
    subset = {"scene_spec_hash": INPUT_HASHES["scene_spec_hash"]}
    report = _make_report(input_hashes=subset)
    expected = hashlib.sha256(
        json.dumps(
            {field: subset.get(field, "") for field in INPUT_HASH_FIELDS},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert derive_quality_input_hash(report) == expected


def test_derive_quality_input_hash_distinct_inputs_never_collide() -> None:
    changed = dict(INPUT_HASHES)
    changed["asset_content_hash"] = "00" * 32
    assert derive_quality_input_hash(_make_report()) != derive_quality_input_hash(
        _make_report(input_hashes=changed)
    )


# ---------------------------------------------------------------------------
# save_report 派生校验(DB 集成)
# ---------------------------------------------------------------------------


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    event.listens_for(engine, "connect")(
        lambda dbapi_conn, _: dbapi_conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def _seed_scene_asset(db_session: Session) -> tuple[str, str]:
    if db_session.get(Tenant, DEFAULT_TENANT_ID) is None:
        db_session.add(
            Tenant(
                id=DEFAULT_TENANT_ID,
                code=DEFAULT_TENANT_ID,
                name="Quality hash test tenant",
            )
        )
    user = db_models.User(id="user-hash", openid="openid-hash")
    style = db_models.StyleTemplate(
        id="style-hash",
        code="modern_minimal",
        name="现代简约",
        description="d",
        enabled=True,
        prompt_config={},
    )
    job = db_models.RenderJob(
        id="job-hash-1",
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user.id,
        style_template_id=style.id,
    )
    scene = db_models.RenderScene(id="scene-hash-1", render_job_id=job.id, room_type="客厅")
    asset = db_models.RenderAsset(
        id="asset-hash-1",
        render_scene_id=scene.id,
        image_url="https://assets.test/hash.png",
        width=8,
        height=8,
        status="selected",
    )
    db_session.add_all([user, style, job, scene, asset])
    db_session.commit()
    return scene.id, asset.id


def test_save_report_accepts_hash_derived_from_report(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    report = _make_report()
    row = service.save_report(
        report,
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=derive_quality_input_hash(report),
    )
    db_session.commit()
    assert row.input_hash == derive_quality_input_hash(report)


def test_save_report_rejects_hash_not_derived_from_report(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    with pytest.raises(QualityReportPersistenceError, match="derive_quality_input_hash"):
        service.save_report(
            _make_report(),
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            input_hash="99" * 32,
        )
