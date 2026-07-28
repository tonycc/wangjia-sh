from types import SimpleNamespace

import pytest

from app.domains.rendering import error_codes
from app.domains.rendering.edit_comparison import EDIT_REJECTED_QUALITY
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.recovery_contracts import RepairRegionV1


class _ReportsSession:
    def __init__(self, reports: list[SimpleNamespace]) -> None:
        self.reports = reports

    def scalars(self, statement):
        return self.reports


def _gate(q2: str, q3: str) -> dict:
    return {
        "version": "render-config-v1",
        "quality_gate": {
            "config_version": "quality-gate-v1",
            "q0_mode": "enforce",
            "q1_mode": "enforce",
            "q2_mode": q2,
            "q3_mode": q3,
        },
    }


def _report(
    *,
    report_type: str,
    decision: str,
    issues: list[dict] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=f"{report_type}-report",
        report_hash=("a" if report_type == "deterministic" else "b") * 64,
        report_type=report_type,
        decision=decision,
        issues_json=issues or [],
        metrics_json={},
        runtime_version_json={},
    )


def _verdict(*, q2: str, q3: str, reports: list[SimpleNamespace]):
    pipeline = SimpleNamespace(db_session=_ReportsSession(reports))
    scene = SimpleNamespace(
        id="scene-1",
        render_job=SimpleNamespace(renderer_config_snapshot_json=_gate(q2, q3)),
    )
    return RenderPipeline._evaluate_candidate_verdict(
        pipeline, scene, "candidate-1"
    )


@pytest.mark.parametrize("q2_mode", ["off", "shadow"])
def test_q2_non_enforce_issue_does_not_block_or_drive_recovery(
    q2_mode: str,
) -> None:
    verdict = _verdict(
        q2=q2_mode,
        q3="off",
        reports=[
            _report(
                report_type="deterministic",
                decision="FAIL",
                issues=[
                    {
                        "code": "quality_future_q2_rule",
                        "severity": "error",
                        "evidence": {"rule_version": "q2-exposure-v1"},
                    }
                ],
            )
        ],
    )

    assert verdict.deliverable is True
    assert verdict.issue_codes == ()
    assert verdict.q3_state == "PASS"


def test_q2_enforce_issue_blocks_candidate() -> None:
    verdict = _verdict(
        q2="enforce",
        q3="off",
        reports=[
            _report(
                report_type="deterministic",
                decision="FAIL",
                issues=[
                    {
                        "code": error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
                        "severity": "error",
                        "evidence": {"rule_version": "q2-exposure-v1"},
                    }
                ],
            )
        ],
    )

    assert verdict.deliverable is False
    assert verdict.issue_codes == (
        error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
    )


def test_q3_shadow_fail_does_not_block_or_drive_recovery() -> None:
    verdict = _verdict(
        q2="shadow",
        q3="shadow",
        reports=[
            _report(report_type="deterministic", decision="PASS"),
            _report(
                report_type="semantic",
                decision="FAIL",
                issues=[
                    {
                        "code": error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,
                        "severity": "error",
                        "object_id": "chair-1",
                    }
                ],
            ),
        ],
    )

    assert verdict.deliverable is True
    assert verdict.issue_codes == ()
    assert verdict.target_object_ids == ()
    assert verdict.q3_state == "PASS"


def test_q3_enforce_requires_semantic_pass() -> None:
    verdict = _verdict(
        q2="shadow",
        q3="enforce",
        reports=[_report(report_type="deterministic", decision="PASS")],
    )

    assert verdict.deliverable is False
    assert verdict.q3_state == "UNKNOWN"


def test_q3_pass_warning_does_not_block_or_drive_recovery() -> None:
    verdict = _verdict(
        q2="shadow",
        q3="enforce",
        reports=[
            _report(report_type="deterministic", decision="PASS"),
            _report(
                report_type="semantic",
                decision="PASS",
                issues=[
                    {
                        "code": error_codes.QUALITY_STRUCTURE_SEVERE_DRIFT,
                        "severity": "warning",
                    }
                ],
            ),
        ],
    )

    assert verdict.deliverable is True
    assert verdict.issue_codes == ()
    assert verdict.q3_state == "PASS"


def test_q0_q1_error_remains_blocking_when_q2_q3_are_shadow() -> None:
    verdict = _verdict(
        q2="shadow",
        q3="shadow",
        reports=[
            _report(
                report_type="deterministic",
                decision="FAIL",
                issues=[
                    {
                        "code": error_codes.QUALITY_TECHNICAL_DECODE_FAILED,
                        "severity": "error",
                    }
                ],
            )
        ],
    )

    assert verdict.deliverable is False
    assert verdict.issue_codes == (
        error_codes.QUALITY_TECHNICAL_DECODE_FAILED,
    )


def test_ab_comparison_receives_rechecked_candidate_quality(monkeypatch) -> None:
    region = RepairRegionV1(
        target_object_id="chair-1",
        source="instance_expected",
        source_asset_content_hash="a" * 64,
        normalized_bbox=(0.1, 0.1, 0.4, 0.4),
        pixel_bbox=(10, 10, 40, 40),
        source_width=100,
        source_height=100,
        padding_policy_version="repair-padding-v1",
    )
    assets = {
        "a": SimpleNamespace(id="a", content_hash="a" * 64),
        "b": SimpleNamespace(id="b", content_hash="b" * 64),
    }

    class _Session:
        def get(self, model, asset_id):
            return assets.get(asset_id)

        def scalar(self, statement):
            return SimpleNamespace(decision_json={"repair_region": region.model_dump(mode="json")})

    captured = {}

    def fake_compare_candidates(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(decision=EDIT_REJECTED_QUALITY)

    monkeypatch.setattr(
        "app.domains.rendering.edit_comparison.compare_candidates",
        fake_compare_candidates,
    )
    pipeline = SimpleNamespace(
        db_session=_Session(),
        _read_asset_bytes=lambda asset: b"image",
    )
    verdict_a = SimpleNamespace(deliverable=False, q3_state="FAIL", new_blocking_issue=False)
    verdict_b = SimpleNamespace(deliverable=False, q3_state="FAIL", new_blocking_issue=True)

    decision = RenderPipeline._compare_candidates_ab(
        pipeline,
        SimpleNamespace(id="scene-1"),
        "a",
        "b",
        verdict_a=verdict_a,
        verdict_b=verdict_b,
    )

    assert decision == EDIT_REJECTED_QUALITY
    assert captured["target_region_improvement"] == "fail"
    assert captured["q3_candidate_result"] == "fail"
    assert captured["new_blocking_issue"] is True
