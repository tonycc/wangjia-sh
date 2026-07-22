"""SHADOW-001 步骤 3：影子开关、outbox 投递、背压和正式链隔离。"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db import models as db_models
from app.db.base import Base
from app.domains.outbox.models import OutboxEvent
from app.domains.outbox.service import OutboxService
from app.domains.rendering.pbr_pipeline import PbrRenderPipelineError
from app.domains.shadow.orchestrator import (
    ShadowPbrOrchestrator,
    ShadowScheduleOutcome,
)
from app.domains.shadow.schemas import ShadowCaseStatus, ShadowRunStatus, frozen_shadow_config
from app.domains.shadow.service import ShadowEvaluationService
from app.workers import tasks as worker_tasks

TENANT = "tenant-shadow"


class _NonClosingSession:
    """让 worker 测试复用 fixture session，而不让 finally 关闭它。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def __getattr__(self, name: str):
        return getattr(self._session, name)

    def close(self) -> None:
        pass


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def run(db_session: Session) -> db_models.ShadowEvaluationRun:
    return ShadowEvaluationService(db_session).create_run(
        tenant_id=TENANT, config=frozen_shadow_config(tenant_ids=(TENANT,))
    )


def _add_scene(db_session: Session, *, suffix: str) -> db_models.RenderScene:
    """建立 shadow case 所需的最小正式链，只用于断言该链未被写入。"""
    user = db_models.User(id=f"user-{suffix}", openid=f"openid-{suffix}")
    style = db_models.StyleTemplate(
        id=f"style-{suffix}", code=f"style-{suffix}", name="测试", description="测试"
    )
    plan = db_models.FloorPlanSnapshot(
        id=f"plan-{suffix}",
        source_plan_id=f"source-{suffix}",
        city="深圳",
        community_name="测试",
        name="测试户型",
        area_square_meters=Decimal("80"),
        room_summary="两室一厅",
    )
    structure = db_models.StructureSnapshot(
        id=f"structure-{suffix}",
        floor_plan_snapshot_id=plan.id,
        rooms=[],
    )
    snapshot = db_models.SceneSpecSnapshot(
        id=f"snapshot-{suffix}",
        tenant_id=TENANT,
        structure_snapshot_id=structure.id,
        target_room_id=f"room-{suffix}",
        schema_version=1,
        canonical_rules_version="scene-defaults-v1",
        content_hash=(suffix * 64)[:64],
        canonical_json="{}",
        revision=0,
    )
    job = db_models.RenderJob(
        id=f"job-{suffix}",
        tenant_id=TENANT,
        user_id=user.id,
        floor_plan_snapshot_id=plan.id,
        structure_snapshot_id=structure.id,
        style_template_id=style.id,
        status="SUCCEEDED",
    )
    scene = db_models.RenderScene(
        id=f"scene-{suffix}",
        render_job_id=job.id,
        room_type="living_room",
        scene_spec_snapshot_id=snapshot.id,
        status="SUCCEEDED",
        claim_token=None,
        selected_asset_id=None,
    )
    db_session.add_all([user, style, plan, structure, snapshot, job, scene])
    db_session.commit()
    return scene


def _orchestrator(db_session: Session, **settings) -> ShadowPbrOrchestrator:
    return ShadowPbrOrchestrator(db=db_session, settings=Settings(**settings))


def _begin_evaluation(
    service: ShadowEvaluationService, run: db_models.ShadowEvaluationRun
) -> db_models.ShadowEvaluationRun:
    frozen = service.transition_run(run, ShadowRunStatus.SAMPLE_FROZEN)
    return service.transition_run(frozen, ShadowRunStatus.EVALUATING)


def test_disabled_or_pbr_disabled_discovers_nothing(
    db_session: Session, run: db_models.ShadowEvaluationRun
) -> None:
    scene = _add_scene(db_session, suffix="a")

    assert _orchestrator(db_session).discover_case(
        run=run, render_scene_id=scene.id
    ).outcome is ShadowScheduleOutcome.DISABLED
    assert _orchestrator(db_session, shadow_dual_pipeline_enabled=True).discover_case(
        run=run, render_scene_id=scene.id
    ).outcome is ShadowScheduleOutcome.PBR_DISABLED
    assert db_session.scalars(select(db_models.ShadowEvaluationCase)).all() == []


