"""RenderQualityReport 持久化测试(阶段 B1 / Task B1.2,设计 §5.1/§5.4)。

覆盖计划 B1.2 验收项:
- 表结构:唯一约束、索引、ON DELETE RESTRICT 外键;
- 删除语义:被报告引用的 asset/scene/attempt 不能被删除(FK 拒绝),ORM 层
  父对象 delete 不得级联删报告;
- save_report 幂等:唯一键相同 → 返回已有行;唯一键相同但 report_hash 不同 →
  判为确定性违规,显式报错,绝不覆盖;
- 租户隔离:查询按 tenant_id 过滤,跨租户读返回 None;
- insert-only:service 只暴露 save/get/attach,不存在 update 路径;
- provenance 条件更新:content hash 匹配才写,按 report id 去重并保留既有键;
- round-trip:QualityReportV1 → 落库 → 重读 → 重建契约相等,report_hash 一致;
- B1 不变量:source_attempt_id 非空即拒绝(B2 才开放,§4.1)。
"""

import pytest
from sqlalchemy import (
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    create_engine,
    event,
    func,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.identity.models import Tenant
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    INPUT_HASH_FIELDS,
    MODE_SHADOW,
    POLICY_VERSION_Q0_Q2_SHADOW_V1,
    QUALITY_REPORT_SCHEMA_VERSION,
    REPORT_TYPE_DETERMINISTIC,
    SEVERITY_ERROR,
    QualityIssueV1,
    QualityMetricV1,
    QualityReportV1,
    compute_report_hash,
    derive_quality_input_hash,
)
from app.domains.rendering.quality_service import (
    QualityReportConflictError,
    QualityReportOwnershipError,
    QualityReportPersistenceError,
    QualityReportService,
    report_from_row,
)
from app.domains.rendering.recovery_contracts import RecoveryDecisionV1
from app.domains.rendering.recovery_service import RecoveryDecisionError, RecoveryDecisionService
from app.domains.rendering.semantic_quality import SemanticQualityReportV1

OTHER_TENANT_ID = "tenant-other"

INPUT_HASHES = {
    "scene_spec_hash": "aa" * 32,
    "camera_hash": "bb" * 32,
    "layout_hash": "cc" * 32,
    "control_bundle_hash": "dd" * 32,
    "asset_content_hash": "ee" * 32,
    "quality_config_hash": "ff" * 32,
}
def _combined_input_hash(input_hashes: dict[str, str]) -> str:
    """唯一键上的 input_hash(B1.6 钉住):只能从报告所载输入派生。

    测试同样走契约模块的公共派生函数——锁死「唯一键组合 hash 只能由
    report.input_hashes 按 INPUT_HASH_FIELDS 声明顺序派生」的约定。
    """
    return derive_quality_input_hash(
        QualityReportV1(
            decision=DECISION_PASS, rule_versions={}, input_hashes=dict(input_hashes)
        )
    )


COMBINED_INPUT_HASH = _combined_input_hash(INPUT_HASHES)

RUNTIME_VERSION = {"python": "3.13.5", "quality_worker": "b1-shadow"}


def _make_report(**overrides) -> QualityReportV1:
    kwargs = {
        "decision": DECISION_PASS,
        "rule_versions": {
            "q0_reconciliation": "q0-reconciliation-v1",
            "q1_technical": "q1-technical-v1",
            "q2_artifacts": "q2-artifacts-v1",
        },
        "input_hashes": dict(INPUT_HASHES),
        "metrics": (
            QualityMetricV1(name="brightness_mean", value=0.512345678),
            QualityMetricV1(
                name="highlight_clip_ratio",
                value=0.12,
                decision=DECISION_PASS,
                threshold=0.25,
            ),
        ),
        "issues": (),
    }
    kwargs.update(overrides)
    return QualityReportV1(**kwargs)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    # SQLite 默认不强制外键;ON DELETE RESTRICT 的行为断言必须打开 PRAGMA,
    # 与 postgres 线上语义对齐。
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


