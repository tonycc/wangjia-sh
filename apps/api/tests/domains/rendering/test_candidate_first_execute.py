"""阶段 C：execute candidate-first 流程测试（设计 §5.2、§8、§10、§13）。

钉住的铁律：
- ACCEPT_PRIMARY / repair_accepted / fallback_to_primary / regenerate / backup /
  DEFER / FAIL 各分支终局正确；
- 付费动作计数：repair ≤ 1、全局重生成 ≤ 1（不多调）；
- Q3 UNKNOWN → execute FAIL，绝不触发付费 repair；
- B 硬漂移绝不交付（fallback 到可交付 A，否则重生成或失败）；
- B 被选中当且仅当 comparison == EDIT_ACCEPTED。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering import error_codes
from app.domains.rendering.candidate_first_execute import run_candidate_first_execute
from app.domains.rendering.candidate_orchestrator import (
    CandidateOrchestrator,
    CandidateVerdict,
)
from app.domains.rendering.edit_comparison import (
    EDIT_ACCEPTED,
    EDIT_REJECTED_DRIFT,
    EDIT_REJECTED_QUALITY,
    EDIT_UNCERTAIN,
)
from app.domains.rendering.recovery_contracts import (
    RECOVERY_MODE_EXECUTE,
    RecoveryPolicyV1,
    RepairRegionV1,
)

TENANT = "tenant-cf"


def _hash(letter: str) -> str:
    return letter * 64


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    event.listens_for(engine, "connect")(
        lambda dbapi_conn, _: dbapi_conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


def _policy() -> RecoveryPolicyV1:
    return RecoveryPolicyV1(
        mode=RECOVERY_MODE_EXECUTE, max_total_cost_fen=1000, deadline_seconds=600,
        quality_admission_decision="GO", quality_admission_record_hash=_hash("1"),
        quality_policy_hash=_hash("2"), quality_model_config_hash=_hash("3"),
        primary_model_config_hash=_hash("4"), repair_model_config_hash=_hash("5"),
    )


def _graph(db_session: Session) -> tuple:
    tenant = db_models.Tenant(id=TENANT, code=TENANT, name="cf")
    user = db_models.User(id="u-cf", openid="o-cf")
    style = db_models.StyleTemplate(
        id="style-cf", code="m", name="现代", description="d", prompt_config={}
    )
    job = db_models.RenderJob(
        id="job-cf", tenant_id=TENANT, user_id=user.id,
        style_template_id=style.id, status="RENDERING",
    )
    scene = db_models.RenderScene(
        id="scene-cf", render_job_id=job.id, structure_room_id="r1",
        room_type="living_room", status="RENDERING", claim_token="tok-cf",
    )
    a = db_models.RenderAsset(
        id="cand-a", render_scene_id=scene.id, image_url="https://x/a.png",
        width=100, height=100, status="candidate", variant="ai_primary",
        content_hash=_hash("a"),
    )
    db_session.add_all([tenant, user, style, job, scene, a])
    db_session.commit()
    return scene, a


def _orch(db_session: Session) -> CandidateOrchestrator:
    return CandidateOrchestrator(
        db_session, policy=_policy(), policy_hash=_hash("p"), tenant_id=TENANT, claim_token="tok-cf"
    )


def _verdict(**kw) -> CandidateVerdict:
    base = dict(
        deliverable=True, q3_state="PASS", q3_unknown_reason=None, q3_error_code=None,
        issue_codes=(), target_object_ids=(), report_ids=(), report_hashes=(),
        new_blocking_issue=False,
    )
    base.update(kw)
    return CandidateVerdict(**base)


def _local_verdict(deliverable: bool) -> CandidateVerdict:
    return _verdict(
        deliverable=deliverable,
        issue_codes=("quality_structure_furniture_missing",),
        target_object_ids=("slot",),
    )


def _region() -> RepairRegionV1:
    return RepairRegionV1(
        target_object_id="slot", source="instance_expected", source_asset_content_hash=_hash("a"),
        normalized_bbox=(0.1, 0.1, 0.3, 0.3), pixel_bbox=(10, 10, 30, 30),
        source_width=100, source_height=100, padding_policy_version="repair-padding-v1",
    )


class _Hooks:
    def __init__(self, verdict_map=None, comparison=EDIT_ACCEPTED):
        self.verdict_map = verdict_map or {}
        self.comparison = comparison
        self.repair_calls = 0
        self.evaluate_calls = []
        self.regen_calls = 0
        self.regen_kinds = []

    def evaluate(self, cid):
        self.evaluate_calls.append(cid)
        return self.verdict_map.get(cid, _verdict())

    def repair(self, source_id, region):
        self.repair_calls += 1
        return "cand-b"

    def regenerate(self, kind):
        self.regen_calls += 1
        self.regen_kinds.append(kind)
        return f"cand-a2-{kind}"

    def compare(self, a_id, b_id, verdict_a, verdict_b):
        return self.comparison


def _run(
    db_session,
    hooks,
    verdict_a,
    region=None,
    *,
    budget_remaining_fen=1000,
    generation_cost_fen=100,
    repair_cost_fen=100,
    backup_cost_fen=100,
    backup_available=False,
    generation_attempts=0,
    recovery_deadline_exceeded=None,
):
    scene, a = _graph(db_session)
    for attempt_no in range(1, generation_attempts + 1):
        db_session.add(
            db_models.RenderAttempt(
                id=f"generation-{attempt_no}",
                render_scene_id=scene.id,
                attempt_type="generation",
                attempt_no=attempt_no,
                status="SUCCEEDED",
            )
        )
    db_session.commit()
    return run_candidate_first_execute(
        db_session=db_session, orchestrator=_orch(db_session), scene=scene, tenant_id=TENANT,
        primary_candidate_id=a.id, verdict_a=verdict_a, repair_region=region,
        projected_cost_fen=0,
        generation_cost_fen=generation_cost_fen,
        repair_cost_fen=repair_cost_fen,
        backup_cost_fen=backup_cost_fen,
        budget_remaining_fen=budget_remaining_fen,
        backup_available=backup_available,
        evaluate_candidate=hooks.evaluate, run_repair=hooks.repair,
        run_regenerate=hooks.regenerate, compare_ab=hooks.compare,
        recovery_deadline_exceeded=recovery_deadline_exceeded or (lambda: False),
    )


def test_accept_primary(db_session) -> None:
    outcome = _run(db_session, _Hooks(), _verdict())
    assert outcome.outcome == "selected"
    assert outcome.selected_candidate_id == "cand-a"


def test_q3_unknown_fails_without_repair(db_session) -> None:
    hooks = _Hooks()
    outcome = _run(
        db_session, hooks,
        _verdict(
            deliverable=False, q3_state="UNKNOWN",
            q3_unknown_reason="provider_unavailable",
        ),
        region=_region(),
    )
    assert outcome.outcome == "failed"
    assert hooks.repair_calls == 0  # Q3 UNKNOWN 绝不触发付费修复


def test_local_repair_accepted(db_session) -> None:
    hooks = _Hooks(comparison=EDIT_ACCEPTED)
    outcome = _run(
        db_session, hooks,
        _local_verdict(deliverable=False),
        region=_region(),
    )
    assert outcome.outcome == "selected"
    assert outcome.selected_candidate_id == "cand-b"
    assert hooks.repair_calls == 1
    assert hooks.evaluate_calls == ["cand-b"]


def test_local_repair_candidate_must_pass_full_quality_recheck(db_session) -> None:
    hooks = _Hooks(
        verdict_map={
            "cand-b": _verdict(
                deliverable=False,
                q3_state="FAIL",
                issue_codes=("quality_structure_severe_drift",),
            )
        },
        comparison=EDIT_ACCEPTED,
    )
    outcome = _run(
        db_session,
        hooks,
        _local_verdict(deliverable=False),
        region=_region(),
    )
    assert hooks.evaluate_calls[0] == "cand-b"
    assert outcome.selected_candidate_id != "cand-b"


def test_local_repair_drift_falls_back_to_deliverable_primary(db_session) -> None:
    hooks = _Hooks(comparison=EDIT_REJECTED_DRIFT)
    outcome = _run(
        db_session, hooks,
        _local_verdict(deliverable=True),
        region=_region(),
    )
    # A 可交付 + B 漂移 → 回退 A（B 硬漂移绝不交付）。
    assert outcome.outcome == "selected"
    assert outcome.selected_candidate_id == "cand-a"


def test_local_repair_drift_regenerates_when_primary_not_deliverable(db_session) -> None:
    hooks = _Hooks(comparison=EDIT_REJECTED_DRIFT)
    outcome = _run(
        db_session, hooks,
        _local_verdict(deliverable=False),
        region=_region(),
    )
    assert hooks.repair_calls == 1
    assert hooks.regen_calls == 1  # A 不可交付 + B 漂移 → 全局重生成一次
    assert outcome.outcome in ("selected", "failed")


def test_global_issue_regenerates_once(db_session) -> None:
    hooks = _Hooks()
    _run(
        db_session, hooks,
        _verdict(deliverable=False, issue_codes=("quality_structure_room_type_mismatch",)),
    )
    assert hooks.regen_calls == 1
    assert hooks.repair_calls == 0


def test_regenerate_failure_ends_scene(db_session) -> None:
    hooks = _Hooks(
        verdict_map={"cand-a2-prompt_delta": _verdict(deliverable=False, q3_state="FAIL")}
    )
    outcome = _run(
        db_session, hooks,
        _verdict(deliverable=False, issue_codes=("quality_structure_room_type_mismatch",)),
    )
    assert outcome.outcome == "failed"
    assert hooks.regen_calls == 1  # 重生成只调一次


def test_backup_model_runs_only_after_primary_generation_budget_is_used(
    db_session,
) -> None:
    hooks = _Hooks()
    outcome = _run(
        db_session,
        hooks,
        _verdict(
            deliverable=False,
            issue_codes=("provider_timeout",),
        ),
        backup_available=True,
        generation_attempts=2,
    )
    assert outcome.outcome == "selected"
    assert hooks.regen_kinds == ["backup"]
    assert outcome.selected_candidate_id == "cand-a2-backup"


def test_repair_then_regeneration_respects_cumulative_budget(db_session) -> None:
    hooks = _Hooks(comparison=EDIT_REJECTED_DRIFT)
    outcome = _run(
        db_session,
        hooks,
        _local_verdict(deliverable=False),
        region=_region(),
        budget_remaining_fen=100,
        repair_cost_fen=60,
        generation_cost_fen=60,
    )
    assert outcome.outcome == "failed"
    assert outcome.failure_code == error_codes.SYSTEM_RECOVERY_BUDGET_EXHAUSTED
    assert hooks.repair_calls == 1
    assert hooks.regen_calls == 0


def test_deadline_recheck_blocks_paid_call_after_decision(db_session) -> None:
    checks = iter([False, True])
    hooks = _Hooks()
    outcome = _run(
        db_session,
        hooks,
        _local_verdict(deliverable=False),
        region=_region(),
        recovery_deadline_exceeded=lambda: next(checks),
    )
    assert outcome.outcome == "failed"
    assert outcome.failure_code == error_codes.SYSTEM_RECOVERY_DEADLINE_EXCEEDED
    assert hooks.repair_calls == 0
    assert hooks.regen_calls == 0


def test_expired_deadline_fails_before_any_recovery_call(db_session) -> None:
    hooks = _Hooks()
    outcome = _run(
        db_session,
        hooks,
        _verdict(
            deliverable=False,
            issue_codes=("quality_structure_room_type_mismatch",),
        ),
        recovery_deadline_exceeded=lambda: True,
    )
    assert outcome.outcome == "failed"
    assert outcome.failure_code == error_codes.SYSTEM_RECOVERY_DEADLINE_EXCEEDED
    assert hooks.repair_calls == 0
    assert hooks.regen_calls == 0


@pytest.mark.parametrize(
    "comparison", [EDIT_REJECTED_DRIFT, EDIT_REJECTED_QUALITY, EDIT_UNCERTAIN]
)
def test_b_only_selected_when_edit_accepted(db_session, comparison) -> None:
    hooks = _Hooks(comparison=comparison)
    outcome = _run(
        db_session, hooks,
        _local_verdict(deliverable=False),
        region=_region(),
    )
    assert outcome.selected_candidate_id != "cand-b"