def test_enqueue_is_idempotent_and_persists_independent_outbox_event(
    db_session: Session, run: db_models.ShadowEvaluationRun
) -> None:
    scene = _add_scene(db_session, suffix="b")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None

    assert orchestrator.enqueue_case(case).outcome is ShadowScheduleOutcome.ENQUEUED
    assert orchestrator.enqueue_case(case).outcome is ShadowScheduleOutcome.ALREADY_ENQUEUED

    db_session.refresh(case)
    events = db_session.scalars(select(OutboxEvent)).all()
    assert case.status == ShadowCaseStatus.PBR_QUEUED.value
    assert [(event.event_type, event.payload, event.aggregate_id) for event in events] == [
        ("shadow.pbr.enqueue", {"case_id": case.id}, case.id)
    ]
    # 编排只写 shadow/outbox；正式 scene 所有权和用户可见选择保持不变。
    db_session.refresh(scene)
    assert scene.status == "SUCCEEDED"
    assert scene.claim_token is None
    assert scene.selected_asset_id is None


def test_backpressure_is_scoped_to_locked_run_and_creates_no_second_event(
    db_session: Session, run: db_models.ShadowEvaluationRun
) -> None:
    scene_a = _add_scene(db_session, suffix="c")
    scene_b = _add_scene(db_session, suffix="d")
    orchestrator = _orchestrator(
        db_session,
        shadow_dual_pipeline_enabled=True,
        pbr_base_pipeline_enabled=True,
        shadow_pbr_max_active_cases=1,
    )
    first_id = orchestrator.discover_case(run=run, render_scene_id=scene_a.id).case_id
    second_id = orchestrator.discover_case(run=run, render_scene_id=scene_b.id).case_id
    assert first_id is not None and second_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)

    first = db_session.get(db_models.ShadowEvaluationCase, first_id)
    second = db_session.get(db_models.ShadowEvaluationCase, second_id)
    assert first is not None and second is not None
    assert orchestrator.enqueue_case(first).outcome is ShadowScheduleOutcome.ENQUEUED
    assert orchestrator.enqueue_case(second).outcome is ShadowScheduleOutcome.BACKPRESSURE
    db_session.refresh(second)
    assert second.status == ShadowCaseStatus.READY.value
    assert db_session.scalars(select(OutboxEvent)).all()[0].aggregate_id == first.id
    assert len(db_session.scalars(select(OutboxEvent)).all()) == 1


