from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.identity.models import Tenant
from scripts import run_q3_shadow_pilot as pilot
from scripts.run_q3_shadow_pilot import (
    Q3PilotRunError,
    _FakeQualityAdapter,
    _positive_price,
    _prepare_isolated_tenant,
    _read_cases,
    _run_case,
    _set_job_recovery_mode,
    _set_tenant_recovery_mode,
    run_pilot,
)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _current_snapshot() -> dict[str, object]:
    return {
        "control_map_style": "solid",
        "furniture_control_style": "semantic_footprint_v1",
        "render_mode": "edit",
        "recovery": {"policy_version": "recovery-v1"},
    }


def _seed_job_graph(db_session: Session, *, tenant_id: str = "tenant-pilot") -> db_models.RenderJob:
    db_session.add_all(
        [
            Tenant(id=tenant_id, code=tenant_id, name="Pilot test tenant"),
            db_models.User(id="pilot-user", openid="pilot-user-openid"),
            db_models.StyleTemplate(
                id="pilot-style",
                code="modern_minimal",
                name="Modern minimal",
                description="test",
                enabled=True,
                prompt_config={},
            ),
        ]
    )
    job = db_models.RenderJob(
        id="pilot-job",
        tenant_id=tenant_id,
        user_id="pilot-user",
        style_template_id="pilot-style",
        status="QUEUED",
        renderer_config_snapshot_json=_current_snapshot(),
    )
    db_session.add_all(
        [
            job,
            db_models.RenderScene(
                id="pilot-scene", render_job_id=job.id, room_type="living_room", status="PENDING"
            ),
        ]
    )
    db_session.commit()
    return job


def _model(*, model_id: str, tenant_id: str, name: str, is_default: bool) -> AiModelConfig:
    return AiModelConfig(
        id=model_id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="wanxiang",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://api.example.test/v1",
        model_id=f"remote-{model_id}",
        api_key_ciphertext="test-ciphertext",
        parameters_json={"quality": "low", "render_mode": "edit"},
        is_default=is_default,
        verification_status="passed",
    )


def test_pilot_manifest_expands_to_exactly_thirty_fixture_backed_outputs() -> None:
    manifest = Path(__file__).resolve().parents[2] / "eval/manifests/q3-pilot-30-v1.json"

    cases = _read_cases(manifest)

    assert len(cases) == 30
    assert len({(case.case_id, case.output_index) for case in cases}) == 30
    assert all(case.fixture_path.exists() for case in cases)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        (0, False),
        ("0", False),
        ({"per_image": 0}, False),
        ({"per_image": "0.02"}, True),
        ("0.01", True),
    ],
)
def test_real_pilot_cost_gate_rejects_zero_or_missing_prices(value: object, expected: bool) -> None:
    assert _positive_price(value) is expected


def test_pilot_manifest_rejects_the_wrong_output_count(tmp_path: Path) -> None:
    manifest = tmp_path / "pilot.json"
    manifest.write_text(
        '{"schema_version":"eval-manifest-v1","cases":[]}', encoding="utf-8"
    )

    with pytest.raises(Q3PilotRunError, match="30"):
        _read_cases(manifest)


def test_fake_quality_adapter_returns_a_receipted_q3_result() -> None:
    request = type("Request", (), {"images": (1, 2, 3, 4)})()

    result = _FakeQualityAdapter().evaluate(request)

    assert result.report.decision == "PASS"
    assert result.response_hash


def test_prepare_isolated_tenant_creates_tenant_and_clones_frozen_models(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_tenant_id = "source-pilot"
    db_session.add_all(
        [
            Tenant(id=source_tenant_id, code=source_tenant_id, name="Source pilot tenant"),
            _model(
                model_id="primary-model",
                tenant_id=source_tenant_id,
                name="primary",
                is_default=True,
            ),
            _model(
                model_id="quality-model",
                tenant_id=source_tenant_id,
                name="quality",
                is_default=False,
            ),
            db_models.AdminConfig(
                id="source-rendering-config",
                tenant_id=source_tenant_id,
                key="rendering",
                value_json={"render_recovery_mode": "off"},
            ),
        ]
    )
    db_session.commit()
    monkeypatch.setattr(
        pilot,
        "get_effective_config",
        lambda *_: SimpleNamespace(render_quality_model_name="quality"),
    )
    monkeypatch.setattr(pilot, "invalidate_cache", lambda *_: None)

    tenant_id = _prepare_isolated_tenant(
        db_session, source_tenant_id=source_tenant_id, label="C9 execute"
    )

    assert tenant_id == "q3-pilot-c9-execute"
    assert db_session.get(Tenant, tenant_id) is not None
    clones = db_session.scalars(
        select(AiModelConfig).where(AiModelConfig.tenant_id == tenant_id)
    ).all()
    assert {(model.name, model.is_default) for model in clones} == {
        ("primary", True),
        ("quality", False),
    }
    config = db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == "rendering",
        )
    )
    assert config is not None
    assert config.value_json == {
        "render_recovery_mode": "off",
        "render_quality_model_name": "quality",
    }


def test_recovery_mode_overrides_tenant_and_frozen_job_snapshot(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _seed_job_graph(db_session)
    monkeypatch.setattr(pilot, "invalidate_cache", lambda *_: None)

    _set_tenant_recovery_mode(db_session, job.tenant_id, "execute")
    _set_job_recovery_mode(db_session, job, "execute")

    config = db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == job.tenant_id,
            db_models.AdminConfig.key == "rendering",
        )
    )
    assert config is not None
    assert config.value_json == {"render_recovery_mode": "execute"}
    db_session.refresh(job)
    assert job.renderer_config_snapshot_json == {
        **_current_snapshot(),
        "recovery": {"policy_version": "recovery-v1", "mode": "execute"},
    }


