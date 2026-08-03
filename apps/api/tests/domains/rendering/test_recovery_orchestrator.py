"""阶段 C C5：plan_only 恢复编排测试（设计 §5.3、§8）。

真实 pipeline 产出的资产 + 真实质量报告 → plan_only 编排器读取报告、用冻结
策略生成 RecoveryDecisionV1 并幂等持久化。钉住的铁律：

- 仅 ``recovery.mode == "plan_only"`` 时产出决策；``off``/``execute`` 不产出；
- 不创建 generation/repair attempt，不调用供应商（付费调用数恒为 0）；
- 不改变 selected、场景状态或配额；
- 重复触发对同一决策输入幂等命中（不产生重复决策行）；
- Q3 UNKNOWN 时 plan_only 落 ``DEFER``，不触发任何付费动作。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

import app.workers.quality_tasks as quality_tasks
from app.core import secret_crypto
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering.recovery_orchestrator import run_plan_only_recovery
from tests.workers.test_quality_tasks import (
    TENANT_ID,
    _MemStorage,
    _render_one_asset,
)


def _evaluate(db_session: Session, graph: dict[str, object], storage) -> None:
    """跑一遍真实质量评测，产出 deterministic 报告（plan_only 的事实源）。"""
    scene = graph["scene"]
    asset = graph["asset"]
    quality_tasks.run_quality_evaluation(
        {
            "tenant_id": TENANT_ID,
            "render_scene_id": scene.id,
            "render_asset_id": asset.id,
        },
        db_session=db_session,
        storage=storage,
    )


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    event.listens_for(engine, "connect")(
        lambda dbapi_conn, _: dbapi_conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _bind_sessionlocal(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quality_tasks, "SessionLocal", lambda: db_session)


@pytest.fixture(autouse=True)
def _seed(db_session: Session) -> None:
    if db_session.get(db_models.Tenant, TENANT_ID) is None:
        db_session.add(db_models.Tenant(id=TENANT_ID, code=TENANT_ID, name="recovery tenant"))
    if db_session.get(AiModelConfig, "model-quality-worker") is None:
        db_session.add(
            AiModelConfig(
                id="model-quality-worker",
                tenant_id=TENANT_ID,
                name="Default",
                provider_preset="aliyun",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="wan2.7-image-pro",
                api_key_ciphertext=secret_crypto.encrypt("stored-key"),
                parameters_json={"image_size": "1024x1024"},
                is_default=True,
                verification_status="passed",
            )
        )
    db_session.commit()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-recovery", openid="openid-recovery")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture
def storage() -> _MemStorage:
    return _MemStorage()


def _set_recovery_mode(db_session: Session, graph: dict[str, object], mode: str) -> None:
    scene = graph["scene"]
    assert isinstance(scene, db_models.RenderScene)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    snapshot = dict(job.renderer_config_snapshot_json or {})
    recovery = dict(snapshot.get("recovery") or {})
    recovery["mode"] = mode
    snapshot["recovery"] = recovery
    job.renderer_config_snapshot_json = snapshot
    db_session.commit()


def _attempt_count(db_session: Session, scene_id: str) -> int:
    return int(
        db_session.scalar(
            select(func.count())
            .select_from(db_models.RenderAttempt)
            .where(db_models.RenderAttempt.render_scene_id == scene_id)
        )
        or 0
    )


def _decisions(db_session: Session) -> list[db_models.RenderRecoveryDecision]:
    return list(db_session.scalars(select(db_models.RenderRecoveryDecision)))


# ---------------------------------------------------------------------------
# 模式门禁
# ---------------------------------------------------------------------------


def test_off_mode_produces_no_decision(db_session, user, storage) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "off")
    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is None
    assert _decisions(db_session) == []


def test_execute_mode_not_handled_by_plan_only(db_session, user, storage) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "execute")
    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is None
    assert _decisions(db_session) == []


# ---------------------------------------------------------------------------
# plan_only 产出决策、不付费、不改交付态
# ---------------------------------------------------------------------------


def test_plan_only_creates_decision_without_paid_calls_or_state_change(
    db_session, user, storage
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "plan_only")
    selected_before = scene.selected_asset_id
    status_before = scene.status
    attempts_before = _attempt_count(db_session, scene.id)
    _evaluate(db_session, graph, storage)

    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is not None
    assert result.mode == "plan_only"
    # Q3 语义证据缺失（VLM 未 ready）→ 未知不等于通过，落 DEFER 而非误产 ACCEPT。
    assert result.action == "DEFER"

    db_session.expire_all()
    scene_after = db_session.get(db_models.RenderScene, scene.id)
    assert scene_after.selected_asset_id == selected_before
    assert scene_after.status == status_before
    # plan_only 不新增任何 attempt（无 generation/repair 付费调用）。
    assert _attempt_count(db_session, scene.id) == attempts_before


def test_plan_only_accepts_when_q3_passes(db_session, user, storage) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "plan_only")
    _evaluate(db_session, graph, storage)
    # 预置一份 Q3 PASS semantic 报告。
    db_session.add(
        db_models.RenderQualityReport(
            id="q3-pass-report", tenant_id=TENANT_ID, render_scene_id=scene.id,
            render_asset_id=asset.id, report_type="semantic",
            schema_version="semantic-quality-report-v1", policy_version="q3-semantic-shadow-v5",
            mode="shadow", decision="PASS", input_hash="1" * 64,
            input_hashes_json={}, report_hash="2" * 64, rule_versions_json={},
            metrics_json={}, issues_json=[],
        )
    )
    db_session.commit()
    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is not None
    assert result.action == "ACCEPT_PRIMARY"


def test_plan_only_is_idempotent_on_repeat_trigger(db_session, user, storage) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "plan_only")
    _evaluate(db_session, graph, storage)

    first = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    second = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert first is not None and second is not None
    assert first.id == second.id
    assert len(_decisions(db_session)) == 1


def test_plan_only_defers_on_q3_unknown(db_session, user, storage) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "plan_only")
    # 预置一份 Q3 UNKNOWN semantic 报告。
    db_session.add(
        db_models.RenderQualityReport(
            id="q3-unknown-report",
            tenant_id=TENANT_ID,
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            report_type="semantic",
            schema_version="semantic-quality-report-v1",
            policy_version="q3-semantic-shadow-v5",
            mode="shadow",
            decision="UNKNOWN",
            input_hash="u" * 64,
            input_hashes_json={},
            report_hash="9" * 64,
            rule_versions_json={},
            metrics_json={"unknown_reason": {"value": "provider_unavailable"}},
            issues_json=[],
            runtime_version_json={"quality_vlm_error_code": "quality_vlm_timeout"},
        )
    )
    db_session.commit()

    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is not None
    assert result.action == "DEFER"
    assert "q3_unknown" in result.reason_code


def test_plan_only_no_reports_returns_none(db_session, user, storage) -> None:
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "plan_only")
    # 删除所有质量报告（乱序/缺失场景）。
    for report in db_session.scalars(select(db_models.RenderQualityReport)).all():
        db_session.delete(report)
    db_session.commit()
    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is None


def test_plan_only_local_repair_reachable_with_instance_bbox(db_session, user, storage) -> None:
    """P2 修复验证：局部 issue + 实例 bbox 时 plan_only 能产出 LOCAL_BBOX_REPAIR。"""
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    _set_recovery_mode(db_session, graph, "plan_only")
    _evaluate(db_session, graph, storage)
    # 资产 provenance 留痕实例对象定位（供区域构造）。
    asset.provenance_manifest_json = {
        **(asset.provenance_manifest_json or {}),
        "instance_bboxes": {
            "slot-sofa": {
                "name": "三人沙发", "role": "sofa",
                "bbox": [200, 200, 500, 500],
                "visible_pixels": 90000, "occlusion_ratio": 0.1,
                "canvas_width": asset.width, "canvas_height": asset.height,
            }
        },
    }
    # Q3 PASS + 局部家具缺失 issue（绑定对象）。
    db_session.add(
        db_models.RenderQualityReport(
            id="q3-local-report", tenant_id=TENANT_ID, render_scene_id=scene.id,
            render_asset_id=asset.id, report_type="semantic",
            schema_version="semantic-quality-report-v1", policy_version="q3-semantic-shadow-v5",
            mode="shadow", decision="PASS", input_hash="3" * 64,
            input_hashes_json={}, report_hash="4" * 64, rule_versions_json={},
            metrics_json={},
            issues_json=[{
                "code": "quality_structure_furniture_missing", "object_id": "slot-sofa",
                "severity": "error",
                "bbox": [0.2, 0.2, 0.5, 0.5],
            }],
        )
    )
    db_session.commit()
    result = run_plan_only_recovery(
        tenant_id=TENANT_ID, render_scene_id=scene.id, render_asset_id=asset.id,
        db_session=db_session,
    )
    assert result is not None
    assert result.action == "LOCAL_BBOX_REPAIR"
    decision_doc = result.decision_json
    assert decision_doc.get("repair_region") is not None
    assert decision_doc["repair_region"]["target_object_id"] == "slot-sofa"
