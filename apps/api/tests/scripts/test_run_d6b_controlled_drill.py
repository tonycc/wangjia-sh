from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.runtime_config import get_effective_config, invalidate_cache
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from scripts import run_d6b_controlled_drill as drill


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    session = factory()
    invalidate_cache()
    try:
        yield session
    finally:
        invalidate_cache()
        session.close()


def _price_per_image() -> dict[str, str]:
    return {
        "currency": "CNY",
        "per_image": "0.10",
        "pricing_version": "test-price-v1",
    }


def _quality_price() -> dict[str, str]:
    return {
        "currency": "CNY",
        "per_input_token": "0.0000012",
        "per_output_token": "0.0000072",
        "pricing_version": "test-token-v1",
    }


def _model(
    *,
    model_id: str,
    name: str,
    tenant_id: str,
    default: bool,
    quality: bool = False,
) -> AiModelConfig:
    params: dict[str, object] = {
        "image_size": "2K",
        "timeout_seconds": 60 if quality else 300,
        "unit_price": _quality_price() if quality else _price_per_image(),
    }
    if quality:
        params["quality_vlm"] = {
            "supports_multi_image": True,
            "supports_structured_json": True,
            "max_images": 4,
            "max_pixels_per_image": 1048576,
            "region": "cn-beijing",
        }
    return AiModelConfig(
        id=model_id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="wanxiang",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://api.example.test/v1",
        model_id="wan2.7-image-pro" if not quality else "qwen3.6-flash",
        api_key_ciphertext="encrypted-test-key",
        parameters_json=params,
        is_default=default,
        verification_status="passed",
    )


def _seed_source(db_session: Session) -> None:
    source = drill.load_manifest().source_tenant_id
    db_session.add_all(
        [
            db_models.Tenant(
                id=source,
                code=source,
                name="stage c source",
                status="active",
            ),
            db_models.Tenant(
                id="ordinary-tenant",
                code="ordinary-tenant",
                name="ordinary",
                status="active",
            ),
            _model(
                model_id="source-primary",
                name="wanxiang-main-repair",
                tenant_id=source,
                default=True,
            ),
            _model(
                model_id="source-quality",
                name="q3-quality-vlm",
                tenant_id=source,
                default=False,
                quality=True,
            ),
            db_models.AdminConfig(
                id="source-rendering",
                tenant_id=source,
                key="rendering",
                value_json={
                    "render_recovery_mode": "execute",
                    "render_recovery_quality_admission_decision": "GO",
                    "render_recovery_quality_admission_record_hash": "a" * 64,
                    "render_quality_model_name": "q3-quality-vlm",
                    "render_repair_model_name": "wanxiang-main-repair",
                },
            ),
            db_models.AdminConfig(
                id="ordinary-rendering",
                tenant_id="ordinary-tenant",
                key="rendering",
                value_json={"render_recovery_mode": "execute"},
            ),
        ]
    )
    db_session.commit()
    invalidate_cache()


def test_frozen_manifest_is_three_calibration_outputs() -> None:
    manifest = drill.load_manifest()

    assert manifest.tenant_id == drill.EXPECTED_TENANT_ID
    assert len(manifest.cases) == 3
    assert manifest.limits.max_generation_attempts == 1
    assert manifest.limits.batch_max_cost_fen == 1500
    assert {case.room_type for case in manifest.cases} == {
        "living_room",
        "bedroom",
        "kitchen",
    }


def test_manifest_rejects_holdout(tmp_path: Path) -> None:
    document = json.loads(drill.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    document["cases"][0]["split"] = "holdout"
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(drill.D6BDrillError, match="calibration"):
        drill.load_manifest(path)


def test_prepare_quarantines_other_execute_tenants_and_freezes_caps(
    db_session: Session,
) -> None:
    _seed_source(db_session)
    manifest = drill.load_manifest()

    result = drill.prepare_drill(db_session, manifest)

    assert result["status"] == "PREPARED"
    assert set(result["quarantined_tenants"]) == {
        manifest.source_tenant_id,
        "ordinary-tenant",
    }
    for tenant_id in (
        manifest.source_tenant_id,
        "ordinary-tenant",
        manifest.tenant_id,
    ):
        assert (
            get_effective_config(db_session, tenant_id).render_recovery_mode
            == "plan_only"
        )
    quality = db_session.scalar(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == manifest.tenant_id,
            AiModelConfig.name == "q3-quality-vlm",
        )
    )
    assert quality is not None
    assert quality.parameters_json["max_call_cost_fen"] == 100
    config = drill._config_row(db_session, manifest.tenant_id, "rendering")
    assert config is not None
    assert config.value_json["render_backup_model_name"] == ""
    assert config.value_json["render_recovery_max_generation_attempts"] == 1
    assert config.value_json["render_recovery_max_total_cost_fen"] == 250
    assert drill.preflight(
        db_session,
        manifest,
        require_prepared=True,
    )["status"] == "READY"