def test_run_case_uses_candidate_when_execute_cannot_select_an_asset(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _seed_job_graph(db_session)
    calls: list[dict[str, str]] = []

    class CandidateOnlyPipeline:
        def __init__(self, **_: object) -> None:
            pass

        def run(self, job_id: str) -> None:
            scene = db_session.scalar(
                select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
            )
            assert scene is not None
            db_session.add(
                db_models.RenderAsset(
                    id="candidate-asset",
                    render_scene_id=scene.id,
                    image_url="https://assets.test/candidate.png",
                    width=8,
                    height=8,
                    status="candidate",
                    content_hash="ab" * 32,
                )
            )
            stored_job = db_session.get(db_models.RenderJob, job_id)
            assert stored_job is not None
            stored_job.status = "FAILED"
            db_session.commit()

    monkeypatch.setattr(pilot, "RenderPipeline", CandidateOnlyPipeline)
    monkeypatch.setattr(
        pilot.quality_tasks,
        "run_quality_evaluation",
        lambda payload, **_: calls.append(payload),
    )

    scene, asset = _run_case(
        db_session,
        job=job,
        tenant_id=job.tenant_id,
        mode="fake",
        storage=object(),
    )

    assert scene.id == "pilot-scene"
    assert asset.id == "candidate-asset"
    assert calls == [
        {
            "tenant_id": job.tenant_id,
            "render_scene_id": scene.id,
            "render_asset_id": asset.id,
        }
    ]


def test_run_case_reuses_failed_execute_candidate_without_duplicate_calls(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _seed_job_graph(db_session)
    scene = db_session.get(db_models.RenderScene, "pilot-scene")
    assert scene is not None
    job.status = "FAILED"
    job.renderer_config_snapshot_json = {
        **_current_snapshot(),
        "recovery": {"policy_version": "recovery-v1", "mode": "execute"},
    }
    scene.status = "FAILED"
    db_session.add(
        db_models.RenderAsset(
            id="failed-execute-candidate",
            render_scene_id=scene.id,
            image_url="https://assets.test/failed-execute.png",
            width=8,
            height=8,
            status="candidate",
            content_hash="cd" * 32,
        )
    )
    db_session.commit()
    monkeypatch.setattr(
        pilot,
        "RenderPipeline",
        lambda **_: pytest.fail("FAILED execute candidate 续跑不得重进 pipeline"),
    )
    monkeypatch.setattr(
        pilot.quality_tasks,
        "run_quality_evaluation",
        lambda *_args, **_kwargs: pytest.fail("execute pipeline 后不得重复运行 Q3"),
    )

    returned_scene, asset = _run_case(
        db_session,
        job=job,
        tenant_id=job.tenant_id,
        mode="fake",
        storage=object(),
    )

    assert returned_scene.id == scene.id
    assert asset.id == "failed-execute-candidate"


def test_run_case_execute_pipeline_does_not_dispatch_post_quality(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _seed_job_graph(db_session)
    job.renderer_config_snapshot_json = {
        **_current_snapshot(),
        "recovery": {"policy_version": "recovery-v1", "mode": "execute"},
    }
    db_session.commit()

    class CandidateFirstPipeline:
        def __init__(self, **_: object) -> None:
            pass

        def run(self, job_id: str) -> None:
            scene = db_session.scalar(
                select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
            )
            assert scene is not None
            db_session.add(
                db_models.RenderAsset(
                    id="new-execute-candidate",
                    render_scene_id=scene.id,
                    image_url="https://assets.test/new-execute.png",
                    width=8,
                    height=8,
                    status="candidate",
                    content_hash="ef" * 32,
                )
            )
            stored_job = db_session.get(db_models.RenderJob, job_id)
            assert stored_job is not None
            stored_job.status = "FAILED"
            db_session.commit()

    monkeypatch.setattr(pilot, "RenderPipeline", CandidateFirstPipeline)
    monkeypatch.setattr(
        pilot.quality_tasks,
        "run_quality_evaluation",
        lambda *_args, **_kwargs: pytest.fail("execute pipeline 后不得重复运行 Q3"),
    )

    scene, asset = _run_case(
        db_session,
        job=job,
        tenant_id=job.tenant_id,
        mode="fake",
        storage=object(),
    )

    assert scene.id == "pilot-scene"
    assert asset.id == "new-execute-candidate"


def test_run_pilot_no_isolate_uses_source_tenant_without_cloning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeSession:
        def close(self) -> None:
            pass

    recovery_tenants: list[str] = []
    monkeypatch.setattr(pilot, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(pilot, "_read_cases", lambda _: [])
    monkeypatch.setattr(pilot, "_pilot_user", lambda _: object())
    monkeypatch.setattr(
        pilot,
        "_prepare_isolated_tenant",
        lambda **_: pytest.fail("--no-isolate 不得克隆 tenant"),
    )
    monkeypatch.setattr(
        pilot,
        "_set_tenant_recovery_mode",
        lambda _, tenant_id, __: recovery_tenants.append(tenant_id),
    )

    bindings = run_pilot(
        manifest_path=tmp_path / "ignored.json",
        output_dir=tmp_path / "out",
        source_tenant_id="system_default",
        label="execute-fixed-set",
        mode="fake",
        recovery_mode_override="execute",
        no_isolate=True,
    )

    assert recovery_tenants == ["system_default"]
    document = json.loads(bindings.read_text(encoding="utf-8"))
    assert document["tenant_id"] == "system_default"
    assert document["bindings"] == []
