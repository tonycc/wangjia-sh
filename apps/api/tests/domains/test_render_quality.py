import pytest

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.rendering.quality import BasicQualityChecker, QualityCheckError
from app.domains.rendering.schemas import RenderSceneStatus
from app.integrations.ai_render.base import AiRenderResult


def test_basic_quality_checker_rejects_empty_image_bytes() -> None:
    checker = BasicQualityChecker()

    with pytest.raises(QualityCheckError) as error:
        checker.check_render_result(
            scene_id="scene-001",
            result=AiRenderResult(
                image_url="openai://images/img-001",
                image_bytes=b"",
                mime_type="image/png",
                width=1024,
                height=1024,
                provider_request_id="img-001",
            ),
        )

    assert error.value.issues[0].code == "asset_empty"
    assert error.value.issues[0].scene_id == "scene-001"


def test_basic_quality_checker_rejects_invalid_dimensions() -> None:
    checker = BasicQualityChecker(min_width=512, min_height=512)

    with pytest.raises(QualityCheckError) as error:
        checker.check_render_result(
            scene_id="scene-001",
            result=AiRenderResult(
                image_url="mock://render-jobs/job-001/scenes/scene-001.jpg",
                width=128,
                height=256,
                provider_request_id="mock-scene-001",
            ),
        )

    assert error.value.issues[0].code == "asset_dimensions_invalid"
    assert "128x256" in error.value.issues[0].message


def test_basic_quality_checker_rejects_non_public_asset_url() -> None:
    checker = BasicQualityChecker(require_public_url=True)

    with pytest.raises(QualityCheckError) as error:
        checker.check_asset(
            scene_id="scene-001",
            image_url="mock://render-jobs/job-001/scenes/scene-001.jpg",
            width=1024,
            height=768,
        )

    assert error.value.issues[0].code == "asset_url_unreachable"


def test_basic_quality_checker_rejects_succeeded_scene_without_assets() -> None:
    checker = BasicQualityChecker()
    job = db_models.RenderJob(
        id="job-001",
        tenant_id=DEFAULT_TENANT_ID,
        user_id="user-001",
        style_template_id="style-modern-minimal",
        status="SUCCEEDED",
    )
    job.scenes = [
        db_models.RenderScene(
            id="scene-001",
            render_job_id="job-001",
            room_type="living_room",
            status=RenderSceneStatus.SUCCEEDED.value,
        )
    ]

    with pytest.raises(QualityCheckError) as error:
        checker.check_job(job)

    assert error.value.issues[0].code == "scene_asset_missing"
    assert error.value.issues[0].scene_id == "scene-001"