def test_run_exception_always_rolls_back_plan_only_then_off(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest = drill.load_manifest()
    modes: list[str] = []
    state = {"mode": "plan_only"}
    fake_session = SimpleNamespace(commit=lambda: None)

    monkeypatch.setattr(
        drill,
        "preflight",
        lambda *args, **kwargs: {"status": "READY", "blockers": []},
    )
    monkeypatch.setattr(drill, "_per_case_worst_cost_fen", lambda *args: 1)
    monkeypatch.setattr(drill, "_execute_tenants", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        drill,
        "_set_recovery_mode",
        lambda _db, _tenant, mode: (
            modes.append(mode),
            state.update(mode=mode),
        ),
    )
    monkeypatch.setattr(
        drill,
        "get_effective_config",
        lambda *args: SimpleNamespace(render_recovery_mode=state["mode"]),
    )
    monkeypatch.setattr(
        drill,
        "_internal_user",
        lambda *args: SimpleNamespace(id="internal-user"),
    )
    monkeypatch.setattr(
        drill,
        "_materialize_job",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("provider down")),
    )

    report_path = drill.run_drill(
        fake_session,
        manifest,
        label="d6b-test",
        output_root=tmp_path,
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert modes == ["execute", "plan_only", "off"]
    assert report["rollback_sequence"] == ["plan_only", "off"]
    assert report["final_recovery_mode"] == "off"
    assert report["conclusion"] == "STOP"
    assert report["stop_reasons"] == [
        "运行异常: RuntimeError: provider down"
    ]


def test_storage_download_bytes_reads_body_and_closes() -> None:
    body = BytesIO(b"review-image")

    result = drill._storage_download_bytes(SimpleNamespace(body=body))

    assert result == b"review-image"
    assert body.closed is True


def test_review_asset_prefers_selected_and_falls_back_to_latest_candidate() -> None:
    first = SimpleNamespace(object_path="first.png")
    latest = SimpleNamespace(object_path="latest.png")
    selected = SimpleNamespace(object_path="selected.png")

    assert drill._review_asset([first, latest, selected], [selected]) is selected
    assert drill._review_asset([first, latest], []) is latest


@pytest.mark.parametrize(
    ("status", "terminal"),
    [
        ("CREATED", False),
        ("PROCESSING", False),
        ("SUCCEEDED", True),
        ("PARTIAL_READY", True),
        ("FAILED", True),
    ],
)
def test_terminal_statuses_are_safe_to_reuse(status: str, terminal: bool) -> None:
    assert (status in drill.TERMINAL_JOB_STATUSES) is terminal


def test_refresh_report_only_reads_existing_terminal_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest = drill.load_manifest()
    output_dir = tmp_path / "d6b-refresh"
    output_dir.mkdir()
    report_path = output_dir / "drill-report.json"
    report_path.write_text(
        json.dumps(
            {
                "schema_version": drill.REPORT_SCHEMA,
                "manifest_sha256": manifest.sha256,
                "tenant_id": manifest.tenant_id,
                "cases": [],
            }
        ),
        encoding="utf-8",
    )
    jobs = [
        SimpleNamespace(id=f"job-{index}", status="SUCCEEDED")
        for index in range(3)
    ]
    fake_session = SimpleNamespace(scalar=lambda _query: jobs.pop(0))
    monkeypatch.setattr(drill, "_execute_tenants", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        drill,
        "get_effective_config",
        lambda *args: SimpleNamespace(render_recovery_mode="off"),
    )
    monkeypatch.setattr(
        drill,
        "_internal_user",
        lambda *args: SimpleNamespace(id="internal-user"),
    )
    monkeypatch.setattr(
        drill,
        "_case_evidence",
        lambda *args, job, **kwargs: (
            {
                "job_id": job.id,
                "cost_upper_fen": 1,
                "manual_review": None,
            },
            [],
        ),
    )

    refreshed = drill.refresh_report(
        fake_session,
        manifest,
        label="d6b-refresh",
        output_root=tmp_path,
    )
    document = json.loads(refreshed.read_text(encoding="utf-8"))

    assert [case["job_id"] for case in document["cases"]] == [
        "job-0",
        "job-1",
        "job-2",
    ]
    assert document["final_recovery_mode"] == "off"
    assert document["conclusion"] == "AWAITING_MANUAL_REVIEW"


def test_manual_reviews_only_pass_when_all_outputs_pass(tmp_path: Path) -> None:
    report_path = tmp_path / "drill-report.json"
    report_path.write_text(
        json.dumps(
            {
                "schema_version": drill.REPORT_SCHEMA,
                "conclusion": "AWAITING_MANUAL_REVIEW",
                "limits": {"max_jobs": 3},
                "cases": [
                    {"case_id": "case-a", "manual_review": None},
                    {"case_id": "case-b", "manual_review": None},
                    {"case_id": "case-c", "manual_review": None},
                ],
            }
        ),
        encoding="utf-8",
    )

    for case_id in ("case-a", "case-b", "case-c"):
        document = drill.record_review(
            report_path,
            case_id=case_id,
            reviewer="lead-01",
            decision="PASS",
            note="内部演练确认",
        )

    assert document["conclusion"] == "INTERNAL_DRILL_PASS"


@pytest.mark.parametrize("label", ["../escape", "Uppercase", "", "a" * 37])
def test_run_label_rejects_unsafe_paths(label: str) -> None:
    with pytest.raises(drill.D6BDrillError):
        drill._safe_label(label)