def _seed_scene_asset(db_session: Session, *, asset_id: str = "asset-q-1") -> tuple[str, str]:
    """最小父链:user → job → scene → asset(quality report 的外键目标)。"""
    tenant = Tenant(
        id=DEFAULT_TENANT_ID,
        code=DEFAULT_TENANT_ID,
        name="Quality persistence test tenant",
    )
    user = db_models.User(id="user-q", openid="openid-q")
    style = db_models.StyleTemplate(
        id="style-q",
        code="modern_minimal",
        name="现代简约",
        description="d",
        enabled=True,
        prompt_config={},
    )
    job = db_models.RenderJob(
        id="job-q-1",
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user.id,
        style_template_id=style.id,
    )
    scene = db_models.RenderScene(id="scene-q-1", render_job_id=job.id, room_type="客厅")
    asset = db_models.RenderAsset(
        id=asset_id,
        render_scene_id=scene.id,
        image_url="https://assets.test/q.png",
        width=8,
        height=8,
        status="selected",
        content_hash="ab" * 32,
        provenance_manifest_json={
            "renderer": {"model": "gpt-image-2"},
            "quality_reports": [
                {
                    "id": "report-legacy",
                    "type": REPORT_TYPE_DETERMINISTIC,
                    "schema_version": QUALITY_REPORT_SCHEMA_VERSION,
                    "policy_version": "q0-q2-shadow-v0",
                    "report_hash": "00" * 32,
                    "decision": DECISION_PASS,
                }
            ],
        },
    )
    db_session.add_all([tenant, user, style, job, scene, asset])
    db_session.commit()
    return scene.id, asset.id


def _save_default(service: QualityReportService, scene_id: str, asset_id: str):
    return service.save_report(
        _make_report(),
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=COMBINED_INPUT_HASH,
        runtime_version_json=dict(RUNTIME_VERSION),
    )


def _recovery_decision() -> RecoveryDecisionV1:
    return RecoveryDecisionV1(
        policy_version="recovery-v1", mode="plan_only", action="ACCEPT_PRIMARY", scope="none",
        source_asset_content_hash="ab" * 32, generation_attempts_used=1,
        repair_attempts_used=0, projected_cost_fen=0, budget_remaining_fen=0,
        reason_code="no_blocking_issue",
    )


def _q3_report(*, decision: str, unknown_reason: str | None = None) -> SemanticQualityReportV1:
    return SemanticQualityReportV1(
        room_type_match=True,
        visible_opening_recall=1.0,
        unexpected_opening_count=0,
        opening_position_match=True,
        core_furniture_recall=1.0,
        furniture_position_match=True,
        camera_composition_match=True,
        wireframe_or_placeholder_detected=False,
        severe_structure_drift=False,
        aesthetic_score=0.8,
        confidence=0.9,
        issues=(),
        decision=decision,
        unknown_reason=unknown_reason,
    )


def _seed_quality_vlm_attempts(db_session: Session, scene_id: str) -> tuple[str, str, str]:
    attempt_ids = ("attempt-q3-1", "attempt-q3-2", "attempt-q3-3")
    db_session.add_all(
        db_models.RenderAttempt(
            id=attempt_id,
            render_scene_id=scene_id,
            attempt_type="quality_vlm",
            attempt_no=index,
            status="FAILED" if index != 2 else "SUCCEEDED",
        )
        for index, attempt_id in enumerate(attempt_ids, start=1)
    )
    db_session.commit()
    return attempt_ids


# ---------------------------------------------------------------------------
# 表结构:唯一约束、索引、外键定义(元数据层断言,不依赖具体方言)
# ---------------------------------------------------------------------------


def test_render_quality_reports_table_shape() -> None:
    table = Base.metadata.tables["render_quality_reports"]

    for name in {
        "id",
        "tenant_id",
        "render_scene_id",
        "render_asset_id",
        "report_type",
        "schema_version",
        "policy_version",
        "mode",
        "decision",
        "input_hash",
        "input_hashes_json",
        "report_hash",
        "rule_versions_json",
        "metrics_json",
        "issues_json",
        "source_attempt_id",
        "runtime_version_json",
        "created_at",
    }:
        assert name in table.columns, f"缺列 {name}"

    assert table.columns["tenant_id"].nullable is False
    assert table.columns["render_scene_id"].nullable is False
    assert table.columns["render_asset_id"].nullable is False
    assert table.columns["report_hash"].nullable is False
    assert table.columns["source_attempt_id"].nullable is True
    # insert-only 表:只有 created_at,不携带 updated_at
    assert "updated_at" not in table.columns


