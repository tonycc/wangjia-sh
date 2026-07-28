"""阶段 C C6：candidate-first execute 编排核心测试（设计 §5.4、§8、§13）。

钉住的铁律：
- CandidateOrchestrator 仅服务 execute；plan_only/off 策略构造即拒绝；
- 决策经 plan_recovery + RecoveryDecisionService 幂等持久化；
- Q3 UNKNOWN → execute 下稳定 FAIL，绝不触发付费修复（无 LOCAL_BBOX_REPAIR）；
- A/B 比较复用 C4 硬闸，B 硬漂移绝不 EDIT_ACCEPTED；
- attempt 预算计数（generation ≤ 2、repair ≤ 1）。
"""

from __future__ import annotations

import io

import pytest
from PIL import Image
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering.candidate_orchestrator import (
    CandidateOrchestrationError,
    CandidateOrchestrator,
    CandidateVerdict,
    frozen_execute_policy,
)
from app.domains.rendering.recovery_contracts import (
    EDIT_REJECTED_DRIFT,
    RECOVERY_ACTION_ACCEPT_PRIMARY,
    RECOVERY_ACTION_FAIL,
    RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
    RECOVERY_MODE_EXECUTE,
    RECOVERY_MODE_OFF,
    RECOVERY_MODE_PLAN_ONLY,
    RecoveryPolicyV1,
    RepairRegionV1,
)

TENANT = "tenant-c6"


def _hash(letter: str) -> str:
    return letter * 64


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


def _execute_policy() -> RecoveryPolicyV1:
    return RecoveryPolicyV1(
        mode=RECOVERY_MODE_EXECUTE,
        max_total_cost_fen=1000,
        deadline_seconds=600,
        quality_admission_decision="GO",
        quality_admission_record_hash=_hash("1"),
        quality_policy_hash=_hash("2"),
        quality_model_config_hash=_hash("3"),
        primary_model_config_hash=_hash("4"),
        repair_model_config_hash=_hash("5"),
    )


def _graph(db_session: Session) -> tuple:
    tenant = db_models.Tenant(id=TENANT, code=TENANT, name="c6")
    user = db_models.User(id="u-c6", openid="o-c6")
    style = db_models.StyleTemplate(
        id="style-c6", code="modern", name="现代", description="现代简约",
        prompt_config={},
    )
    job = db_models.RenderJob(
        id="job-c6", tenant_id=TENANT, user_id=user.id,
        style_template_id=style.id, status="RENDERING",
    )
    scene = db_models.RenderScene(
        id="scene-c6", render_job_id=job.id, structure_room_id="r1",
        room_type="living_room", status="RENDERING", claim_token="tok-c6",
    )
    asset = db_models.RenderAsset(
        id="asset-c6", render_scene_id=scene.id, image_url="https://x/a.png",
        width=100, height=100, status="candidate", variant="ai_primary",
        content_hash=_hash("a"),
    )
    report = db_models.RenderQualityReport(
        id="report-c6", tenant_id=TENANT, render_scene_id=scene.id,
        render_asset_id=asset.id, report_type="deterministic",
        schema_version="quality-report-v1", policy_version="q0-q2-shadow-v1",
        mode="shadow", decision="PASS", input_hash=_hash("d"),
        input_hashes_json={}, report_hash=_hash("c"), rule_versions_json={},
        metrics_json={}, issues_json=[],
    )
    db_session.add_all([tenant, user, style, job, scene, asset, report])
    db_session.commit()
    return scene, asset, report


def _orchestrator(db_session: Session, token: str = "tok-c6") -> CandidateOrchestrator:
    return CandidateOrchestrator(
        db_session, policy=_execute_policy(), policy_hash=_hash("p"),
        tenant_id=TENANT, claim_token=token,
    )


def _verdict(**kw) -> CandidateVerdict:
    base = dict(
        deliverable=True, q3_state="PASS", q3_unknown_reason=None, q3_error_code=None,
        issue_codes=(), target_object_ids=(), report_ids=("report-c6",),
        report_hashes=(_hash("c"),), new_blocking_issue=False,
    )
    base.update(kw)
    return CandidateVerdict(**base)


# ---------------------------------------------------------------------------
# 模式门禁
# ---------------------------------------------------------------------------


def test_orchestrator_rejects_non_execute_policy(db_session) -> None:
    for mode in (RECOVERY_MODE_OFF, RECOVERY_MODE_PLAN_ONLY):
        with pytest.raises(CandidateOrchestrationError):
            CandidateOrchestrator(
                db_session,
                policy=RecoveryPolicyV1(mode=mode),
                policy_hash=_hash("p"), tenant_id=TENANT, claim_token="t",
            )


def test_frozen_execute_policy_none_for_non_execute(db_session) -> None:
    scene, _a, _r = _graph(db_session)
    job = db_session.get(db_models.RenderJob, "job-c6")
    job.renderer_config_snapshot_json = {
        "recovery": {
            "mode": "off",
            "schema_version": "recovery-policy-v1",
            "policy_version": "recovery-v1",
        }
    }
    db_session.commit()
    assert frozen_execute_policy(job) is None


def test_frozen_execute_policy_rejects_malformed_declared_recovery(db_session) -> None:
    _scene, _a, _r = _graph(db_session)
    job = db_session.get(db_models.RenderJob, "job-c6")
    job.renderer_config_snapshot_json = {"recovery": {"mode": "execute"}}
    db_session.commit()

    with pytest.raises(CandidateOrchestrationError, match="损坏"):
        frozen_execute_policy(job)