def test_outbox_write_failure_rolls_back_shadow_queue_state(
    db_session: Session,
    run: db_models.ShadowEvaluationRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _add_scene(db_session, suffix="outbox-failure")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None

    def fail_outbox_write(*_args, **_kwargs):
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(OutboxService, "write_event", fail_outbox_write)
    with pytest.raises(RuntimeError, match="outbox unavailable"):
        orchestrator.enqueue_case(case)

    db_session.expire_all()
    stored = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert stored is not None
    assert stored.status == ShadowCaseStatus.DISCOVERED.value
    assert db_session.scalars(select(OutboxEvent)).all() == []
    formal = db_session.get(db_models.RenderScene, scene.id)
    assert formal is not None
    assert formal.status == "SUCCEEDED"
    assert formal.claim_token is None
    assert formal.selected_asset_id is None


def test_shadow_queue_db_commit_failure_rolls_back_outbox_and_case(
    db_session: Session,
    run: db_models.ShadowEvaluationRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _add_scene(db_session, suffix="commit-failure")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None

    def fail_commit():
        raise RuntimeError("database commit failed")

    monkeypatch.setattr(db_session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="database commit failed"):
        orchestrator.enqueue_case(case)

    db_session.expire_all()
    stored = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert stored is not None
    assert stored.status == ShadowCaseStatus.DISCOVERED.value
    assert db_session.scalars(select(OutboxEvent)).all() == []
    formal = db_session.get(db_models.RenderScene, scene.id)
    assert formal is not None
    assert formal.status == "SUCCEEDED"
    assert formal.claim_token is None
    assert formal.selected_asset_id is None


def test_shadow_worker_claims_only_case_and_never_formal_scene(
    db_session: Session,
    run: db_models.ShadowEvaluationRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _add_scene(db_session, suffix="e")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None
    orchestrator.enqueue_case(case)
    monkeypatch.setattr(
        worker_tasks, "SessionLocal", lambda: _NonClosingSession(db_session)
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda *_args: Settings(
            shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
        ),
    )

    calls: list[dict] = []

    class FakeShadowPipeline:
        def __init__(self, **_kwargs) -> None:
            pass

        def run_scene(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(id="pbr-candidate-1")

    monkeypatch.setattr(worker_tasks, "PbrRenderPipeline", FakeShadowPipeline)
    monkeypatch.setattr(worker_tasks, "build_storage", lambda _cfg: object())
    monkeypatch.setattr(worker_tasks, "build_scene_renderer", lambda _cfg: object())

    assert worker_tasks.process_shadow_pbr_case.run(case_id) == "pbr-candidate-1"
    db_session.refresh(case)
    db_session.refresh(scene)
    assert case.status == ShadowCaseStatus.PBR_RUNNING.value
    assert scene.status == "SUCCEEDED"
    assert scene.claim_token is None
    assert scene.selected_asset_id is None
    assert calls == [
        {"scene_id": scene.id, "enforce_scene_fencing": False}
    ]


def test_shadow_worker_does_not_fabricate_failure_without_persisted_attempt_evidence(
    db_session: Session,
    run: db_models.ShadowEvaluationRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _add_scene(db_session, suffix="f")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None
    orchestrator.enqueue_case(case)
    monkeypatch.setattr(
        worker_tasks, "SessionLocal", lambda: _NonClosingSession(db_session)
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda *_args: Settings(
            shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
        ),
    )

    class FailingShadowPipeline:
        def __init__(self, **_kwargs) -> None:
            pass

        def run_scene(self, **_kwargs):
            raise PbrRenderPipelineError("quality_gate_failed", "fixture failure")

    monkeypatch.setattr(worker_tasks, "PbrRenderPipeline", FailingShadowPipeline)
    monkeypatch.setattr(worker_tasks, "build_storage", lambda _cfg: object())
    monkeypatch.setattr(worker_tasks, "build_scene_renderer", lambda _cfg: object())

    assert worker_tasks.process_shadow_pbr_case.run(case_id) is None
    db_session.refresh(case)
    db_session.refresh(scene)
    assert case.status == ShadowCaseStatus.PBR_RUNNING.value
    assert case.terminal_reason is None
    assert scene.status == "SUCCEEDED"
    assert scene.claim_token is None
    assert scene.selected_asset_id is None


def test_shadow_worker_cancels_queued_case_when_flag_is_closed(
    db_session: Session,
    run: db_models.ShadowEvaluationRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _add_scene(db_session, suffix="flag-off")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None
    orchestrator.enqueue_case(case)
    monkeypatch.setattr(
        worker_tasks, "SessionLocal", lambda: _NonClosingSession(db_session)
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda *_args: Settings(
            shadow_dual_pipeline_enabled=False, pbr_base_pipeline_enabled=True
        ),
    )

    assert worker_tasks.process_shadow_pbr_case.run(case_id) is None
    db_session.refresh(case)
    db_session.refresh(scene)
    assert case.status == ShadowCaseStatus.CANCELLED.value
    assert case.terminal_reason == "cancelled_by_flag_off"
    assert scene.status == "SUCCEEDED"
    assert scene.claim_token is None
    assert scene.selected_asset_id is None


def test_reconciliation_recovers_stale_worker_without_formal_scene_write(
    db_session: Session,
    run: db_models.ShadowEvaluationRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = _add_scene(db_session, suffix="worker-lost")
    orchestrator = _orchestrator(
        db_session, shadow_dual_pipeline_enabled=True, pbr_base_pipeline_enabled=True
    )
    case_id = orchestrator.discover_case(run=run, render_scene_id=scene.id).case_id
    assert case_id is not None
    _begin_evaluation(ShadowEvaluationService(db_session), run)
    case = db_session.get(db_models.ShadowEvaluationCase, case_id)
    assert case is not None
    orchestrator.enqueue_case(case)
    ShadowEvaluationService(db_session).transition_case(case, ShadowCaseStatus.PBR_RUNNING)
    case.updated_at = case.updated_at.replace(year=2020)
    db_session.commit()
    monkeypatch.setattr(
        worker_tasks, "SessionLocal", lambda: _NonClosingSession(db_session)
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda *_args: Settings(shadow_pbr_worker_recovery_seconds=1),
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda _cfg: object())

    assert worker_tasks.reconcile_shadow_evaluation_cases.run() == 1
    db_session.refresh(case)
    db_session.refresh(scene)
    assert case.status == ShadowCaseStatus.FAILED_SHADOW.value
    assert case.terminal_reason == "worker_lost"
    assert scene.status == "SUCCEEDED"
    assert scene.claim_token is None
    assert scene.selected_asset_id is None