def test_render_quality_reports_unique_constraint() -> None:
    table = Base.metadata.tables["render_quality_reports"]
    unique_columns = {
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert (
        "render_asset_id",
        "report_type",
        "schema_version",
        "policy_version",
        "input_hash",
    ) in unique_columns


def test_render_quality_reports_indexes() -> None:
    table = Base.metadata.tables["render_quality_reports"]
    index_columns = {
        index.name: tuple(column.name for column in index.columns)
        for index in table.indexes
        if isinstance(index, Index)
    }
    assert index_columns["ix_render_quality_reports_tenant_scene"] == (
        "tenant_id",
        "render_scene_id",
    )
    assert index_columns["ix_render_quality_reports_report_hash"] == ("report_hash",)


def test_render_quality_reports_foreign_keys_restrict() -> None:
    table = Base.metadata.tables["render_quality_reports"]
    fk_by_column: dict[str, str] = {}
    for constraint in table.constraints:
        if not isinstance(constraint, ForeignKeyConstraint):
            continue
        for element in constraint.elements:
            fk_by_column[element.parent.name] = (
                f"{element.column.table.name}.{element.column.name}:{element.ondelete}"
            )

    # 设计 §5.1:tenant/scene/asset/attempt 外键 ON DELETE RESTRICT(有报告引用的
    # 父记录不能硬删除)。
    assert fk_by_column["tenant_id"] == "tenants.id:RESTRICT"
    assert fk_by_column["render_scene_id"] == "render_scenes.id:RESTRICT"
    assert fk_by_column["render_asset_id"] == "render_assets.id:RESTRICT"
    assert fk_by_column["source_attempt_id"] == "render_attempts.id:RESTRICT"


def test_recovery_decision_is_idempotent_and_links_reports(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    report = _save_default(QualityReportService(db_session), scene_id, asset_id)
    db_session.commit()
    service = RecoveryDecisionService(db_session)
    kwargs = dict(policy_hash="11" * 32, tenant_id=DEFAULT_TENANT_ID, render_scene_id=scene_id,
                  source_asset_id=asset_id, report_ids=(report.id,), provenance_json={"v": 1})
    first = service.save(_recovery_decision(), **kwargs)
    db_session.commit()
    assert service.save(_recovery_decision(), **kwargs).id == first.id
    link_count = db_session.scalar(
        select(func.count()).select_from(db_models.RenderRecoveryDecisionReport)
    )
    assert link_count == 1


def test_recovery_decision_rejects_report_from_other_candidate(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    other_asset_id = "asset-q-2"
    db_session.add(
        db_models.RenderAsset(
            id=other_asset_id, render_scene_id=scene_id, image_url="https://assets.test/q2.png",
            width=8, height=8, status="candidate", content_hash="cd" * 32,
        )
    )
    db_session.commit()
    report = _save_default(QualityReportService(db_session), scene_id, other_asset_id)
    db_session.commit()
    with pytest.raises(RecoveryDecisionError):
        RecoveryDecisionService(db_session).save(
            _recovery_decision(), policy_hash="11" * 32, tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=scene_id,
            source_asset_id=asset_id,
            report_ids=(report.id,),
            provenance_json={},
        )


def test_no_delete_cascade_on_relationships() -> None:
    """设计 §5.1 硬要求:ORM relationship 两侧都不得配置删除级联。"""
    for rel in db_models.RenderQualityReport.__mapper__.relationships:
        assert "delete" not in rel.cascade, f"report 侧 relationship {rel.key} 不得级联删除"
        assert "delete-orphan" not in rel.cascade
    for parent in (db_models.RenderScene, db_models.RenderAsset, db_models.RenderAttempt):
        for rel in parent.__mapper__.relationships:
            assert "delete-orphan" not in rel.cascade
            if rel.mapper.class_ is db_models.RenderQualityReport:
                assert "delete" not in rel.cascade


# ---------------------------------------------------------------------------
# save_report:幂等、确定性违规、B1 不变量、租户隔离、insert-only
# ---------------------------------------------------------------------------


def test_save_report_persists_row_and_is_idempotent(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    report = _make_report()

    row = service.save_report(
        report,
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=COMBINED_INPUT_HASH,
        runtime_version_json=dict(RUNTIME_VERSION),
    )
    db_session.commit()

    assert row.report_hash == compute_report_hash(report)
    assert row.tenant_id == DEFAULT_TENANT_ID
    assert row.render_scene_id == scene_id
    assert row.render_asset_id == asset_id
    assert row.report_type == REPORT_TYPE_DETERMINISTIC
    assert row.schema_version == QUALITY_REPORT_SCHEMA_VERSION
    assert row.policy_version == POLICY_VERSION_Q0_Q2_SHADOW_V1
    assert row.mode == MODE_SHADOW
    assert row.decision == DECISION_PASS
    assert row.input_hash == COMBINED_INPUT_HASH
    assert row.source_attempt_id is None
    assert row.runtime_version_json == RUNTIME_VERSION
    assert row.created_at is not None

    # 同一质量事实重复提交:返回已有行,不产生新行,created_at 不变。
    again = service.save_report(
        _make_report(),
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=COMBINED_INPUT_HASH,
        runtime_version_json=dict(RUNTIME_VERSION),
    )
    db_session.commit()

    assert again.id == row.id
    assert again.created_at == row.created_at
    count = db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport))
    assert count == 1


def test_save_report_same_key_different_hash_raises(db_session: Session) -> None:
    """唯一键相同但 report_hash 不同 = 确定性违规:显式报错,绝不静默覆盖。"""
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    _save_default(service, scene_id, asset_id)
    db_session.commit()

    drifted = _make_report(
        issues=(
            QualityIssueV1(
                code="quality_technical_overexposed",
                severity=SEVERITY_ERROR,
                decision=DECISION_FAIL,
                metric="highlight_clip_ratio",
                value=0.42,
                threshold=0.25,
            ),
        ),
        decision=DECISION_FAIL,
    )
    assert compute_report_hash(drifted) != compute_report_hash(_make_report())

    with pytest.raises(QualityReportConflictError):
        service.save_report(
            drifted,
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            input_hash=COMBINED_INPUT_HASH,
            runtime_version_json=dict(RUNTIME_VERSION),
        )

    # 原报告必须原样保留(insert-only,违规不得改动既有行)。
    rows = db_session.scalars(select(db_models.RenderQualityReport)).all()
    assert len(rows) == 1
    assert rows[0].report_hash == compute_report_hash(_make_report())


def test_save_report_rejects_source_attempt_id_in_b1(db_session: Session) -> None:
    """B1 不变量(§4.1):source_attempt_id 恒空;B2 开放时移除本拒绝。"""
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)

    with pytest.raises(QualityReportPersistenceError, match="source_attempt_id"):
        service.save_report(
            _make_report(),
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            input_hash=COMBINED_INPUT_HASH,
            runtime_version_json=dict(RUNTIME_VERSION),
            source_attempt_id="attempt-1",
        )


def test_save_semantic_report_replaces_only_unknown_placeholder_on_compensation(
    db_session: Session,
) -> None:
    """response_invalid 占位可被补偿成功替换，其他 Q3 输入冲突仍不可覆盖。"""
    scene_id, asset_id = _seed_scene_asset(db_session)
    first_attempt, second_attempt, third_attempt = _seed_quality_vlm_attempts(db_session, scene_id)
    service = QualityReportService(db_session)
    kwargs = {
        "tenant_id": DEFAULT_TENANT_ID,
        "render_scene_id": scene_id,
        "render_asset_id": asset_id,
        "input_hash": "12" * 32,
        "input_hashes": {"request_hash": "34" * 32},
        "policy_version": "q3-semantic-v2",
        "runtime_version_json": {"worker": "q3"},
    }

    placeholder = service.save_semantic_report(
        _q3_report(decision="UNKNOWN", unknown_reason="response_invalid"),
        source_attempt_id=first_attempt,
        **kwargs,
    )
    db_session.commit()

    compensated = service.save_semantic_report(
        _q3_report(decision="PASS"),
        source_attempt_id=second_attempt,
        **kwargs,
    )
    db_session.commit()

    assert compensated.id != placeholder.id
    assert compensated.decision == "PASS"
    assert compensated.source_attempt_id == second_attempt
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 1

    with pytest.raises(QualityReportConflictError, match="拒绝覆盖"):
        service.save_semantic_report(
            _q3_report(decision="UNKNOWN", unknown_reason="response_invalid"),
            source_attempt_id=third_attempt,
            **kwargs,
        )

    persisted = db_session.scalar(select(db_models.RenderQualityReport))
    assert persisted is not None
    assert persisted.id == compensated.id


def test_save_report_rejects_report_mismatch_with_unique_key(db_session: Session) -> None:
    """调用方给的 report 与唯一键字段不一致是编程错误:落库前显式拒绝,
    防止唯一键与报告内容脱钩(report_hash 覆盖的 policy/schema 与键不一致)。"""
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    report = _make_report()

    with pytest.raises(QualityReportPersistenceError, match="input_hashes"):
        service.save_report(
            report,
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            input_hash=COMBINED_INPUT_HASH,
            input_hash_fields={"scene_spec_hash": "tampered"},
            runtime_version_json=dict(RUNTIME_VERSION),
        )

    with pytest.raises(QualityReportPersistenceError, match="report_type"):
        service.save_report(
            report,
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            input_hash=COMBINED_INPUT_HASH,
            report_type="semantic",
            runtime_version_json=dict(RUNTIME_VERSION),
        )

    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 0


def test_save_report_different_input_hash_creates_new_row(db_session: Session) -> None:
    """policy/schema/input 任一变化 → 新报告,不覆盖旧结果(§5.1 insert-only)。"""
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    first = _save_default(service, scene_id, asset_id)

    changed_inputs = dict(INPUT_HASHES)
    changed_inputs["asset_content_hash"] = "22" * 32
    second = service.save_report(
        _make_report(input_hashes=changed_inputs),
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=_combined_input_hash(changed_inputs),
        runtime_version_json=dict(RUNTIME_VERSION),
    )
    db_session.commit()

    assert second.id != first.id
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 2


def test_get_report_is_tenant_scoped(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    row = _save_default(service, scene_id, asset_id)
    db_session.commit()

    found = service.get_report(row.id, tenant_id=DEFAULT_TENANT_ID)
    assert found is not None and found.id == row.id

    # 跨租户读取必须返回 None:报告 id 不构成跨租户访问通道。
    assert service.get_report(row.id, tenant_id=OTHER_TENANT_ID) is None
    assert service.get_report("no-such-id", tenant_id=DEFAULT_TENANT_ID) is None


def test_save_report_tenants_do_not_share_rows(db_session: Session) -> None:
    """租户隔离语义:幂等命中与读取都按 tenant_id 过滤——他租户的唯一键行
    对当前租户不可见。

    注:设计 §5.1 的表级唯一键不含 tenant_id,同一 (asset, policy, input)
    在两个租户下落库会撞表级约束;且归属链校验(P1-4)要求 scene 所属 job
    的 tenant 与传入 tenant 一致——本测试为 OTHER 租户种一条独立但同形的
    job → scene → asset 链,两侧资产不同(等价不同评测对象;policy_version
    在 v1 契约中固定不可变),聚焦验证"行不跨租户共享/泄露"这一隔离语义。
    """
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    first = _save_default(service, scene_id, asset_id)
    db_session.commit()

    other_tenant = Tenant(
        id=OTHER_TENANT_ID,
        code=OTHER_TENANT_ID,
        name="Other quality persistence test tenant",
    )
    other_job = db_models.RenderJob(
        id="job-q-other",
        tenant_id=OTHER_TENANT_ID,
        user_id="user-q",
        style_template_id="style-q",
    )
    other_scene = db_models.RenderScene(
        id="scene-q-other", render_job_id=other_job.id, room_type="客厅"
    )
    other_asset = db_models.RenderAsset(
        id="asset-q-other",
        render_scene_id=other_scene.id,
        image_url="https://assets.test/q-other.png",
        width=8,
        height=8,
        status="selected",
    )
    db_session.add_all([other_tenant, other_job, other_scene, other_asset])
    db_session.commit()

    second = service.save_report(
        _make_report(),
        tenant_id=OTHER_TENANT_ID,
        render_scene_id=other_scene.id,
        render_asset_id=other_asset.id,
        input_hash=COMBINED_INPUT_HASH,
        runtime_version_json=dict(RUNTIME_VERSION),
    )
    db_session.commit()

    assert second.id != first.id
    assert second.tenant_id == OTHER_TENANT_ID
    # 各自租户只能看到自己的行。
    assert service.get_report(first.id, tenant_id=DEFAULT_TENANT_ID).id == first.id
    assert service.get_report(second.id, tenant_id=OTHER_TENANT_ID).id == second.id
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 2


# ---------------------------------------------------------------------------
# 归属链校验(P1-4):tenant/scene/asset 三键必须同属一条链,错链拒写
# ---------------------------------------------------------------------------


def _assert_no_report_rows(db_session: Session) -> None:
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 0


def test_save_report_rejects_missing_asset(db_session: Session) -> None:
    """报告必须引用真实资产:FK 只挡 flush,归属链校验在写之前显式拒。"""
    _seed_scene_asset(db_session)
    service = QualityReportService(db_session)

    with pytest.raises(QualityReportOwnershipError, match="no-such-asset"):
        service.save_report(
            _make_report(),
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id="scene-q-1",
            render_asset_id="no-such-asset",
            input_hash=COMBINED_INPUT_HASH,
            runtime_version_json=dict(RUNTIME_VERSION),
        )
    _assert_no_report_rows(db_session)


def test_save_report_rejects_asset_from_other_scene(db_session: Session) -> None:
    """asset.render_scene_id ≠ 传入 render_scene_id → 拒写,不落行。

    资产存在但挂在另一条链上(错 scene/错租户场景的代表)——归属链校验
    必须在 FK 之前拦下:行一旦写入即 insert-only,无法回改。
    """
    _seed_scene_asset(db_session)  # asset-q-1 挂在 scene-q-1(job-q-1,默认租户)
    other_job = db_models.RenderJob(
        id="job-q-2",
        tenant_id=DEFAULT_TENANT_ID,
        user_id="user-q",
        style_template_id="style-q",
    )
    other_scene = db_models.RenderScene(
        id="scene-q-2", render_job_id=other_job.id, room_type="卧室"
    )
    db_session.add_all([other_job, other_scene])
    db_session.commit()
    service = QualityReportService(db_session)

    with pytest.raises(QualityReportOwnershipError, match="资产不属于传入场景"):
        service.save_report(
            _make_report(),
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id="scene-q-2",  # 传入别的场景
            render_asset_id="asset-q-1",
            input_hash=COMBINED_INPUT_HASH,
            runtime_version_json=dict(RUNTIME_VERSION),
        )
    _assert_no_report_rows(db_session)


def test_save_report_rejects_tenant_mismatch_with_scene_job(db_session: Session) -> None:
    """scene 所属 job 的 tenant ≠ 传入 tenant_id → 拒写,不落行。"""
    scene_id, asset_id = _seed_scene_asset(db_session)  # job-q-1 属默认租户
    service = QualityReportService(db_session)

    with pytest.raises(QualityReportOwnershipError, match="租户不符"):
        service.save_report(
            _make_report(),
            tenant_id=OTHER_TENANT_ID,
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            input_hash=COMBINED_INPUT_HASH,
            runtime_version_json=dict(RUNTIME_VERSION),
        )
    _assert_no_report_rows(db_session)


def test_save_report_idempotent_redelivery_skips_ownership_check(
    db_session: Session,
) -> None:
    """幂等命中既有行直接返回:同一报告事实重放不再重复校验归属链。

    归属正确性由写入时一次校验 + 写入后 insert-only 钉死;幂等查询仍按
    tenant_id 限定,跨租户永不命中他租户唯一键行。
    """
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    row = _save_default(service, scene_id, asset_id)
    db_session.commit()

    again = service.save_report(
        _make_report(),
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=COMBINED_INPUT_HASH,
        runtime_version_json=dict(RUNTIME_VERSION),
    )
    db_session.commit()

    assert again.id == row.id
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 1


def test_service_exposes_no_update_path() -> None:
    """insert-only:两类报告都只能保存、查询或挂接，不存在 update 路径。"""
    public = {name for name in dir(QualityReportService) if not name.startswith("_")}
    assert public == {
        "save_report",
        "save_semantic_report",
        "get_report",
        "attach_report_to_asset_provenance",
    }


# ---------------------------------------------------------------------------
# round-trip:行 → QualityReportV1 契约重建
# ---------------------------------------------------------------------------


def test_row_round_trips_to_contract(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    report = _make_report(
        issues=(
            QualityIssueV1(
                code="quality_technical_overexposed",
                severity=SEVERITY_ERROR,
                decision=DECISION_FAIL,
                metric="highlight_clip_ratio",
                value=0.42,
                threshold=0.25,
                confidence=1.0,
                bbox=(1.0, 2.0, 3.0, 4.0),
                evidence={"clip_ratio": 0.42, "regions": 3},
                object_id="obj-7",
                message="高光溢出",  # 运行留痕:不入 canonical,但应随行持久化
            ),
        ),
    )
    row = service.save_report(
        report,
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset_id,
        input_hash=COMBINED_INPUT_HASH,
        runtime_version_json=dict(RUNTIME_VERSION),
    )
    db_session.commit()

    reloaded = service.get_report(row.id, tenant_id=DEFAULT_TENANT_ID)
    assert reloaded is not None
    rebuilt = report_from_row(reloaded)

    # canonical 面全等 → 重算 report_hash 与存储一致(hash 稳定性)。
    assert compute_report_hash(rebuilt) == reloaded.report_hash
    assert rebuilt.decision == report.decision
    assert rebuilt.rule_versions == report.rule_versions
    assert rebuilt.input_hashes == report.input_hashes
    assert rebuilt.metrics == report.metrics
    assert rebuilt.issues == report.issues
    assert rebuilt.schema_version == report.schema_version
    assert rebuilt.policy_version == report.policy_version
    assert rebuilt.report_type == report.report_type
    assert rebuilt.mode == report.mode
    assert rebuilt.source_attempt_id is None
    # 行身份/时间不回灌契约的排除字段(§5.2)。
    assert rebuilt.runtime_audit is None


def test_input_hash_fields_vocab_is_complete() -> None:
    # 契约词表常量本身即六个输入 hash 的字段顺序文档。
    assert set(INPUT_HASH_FIELDS) == set(INPUT_HASHES)


# ---------------------------------------------------------------------------
# provenance 条件更新(§5.4)
# ---------------------------------------------------------------------------


def _report_ref(report_id: str, report_hash: str, decision: str = DECISION_PASS) -> dict:
    return {
        "id": report_id,
        "type": REPORT_TYPE_DETERMINISTIC,
        "schema_version": QUALITY_REPORT_SCHEMA_VERSION,
        "policy_version": POLICY_VERSION_Q0_Q2_SHADOW_V1,
        "report_hash": report_hash,
        "decision": decision,
    }


def test_attach_provenance_merges_quality_reports(db_session: Session) -> None:
    _, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    asset = db_session.get(db_models.RenderAsset, asset_id)
    content_hash = asset.content_hash

    attached = service.attach_report_to_asset_provenance(
        asset_id=asset_id,
        expected_content_hash=content_hash,
        report_ref=_report_ref("report-new", "ab" * 32),
    )
    db_session.commit()

    assert attached is True
    db_session.expire(asset)
    provenance = db_session.get(db_models.RenderAsset, asset_id).provenance_manifest_json
    # 既有键保留,既有 quality_reports 追加而非覆盖。
    assert provenance["renderer"] == {"model": "gpt-image-2"}
    assert [entry["id"] for entry in provenance["quality_reports"]] == [
        "report-legacy",
        "report-new",
    ]


def test_attach_provenance_dedupes_by_report_id(db_session: Session) -> None:
    _, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    content_hash = db_session.get(db_models.RenderAsset, asset_id).content_hash

    assert service.attach_report_to_asset_provenance(
        asset_id=asset_id,
        expected_content_hash=content_hash,
        report_ref=_report_ref("report-new", "ab" * 32),
    )
    # 重复挂同一报告:替换同 id 条目,不追加重复项(幂等重挂)。
    assert service.attach_report_to_asset_provenance(
        asset_id=asset_id,
        expected_content_hash=content_hash,
        report_ref=_report_ref("report-new", "cd" * 32, decision=DECISION_FAIL),
    )
    db_session.commit()

    provenance = db_session.get(db_models.RenderAsset, asset_id).provenance_manifest_json
    entries = [entry for entry in provenance["quality_reports"] if entry["id"] == "report-new"]
    assert len(entries) == 1
    assert entries[0]["report_hash"] == "cd" * 32
    assert entries[0]["decision"] == DECISION_FAIL
    assert {entry["id"] for entry in provenance["quality_reports"]} == {
        "report-legacy",
        "report-new",
    }


def test_attach_provenance_rejects_stale_content_hash(db_session: Session) -> None:
    """资产内容已变化(过期评测任务)→ 不写,返回 False(§5.4 硬条件)。"""
    _, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    asset = db_session.get(db_models.RenderAsset, asset_id)
    original_provenance = dict(asset.provenance_manifest_json)

    attached = service.attach_report_to_asset_provenance(
        asset_id=asset_id,
        expected_content_hash="00" * 32,  # 与当前 content_hash 不符
        report_ref=_report_ref("report-stale", "ef" * 32),
    )

    assert attached is False
    db_session.expire(asset)
    assert (
        db_session.get(db_models.RenderAsset, asset_id).provenance_manifest_json
        == original_provenance
    )


def test_attach_provenance_missing_asset_returns_false(db_session: Session) -> None:
    service = QualityReportService(db_session)
    assert (
        service.attach_report_to_asset_provenance(
            asset_id="no-such-asset",
            expected_content_hash="ab" * 32,
            report_ref=_report_ref("report-x", "ab" * 32),
        )
        is False
    )


def test_attach_provenance_validates_ref_shape(db_session: Session) -> None:
    _, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    content_hash = db_session.get(db_models.RenderAsset, asset_id).content_hash

    with pytest.raises(QualityReportPersistenceError, match="report_ref"):
        service.attach_report_to_asset_provenance(
            asset_id=asset_id,
            expected_content_hash=content_hash,
            # 缺 type/schema_version/policy_version/report_hash/decision
            report_ref={"id": "report-x"},
        )


# ---------------------------------------------------------------------------
# 删除语义:FK RESTRICT 拒绝删除被引用父记录;ORM 删除不级联(§5.1)
# ---------------------------------------------------------------------------


def test_deleting_referenced_asset_is_rejected(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    _save_default(service, scene_id, asset_id)
    db_session.commit()

    db_session.delete(db_session.get(db_models.RenderAsset, asset_id))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 报告必须原样存在:父删除被拒,而非连带删除。
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 1


def test_deleting_referenced_scene_is_rejected(db_session: Session) -> None:
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    _save_default(service, scene_id, asset_id)
    db_session.commit()

    db_session.delete(db_session.get(db_models.RenderScene, scene_id))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 1


def test_deleting_referenced_tenant_is_rejected(db_session: Session) -> None:
    """审计报告的租户归属同样不可被硬删除，避免跨租户孤儿证据。"""
    scene_id, asset_id = _seed_scene_asset(db_session)
    service = QualityReportService(db_session)
    _save_default(service, scene_id, asset_id)
    db_session.commit()

    db_session.delete(db_session.get(Tenant, DEFAULT_TENANT_ID))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    assert db_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport)) == 1


def test_orm_parent_delete_does_not_cascade_to_reports(db_session: Session) -> None:
    """即使绕开 FK(SQLite PRAGMA 关闭/MySQL 非 InnoDB),ORM 也不得在
    collection 上把报告标为 delete——两侧 relationship 都没有 delete 级联。
    用 PRAGMA foreign_keys=OFF 的新连接验证:删除 asset 后报告行仍在。"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)  # 不开 PRAGMA:模拟 FK 不生效的退化环境
    plain_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        scene_id, asset_id = _seed_scene_asset(plain_session)
        service = QualityReportService(plain_session)
        _save_default(service, scene_id, asset_id)
        plain_session.commit()

        plain_session.delete(plain_session.get(db_models.RenderAsset, asset_id))
        plain_session.commit()

        assert (
            plain_session.scalar(select(func.count()).select_from(db_models.RenderQualityReport))
            == 1
        )
    finally:
        plain_session.close()
