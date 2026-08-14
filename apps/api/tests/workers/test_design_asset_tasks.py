from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.derivation_service import DerivationRunResult
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetDerivationJob,
    DesignAssetVersion,
)
from app.workers import design_asset_tasks


def _database(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session() as db:
        db.add(
            DesignAsset(
                id="asset",
                tenant_id="tenant",
                code="CHAIR",
                name="Chair",
                semantic_category="chair",
                asset_kind="model",
                content_version="v1",
                status="draft",
                license_status="verified",
                quality_status="pending",
            )
        )
        db.add(
            DesignAssetVersion(
                id="version",
                tenant_id="tenant",
                design_asset_id="asset",
                content_version="v1",
                status="draft",
                license_status="verified",
                quality_status="pending",
                source_object_path="source.fbx",
                source_content_hash="a" * 64,
                source_byte_size=10,
                source_format="fbx",
            )
        )
        db.add(
            DesignAssetDerivationJob(
                id="job",
                tenant_id="tenant",
                design_asset_id="asset",
                design_asset_version_id="version",
                status="queued",
                current_stage="queued",
                source_object_path="source.fbx",
                source_content_hash="a" * 64,
                profile_version=DERIVATION_PROFILE_VERSION,
                profile_hash=derivation_profile_hash(),
                idempotency_key="key",
                attempt_count=0,
            )
        )
        db.commit()
    return Session


def test_converter_command_is_fixed_headless_and_disables_autoexec() -> None:
    settings = Settings(
        model_derivation_blender_executable="/opt/blender/blender",
        model_derivation_converter_script="/app/converter.py",
        model_derivation_timeout_seconds=600,
        model_derivation_stale_after_seconds=900,
    )

    converter = design_asset_tasks._build_converter(settings)

    assert converter.command == (
        "/opt/blender/blender",
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "70",
        "--python",
        "/app/converter.py",
        "--",
    )
    assert converter.timeout_seconds == 600


def test_dispatcher_enqueues_queued_jobs_and_recovers_stale_processing(
    tmp_path: Path, monkeypatch
) -> None:
    Session = _database(tmp_path)
    settings = Settings(
        model_derivation_timeout_seconds=600,
        model_derivation_stale_after_seconds=900,
        model_derivation_dispatch_batch_size=10,
    )
    dispatched: list[str] = []
    monkeypatch.setattr(design_asset_tasks, "SessionLocal", Session)
    monkeypatch.setattr(design_asset_tasks, "get_settings", lambda: settings)
    monkeypatch.setattr(
        design_asset_tasks.process_design_asset_derivation,
        "delay",
        lambda job_id: dispatched.append(job_id),
    )

    assert design_asset_tasks.dispatch_design_asset_derivations() == 1
    assert dispatched == ["job"]

    with Session() as db:
        job = db.get(DesignAssetDerivationJob, "job")
        job.status = "processing"
        job.current_stage = "converting"
        job.attempt_count = 1
        job.updated_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()

    dispatched.clear()
    assert design_asset_tasks.dispatch_design_asset_derivations() == 1
    assert dispatched == ["job"]
    with Session() as db:
        recovered = db.get(DesignAssetDerivationJob, "job")
        assert recovered.status == "queued"
        assert recovered.error_code == "DERIVATION_WORKER_LOST"

        recovered.status = "processing"
        recovered.current_stage = "converting"
        recovered.attempt_count = settings.model_derivation_max_attempts
        recovered.updated_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()

    dispatched.clear()
    assert design_asset_tasks.dispatch_design_asset_derivations() == 0
    assert dispatched == []
    with Session() as db:
        exhausted = db.get(DesignAssetDerivationJob, "job")
        assert exhausted.status == "failed"
        assert exhausted.current_stage == "failed"
        assert exhausted.error_code == "DERIVATION_ATTEMPTS_EXHAUSTED"
        assert exhausted.finished_at is not None


def test_process_task_wires_cpu_worker_dependencies_and_closes_session(
    tmp_path: Path, monkeypatch
) -> None:
    settings = Settings(
        model_derivation_workspace_root=str(tmp_path / "workspaces"),
        model_derivation_min_free_bytes=0,
    )

    class Db:
        closed = False

        def close(self):
            self.closed = True

    db = Db()
    captured = {}

    class Service:
        def __init__(self, actual_db, storage, converter, **kwargs):
            captured.update(
                db=actual_db,
                storage=storage,
                converter=converter,
                kwargs=kwargs,
            )

        def run(self, job_id):
            return DerivationRunResult(job_id=job_id, status="awaiting_review")

    storage = object()
    converter = object()
    monkeypatch.setattr(design_asset_tasks, "get_settings", lambda: settings)
    monkeypatch.setattr(design_asset_tasks, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        design_asset_tasks, "build_design_model_storage", lambda actual: storage
    )
    monkeypatch.setattr(design_asset_tasks, "_build_converter", lambda actual: converter)
    monkeypatch.setattr(design_asset_tasks, "DesignAssetDerivationService", Service)

    result = design_asset_tasks.process_design_asset_derivation("job")

    assert result == {
        "job_id": "job",
        "status": "awaiting_review",
        "error_code": None,
    }
    assert captured["db"] is db
    assert captured["storage"] is storage
    assert captured["converter"] is converter
    assert captured["kwargs"]["max_attempts"] == settings.model_derivation_max_attempts
    assert db.closed is True
