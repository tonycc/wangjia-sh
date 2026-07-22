"""RENDER-002 PBR pipeline service tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.storage import StorageDownload, StorageObject, StorageObjectNotFoundError
from app.db import models as db_models
from app.db.base import Base
from app.domains.design_assets import constants as C
from app.domains.design_assets.schemas import (
    DesignAssetCreate,
    DesignAssetLodCreate,
    PbrMaterialAssetCreate,
)
from app.domains.design_assets.service import DesignAssetCatalogService
from app.domains.rendering.pbr_pipeline import PbrRenderPipeline
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.scenes.canonical import with_content_hash
from app.domains.scenes.service import SceneSpecSnapshotService
from app.domains.styles.style_kit import parse_style_kit_config, style_kit_content_hash
from app.integrations.scene_renderer.canonical import sha256_hex
from app.integrations.scene_renderer.fake import FakeSceneRendererAdapter
from app.workers import tasks as worker_tasks

TENANT_ID = "tenant-a"
PBR_CLAIM_TOKEN = "pbr-worker-token"


class RecordingStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        del content_type
        self.objects[path] = data
        return StorageObject(
            path=path,
            url=f"https://assets.test/{path}",
            content_type="application/octet-stream",
            size_bytes=len(data),
        )

    def put_json(self, path: str, data: Any) -> StorageObject:
        import json

        return self.put_bytes(
            path, "application/json", json.dumps(data).encode("utf-8")
        )

    def open_object(self, path: str) -> StorageDownload:
        if path not in self.objects:
            raise StorageObjectNotFoundError(path)
        data = self.objects[path]
        return StorageDownload(
            body=data,
            content_type="application/octet-stream",
            content_length=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://signed.test/{path}?expires={expires_seconds}"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def _identity_matrix() -> list[float]:
    return [
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]


def _spec_with_style(rect_input):
    from app.domains.scenes.builder import build_scene_spec

    spec = build_scene_spec(rect_input)
    raw_kit = {
        "schema_version": 1,
        "material_slots": {
            "floor": {
                "semantic_category": "generic",
                "role": "floor",
                "tags": [],
                "fallback": "empty",
            },
            "wall": {
                "semantic_category": "generic",
                "role": "wall",
                "tags": [],
                "fallback": "empty",
            },
            "ceiling": {
                "semantic_category": "generic",
                "role": "ceiling",
                "tags": [],
                "fallback": "empty",
            },
        },
        "furniture_sets_by_room": {
            "living_room": [],
            "bedroom": [],
        },
        "lighting_rig": {
            "primary_type": "ambient",
            "color_temperature_k": 4000,
            "intensity": 1.0,
            "placement": "ceiling_center",
        },
        "decoration_rules": [],
        "ai_enhancement": {"enabled": False},
    }
    kit = parse_style_kit_config(raw_kit)
    design = spec.design.model_copy(
        update={"style_kit": kit.model_dump(mode="python")}
    )
    metadata = spec.metadata.model_copy(
        update={
            "style_kit_revision": 1,
            "style_kit_content_hash": style_kit_content_hash(kit),
        }
    )
    return with_content_hash(spec.model_copy(update={"design": design, "metadata": metadata}))


def _seed_job_scene_snapshot(db: Session, rect_input) -> str:
    spec = _spec_with_style(rect_input)
    user = db_models.User(id="user-pbr", openid="openid-pbr")
    style = db_models.StyleTemplate(
        id="style-pbr",
        code="modern",
        name="现代",
        description="d",
        enabled=True,
        prompt_config={},
    )
    floorplan = db_models.FloorPlanSnapshot(
        id="fp-pbr",
        source_plan_id="plan-pbr",
        city="深圳",
        community_name="c",
        name="n",
        area_square_meters=16,
        room_summary="1室",
    )
    structure = db_models.StructureSnapshot(
        id=spec.metadata.structure_snapshot_id,
        floor_plan_snapshot_id=floorplan.id,
        rooms=[],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    db.add_all([user, style, floorplan, structure])
    db.flush()
    snapshot = SceneSpecSnapshotService(db).create(tenant_id=TENANT_ID, spec=spec)
    job = db_models.RenderJob(
        id="job-pbr",
        tenant_id=TENANT_ID,
        user_id=user.id,
        floor_plan_snapshot_id=floorplan.id,
        structure_snapshot_id=structure.id,
        style_template_id=style.id,
        status=RenderJobStatus.QUEUED.value,
    )
    scene = db_models.RenderScene(
        id="scene-pbr",
        render_job_id=job.id,
        room_type="客厅",
        structure_room_id=snapshot.target_room_id,
        scene_spec_snapshot_id=snapshot.id,
        status=RenderSceneStatus.SUCCEEDED.value,
        selected_asset_id="selected-ai",
        claim_token=PBR_CLAIM_TOKEN,
        claimed_at=datetime.now(UTC),
        heartbeat_at=datetime.now(UTC),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    selected = db_models.RenderAsset(
        id="selected-ai",
        render_scene_id=scene.id,
        image_url="https://signed.test/selected.png",
        width=512,
        height=512,
        status="selected",
    )
    db.add_all([job, scene, selected])
    db.commit()
    return scene.id


def _seed_assets(db: Session, storage: RecordingStorage) -> None:
    svc = DesignAssetCatalogService(db)
    for code, category in (("sofa", "sofa"), ("table", "table")):
        asset = svc.create_design_asset(
            tenant_id=TENANT_ID,
            data=DesignAssetCreate(
                code=code,
                name=code,
                semantic_category=category,
                asset_kind=C.ASSET_KIND_FURNITURE,
                content_version="v1",
                source_uri=f"design-assets/{TENANT_ID}/{code}/source.glb",
                width_mm=2000,
                depth_mm=800,
                height_mm=700,
                license_status=C.LICENSE_STATUS_VERIFIED,
                license_name="internal",
                quality_status=C.QUALITY_STATUS_PASSED,
                canonical_frame_version=1,
                source_to_canonical_matrix_json=_identity_matrix(),
                canonical_bounds_json={
                    "min_m": {"x": -1.0, "y": 0.0, "z": -0.4},
                    "max_m": {"x": 1.0, "y": 0.8, "z": 0.4},
                },
                canonical_forward_axis="+Z",
            ),
        )
        for purpose in (C.LOD_PURPOSE_PREVIEW, C.LOD_PURPOSE_RENDER):
            blob = f"{code}:{purpose}:glb".encode()
            uri = f"design-assets/{TENANT_ID}/{code}/{purpose}.glb"
            storage.objects[uri] = blob
            svc.add_design_asset_lod(
                tenant_id=TENANT_ID,
                design_asset_id=asset.id,
                data=DesignAssetLodCreate(
                    purpose=purpose,
                    content_version="v1",
                    uri=uri,
                    content_hash=sha256_hex(blob),
                    byte_size=len(blob),
                    quality_status=C.QUALITY_STATUS_PASSED,
                ),
            )
        svc.activate_design_asset(tenant_id=TENANT_ID, asset_id=asset.id)
    pbr = svc.create_pbr_material_asset(
        tenant_id=TENANT_ID,
        data=PbrMaterialAssetCreate(
            code="generic",
            name="generic",
            semantic_category="generic",
            content_version="v1",
            base_color_uri="materials/generic/base.png",
            render_params_json={
                "texture_files": {
                    "base_color": {
                        "object_path": "materials/generic/base.png",
                        "sha256": sha256_hex(b"generic-base-texture"),
                        "byte_size": len(b"generic-base-texture"),
                        "content_type": "image/png",
                        "license_id": "internal",
                        "quality_version": "v1",
                    }
                }
            },
            texture_set_hash="b" * 64,
            physical_width_mm=1000,
            physical_height_mm=1000,
            license_status=C.LICENSE_STATUS_VERIFIED,
            license_name="internal",
            quality_status=C.QUALITY_STATUS_PASSED,
        ),
    )
    storage.objects["materials/generic/base.png"] = b"generic-base-texture"
    svc.activate_pbr_material_asset(tenant_id=TENANT_ID, asset_id=pbr.id)
    db.commit()


def _pipeline(db: Session, storage: RecordingStorage, adapter, *, enabled: bool):
    return PbrRenderPipeline(
        db_session=db,
        storage=storage,
        renderer=adapter,
        settings=Settings(
            pbr_base_pipeline_enabled=enabled,
            scene_renderer_mode="fake",
            scene_renderer_timeout_seconds=30,
        ),
    )


def _enabled_settings(**overrides) -> Settings:
    values = {
        "pbr_base_pipeline_enabled": True,
        "scene_renderer_mode": "fake",
        "scene_renderer_timeout_seconds": 30,
    }
    values.update(overrides)
    return Settings(**values)


def test_pbr_pipeline_disabled_does_not_write_attempt_or_asset(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    adapter = FakeSceneRendererAdapter()

    result = _pipeline(db_session, storage, adapter, enabled=False).run_scene(
        scene_id=scene_id
    )

    assert result is None
    assert adapter.render_calls == 0
    assert db_session.scalars(select(db_models.RenderAttempt)).all() == []
    assert len(db_session.scalars(select(db_models.RenderAsset)).all()) == 1


def test_pbr_worker_disabled_does_not_claim_scene(
    db_session, rect_input, monkeypatch
) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    scene.claim_token = None
    scene.claimed_at = None
    scene.heartbeat_at = None
    scene.lease_expires_at = None
    db_session.commit()
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda session, tenant_id: Settings(pbr_base_pipeline_enabled=False),
    )
    monkeypatch.setattr(
        worker_tasks,
        "build_storage",
        lambda settings: pytest.fail("disabled PBR worker must not build storage"),
    )
    monkeypatch.setattr(
        worker_tasks,
        "build_scene_renderer",
        lambda settings: pytest.fail("disabled PBR worker must not build renderer"),
    )

    assert worker_tasks.render_pbr_scene.run(scene_id) is None

    refreshed = db_session.get(db_models.RenderScene, scene_id)
    assert refreshed is not None
    assert refreshed.claim_token is None
    assert refreshed.claimed_at is None
    assert refreshed.heartbeat_at is None
    assert refreshed.lease_expires_at is None
    assert db_session.scalars(select(db_models.RenderAttempt)).all() == []


def test_pbr_pipeline_requires_claim_token_when_enabled(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)

    with pytest.raises(Exception, match="fencing_failed"):
        _pipeline(
            db_session,
            storage,
            FakeSceneRendererAdapter(),
            enabled=True,
        ).run_scene(scene_id=scene_id)


def test_pbr_pipeline_shadow_execution_does_not_require_or_write_scene_lease(
    db_session, rect_input
) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    scene.claim_token = None
    scene.claimed_at = None
    scene.heartbeat_at = None
    scene.lease_expires_at = None
    db_session.commit()

    asset = _pipeline(
        db_session, storage, FakeSceneRendererAdapter(), enabled=True
    ).run_scene(scene_id=scene_id, enforce_scene_fencing=False)

    db_session.refresh(scene)
    assert asset is not None
    assert asset.variant == "pbr_base"
    assert scene.claim_token is None
    assert scene.claimed_at is None
    assert scene.heartbeat_at is None
    assert scene.lease_expires_at is None


def test_pbr_pipeline_writes_candidate_without_touching_selected(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    adapter = FakeSceneRendererAdapter()

    asset = _pipeline(db_session, storage, adapter, enabled=True).run_scene(
        scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN
    )

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    assert scene.selected_asset_id == "selected-ai"
    assert asset is not None
    assert asset.status == "candidate"
    assert asset.variant == "pbr_base"
    assert asset.object_path in storage.objects
    attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "pbr_render"
        )
    )
    assert attempt is not None
    assert attempt.status == "SUCCEEDED"
    assert attempt.asset_id == asset.id
    assert attempt.compiled_scene_artifact_id is not None


def test_pbr_pipeline_reuses_successful_asset_idempotently(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    adapter = FakeSceneRendererAdapter()
    pipeline = _pipeline(db_session, storage, adapter, enabled=True)

    first = pipeline.run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)
    second = pipeline.run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)

    assert first is not None and second is not None
    assert second.id == first.id
    assert adapter.render_calls == 1
    assert len(
        db_session.scalars(
            select(db_models.RenderAttempt).where(
                db_models.RenderAttempt.attempt_type == "pbr_render"
            )
        ).all()
    ) == 1


def test_pbr_pipeline_rerenders_when_renderer_config_changes(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)

    first_adapter = FakeSceneRendererAdapter(renderer_config_hash="1" * 64)
    second_adapter = FakeSceneRendererAdapter(renderer_config_hash="2" * 64)
    first = PbrRenderPipeline(
        db_session=db_session,
        storage=storage,
        renderer=first_adapter,
        settings=_enabled_settings(),
    ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)
    second = PbrRenderPipeline(
        db_session=db_session,
        storage=storage,
        renderer=second_adapter,
        settings=_enabled_settings(),
    ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)

    assert first is not None and second is not None
    assert second.id != first.id
    assert second.renderer_config_hash == "2" * 64
    assert first_adapter.render_calls == 1
    assert second_adapter.render_calls == 1


def test_pbr_pipeline_stages_and_hash_checks_all_inputs(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    storage.objects.pop(f"design-assets/{TENANT_ID}/sofa/render.glb")

    with pytest.raises(Exception, match="input_object_missing"):
        PbrRenderPipeline(
            db_session=db_session,
            storage=storage,
            renderer=FakeSceneRendererAdapter(),
            settings=_enabled_settings(),
        ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)

    attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "pbr_render"
        )
    )
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.error_code == "input_object_missing"


def test_pbr_pipeline_refuses_stale_claim_token(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    scene.claim_token = "live-worker"
    scene.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)
    db_session.commit()

    with pytest.raises(Exception, match="fencing_failed"):
        PbrRenderPipeline(
            db_session=db_session,
            storage=storage,
            renderer=FakeSceneRendererAdapter(),
            settings=_enabled_settings(),
        ).run_scene(scene_id=scene_id, claim_token="dead-worker")

    assert db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.variant == "pbr_base")
    ).all() == []


def test_pbr_pipeline_refences_before_asset_commit(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    scene.claim_token = "live-worker"
    scene.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)
    db_session.commit()

    class ReclaimingAdapter(FakeSceneRendererAdapter):
        def render(self, *args, **kwargs):
            bundle = super().render(*args, **kwargs)
            db_session.execute(
                db_models.RenderScene.__table__.update()
                .where(db_models.RenderScene.id == scene_id)
                .values(claim_token="reclaimed-worker")
            )
            db_session.commit()
            return bundle

    with pytest.raises(Exception, match="fencing_failed"):
        PbrRenderPipeline(
            db_session=db_session,
            storage=storage,
            renderer=ReclaimingAdapter(),
            settings=_enabled_settings(),
        ).run_scene(scene_id=scene_id, claim_token="live-worker")

    attempts = db_session.scalars(select(db_models.RenderAttempt)).all()
    assert len(attempts) == 1
    assert attempts[0].status == "FAILED"
    assert attempts[0].error_code == "fencing_failed"
    assert db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.variant == "pbr_base")
    ).all() == []


def test_pbr_pipeline_marks_attempt_failed_on_unexpected_renderer_error(
    db_session, rect_input
) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)

    class ExplodingAdapter(FakeSceneRendererAdapter):
        def render(self, *args, **kwargs):
            raise RuntimeError("missing output file")

    with pytest.raises(Exception, match="renderer_failed"):
        PbrRenderPipeline(
            db_session=db_session,
            storage=storage,
            renderer=ExplodingAdapter(),
            settings=_enabled_settings(),
        ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.error_code == "renderer_failed"


def test_pbr_pipeline_stored_package_matches_db_artifact(
    db_session, rect_input,
) -> None:
    """Stored package object matches CompiledSceneArtifact DB row."""
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)
    adapter = FakeSceneRendererAdapter()

    asset = _pipeline(
        db_session, storage, adapter, enabled=True,
    ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)
    assert asset is not None

    # Find the CompiledSceneArtifact
    artifact = db_session.scalar(
        select(db_models.CompiledSceneArtifact).where(
            db_models.CompiledSceneArtifact.artifact_kind == "render"
        )
    )
    assert artifact is not None

    # Read stored package from object storage
    stored_bytes = storage.objects[artifact.manifest_object_path]

    # DB manifest_canonical_json matches stored bytes
    assert artifact.manifest_canonical_json == stored_bytes.decode()

    # Stored package is deserializable as V2
    from app.integrations.scene_renderer.base import (
        RenderScenePackageV1,
    )

    reloaded = RenderScenePackageV1.model_validate_json(stored_bytes)
    assert reloaded.schema_version == 2

    # Logical hash matches DB manifest_content_hash
    from app.domains.scene_compiler.compiler import (
        package_content_hash as _pkg_hash,
    )

    assert _pkg_hash(reloaded) == artifact.manifest_content_hash


def test_pbr_pipeline_quality_gate_failure_creates_audit_trail(db_session, rect_input) -> None:
    """Quality gate failure: quality_check attempt FAILED, no candidate asset."""
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)

    class BlankImageAdapter(FakeSceneRendererAdapter):
        """Adapter that produces a blank (solid black) PBR image."""

        def render(self, *args, **kwargs):
            bundle = super().render(*args, **kwargs)
            # Replace pbr_base.png with a solid black image
            from io import BytesIO

            from PIL import Image

            w = bundle.manifest.width_px
            h = bundle.manifest.height_px
            img = Image.new("RGB", (w, h), (0, 0, 0))
            buf = BytesIO()
            img.save(buf, format="PNG")
            blank_bytes = buf.getvalue()
            from app.integrations.scene_renderer.canonical import sha256_hex as _sha

            bundle.files["pbr_base.png"] = blank_bytes
            bundle.manifest.output_files["pbr_base.png"] = (
                bundle.manifest.output_files["pbr_base.png"].model_copy(
                    update={"sha256": _sha(blank_bytes), "byte_size": len(blank_bytes)}
                )
            )
            return bundle

    with pytest.raises(Exception, match="quality_gate_failed"):
        PbrRenderPipeline(
            db_session=db_session,
            storage=storage,
            renderer=BlankImageAdapter(),
            settings=_enabled_settings(),
        ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)

    # Verify quality_check attempt was created and failed
    quality_attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "quality_check"
        )
    )
    assert quality_attempt is not None
    assert quality_attempt.status == "FAILED"
    assert quality_attempt.error_code is not None
    assert quality_attempt.output_manifest_hash is not None  # report hash recorded

    # Verify pbr_render attempt was marked as quality-rejected
    pbr_attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "pbr_render"
        )
    )
    assert pbr_attempt is not None
    assert pbr_attempt.status == "FAILED"
    assert "quality_rejected" in (pbr_attempt.error_code or "")

    # No candidate asset created
    assert db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.variant == "pbr_base")
    ).all() == []


def test_pbr_pipeline_rejects_output_over_configured_size(db_session, rect_input) -> None:
    scene_id = _seed_job_scene_snapshot(db_session, rect_input)
    storage = RecordingStorage()
    _seed_assets(db_session, storage)

    with pytest.raises(Exception, match="output_too_large"):
        PbrRenderPipeline(
            db_session=db_session,
            storage=storage,
            renderer=FakeSceneRendererAdapter(),
            settings=_enabled_settings(scene_renderer_max_output_bytes=1),
        ).run_scene(scene_id=scene_id, claim_token=PBR_CLAIM_TOKEN)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.error_code == "output_too_large"