def test_frozen_execute_policy_rejects_hash_mismatch(db_session) -> None:
    _scene, _a, _r = _graph(db_session)
    job = db_session.get(db_models.RenderJob, "job-c6")
    policy = _execute_policy()
    job.renderer_config_snapshot_json = {
        "recovery": {**policy.canonical_document(), "policy_hash": _hash("f")}
    }
    db_session.commit()

    with pytest.raises(CandidateOrchestrationError, match="hash"):
        frozen_execute_policy(job)


# ---------------------------------------------------------------------------
# 决策与幂等
# ---------------------------------------------------------------------------


def test_decide_accept_primary_persists_idempotent(db_session) -> None:
    scene, asset, _r = _graph(db_session)
    orch = _orchestrator(db_session)
    decision, row = orch.decide(
        scene=scene, asset=asset, verdict=_verdict(),
        repair_region=None, generation_attempts_used=1, repair_attempts_used=0,
        projected_cost_fen=0, budget_remaining_fen=1000, backup_available=False,
    )
    assert decision.action == RECOVERY_ACTION_ACCEPT_PRIMARY
    # 重复决策幂等（同一行）。
    _d2, row2 = orch.decide(
        scene=scene, asset=asset, verdict=_verdict(),
        repair_region=None, generation_attempts_used=1, repair_attempts_used=0,
        projected_cost_fen=0, budget_remaining_fen=1000, backup_available=False,
    )
    assert row2.id == row.id


def test_q3_unknown_execute_fails_never_pays_repair(db_session) -> None:
    scene, asset, _r = _graph(db_session)
    region = RepairRegionV1(
        target_object_id="slot", source="instance_expected",
        source_asset_content_hash=_hash("a"),
        normalized_bbox=(0.1, 0.1, 0.3, 0.3), pixel_bbox=(10, 10, 30, 30),
        source_width=100, source_height=100, padding_policy_version="repair-padding-v1",
    )
    orch = _orchestrator(db_session)
    decision, _row = orch.decide(
        scene=scene, asset=asset,
        verdict=_verdict(
            deliverable=False, q3_state="UNKNOWN",
            q3_unknown_reason="provider_unavailable",
            q3_error_code="quality_vlm_timeout",
            issue_codes=("quality_structure_furniture_missing",),
            target_object_ids=("slot",),
        ),
        repair_region=region, generation_attempts_used=1, repair_attempts_used=0,
        projected_cost_fen=100, budget_remaining_fen=1000, backup_available=False,
    )
    # Q3 UNKNOWN 在 execute 下绝不触发付费修复——即便有局部 issue 与可用 region。
    assert decision.action == RECOVERY_ACTION_FAIL
    assert decision.action != RECOVERY_ACTION_LOCAL_BBOX_REPAIR


# ---------------------------------------------------------------------------
# A/B 比较硬闸
# ---------------------------------------------------------------------------


def _png(color_block: tuple[int, int, int, int] | None) -> bytes:
    image = Image.new("RGB", (100, 100), (180, 180, 180))
    px = image.load()
    for y in range(80, 90):
        for x in range(80, 90):
            px[x, y] = (60, 60, 60)
    if color_block:
        bx0, by0, bx1, by1 = color_block
        for y in range(by0, by1):
            for x in range(bx0, bx1):
                px[x, y] = (255, 255, 255)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def test_compare_drift_rejected(db_session) -> None:
    scene, asset, _r = _graph(db_session)
    orch = _orchestrator(db_session)
    region = RepairRegionV1(
        target_object_id="slot", source="instance_expected",
        source_asset_content_hash=_hash("a"),
        normalized_bbox=(0.8, 0.8, 0.9, 0.9), pixel_bbox=(80, 80, 90, 90),
        source_width=100, source_height=100, padding_policy_version="repair-padding-v1",
    )
    source = _png(None)
    drifted = _png((10, 10, 40, 60))  # 保护区大片改色
    report = orch.compare(
        source_image_bytes=source, candidate_image_bytes=drifted,
        source_asset_content_hash=_hash("a"), candidate_asset_content_hash=_hash("b"),
        region=region, target_region_improvement="pass",
        q3_candidate_result="pass", new_blocking_issue=False,
    )
    assert report.decision == EDIT_REJECTED_DRIFT


# ---------------------------------------------------------------------------
# attempt 预算计数
# ---------------------------------------------------------------------------


def test_attempt_budget_counts(db_session) -> None:
    scene, _a, _r = _graph(db_session)
    orch = _orchestrator(db_session)
    db_session.add_all([
        db_models.RenderAttempt(
            id="g1", render_scene_id=scene.id, attempt_type="generation",
            attempt_no=1, status="SUCCEEDED",
        ),
        db_models.RenderAttempt(
            id="g2", render_scene_id=scene.id, attempt_type="generation",
            attempt_no=2, status="RUNNING",
        ),
        db_models.RenderAttempt(
            id="r1", render_scene_id=scene.id, attempt_type="repair",
            attempt_no=1, status="SUCCEEDED",
        ),
    ])
    db_session.commit()
    assert orch.generation_attempts_used(scene.id) == 2
    assert orch.repair_attempts_used(scene.id) == 1
