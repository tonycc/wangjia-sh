import json
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path
from urllib.parse import urlparse

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_db_session  # noqa: E402
from app.domains.rendering.schemas import RenderJobStatus  # noqa: E402
from app.main import app  # noqa: E402
from app.workers import tasks as worker_tasks  # noqa: E402


def main() -> None:
    base_settings = get_settings()
    api_key = (base_settings.openai_api_key or "").strip().strip("\"'“”‘’")
    if not api_key:
        raise SystemExit("AI_INTERIOR_OPENAI_API_KEY is required for live render e2e smoke")

    storage_root = Path(tempfile.mkdtemp(prefix="wangjia-sh-o14-live-smoke-"))
    settings = Settings(
        database_url="sqlite://",
        render_job_queue_backend="inline",
        object_storage_backend="local",
        object_storage_local_root=str(storage_root),
        object_storage_public_base_url="http://testserver/local-storage",
        ai_renderer_mode="openai",
        openai_api_key=api_key,
        openai_base_url=base_settings.openai_base_url,
        openai_image_model=base_settings.openai_image_model,
        openai_image_size=base_settings.openai_image_size,
        openai_image_quality=base_settings.openai_image_quality,
        openai_image_output_format=base_settings.openai_image_output_format,
        openai_request_timeout_seconds=base_settings.openai_request_timeout_seconds,
        daily_free_quota=3,
        admin_api_token="o14-live-smoke-admin-token",
    )

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    original_session_local = worker_tasks.SessionLocal
    worker_tasks.SessionLocal = session_factory

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with TestClient(app, base_url="http://testserver") as client:
            summary = run_smoke(client=client, storage_root=storage_root, settings=settings)
    finally:
        app.dependency_overrides.clear()
        worker_tasks.SessionLocal = original_session_local

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def run_smoke(client: TestClient, storage_root: Path, settings: Settings) -> dict:
    session = post_json(
        client,
        "/api/v1/auth/mock-wechat-login",
        {"openid": "o14-live-smoke-openid"},
    )
    user_headers = {"Authorization": f"Bearer {session['session_token']}"}

    created = post_json(
        client,
        "/api/v1/render-jobs",
        {
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
        headers={**user_headers, "Idempotency-Key": "o14-live-smoke"},
        expected_status=201,
        timeout=240,
    )
    job_id = created["id"]

    user_detail = get_json(client, f"/api/v1/render-jobs/{job_id}", headers=user_headers)
    admin_jobs = get_json(
        client,
        "/api/v1/admin/render-jobs",
        headers={"Authorization": f"Bearer {settings.admin_api_token}"},
    )
    admin_job = next((job for job in admin_jobs if job["id"] == job_id), None)
    if admin_job is None:
        raise AssertionError("created render job is not visible in admin list")

    assert_job_succeeded(user_detail)
    scene_asset_urls = [
        asset["image_url"]
        for scene in user_detail["scenes"]
        for asset in scene["assets"]
    ]
    assert len(scene_asset_urls) == 2
    for image_url in scene_asset_urls:
        assert_static_asset_accessible(client, image_url)

    job_storage_root = storage_root / "render-jobs" / job_id
    scene_files = sorted((job_storage_root / "scenes").glob("*"))
    control_map_files = sorted((job_storage_root / "control-maps").glob("*.png"))
    if len(scene_files) != 2:
        raise AssertionError(f"expected 2 scene images, found {len(scene_files)}")
    if len(control_map_files) != 3:
        raise AssertionError(f"expected 3 control maps, found {len(control_map_files)}")

    return {
        "job_id": job_id,
        "status": user_detail["status"],
        "completed_scene_count": user_detail["completed_scene_count"],
        "failed_scene_count": user_detail["failed_scene_count"],
        "scene_asset_count": len(scene_asset_urls),
        "control_map_count": len(control_map_files),
        "scene_dimensions": sorted(
            {
                f"{asset['width']}x{asset['height']}"
                for scene in user_detail["scenes"]
                for asset in scene["assets"]
            }
        ),
        "scene_file_sizes": [file.stat().st_size for file in scene_files],
        "control_map_file_sizes": [file.stat().st_size for file in control_map_files],
        "storage_root": str(storage_root),
        "admin_visible": True,
    }


def post_json(
    client: TestClient,
    path: str,
    payload: dict,
    headers: dict[str, str] | None = None,
    expected_status: int = 200,
    timeout: int | None = None,
) -> dict:
    response = client.post(path, json=payload, headers=headers, timeout=timeout)
    if response.status_code != expected_status:
        raise AssertionError(f"POST {path} failed: {response.status_code} {response.text}")
    return response.json()


def get_json(client: TestClient, path: str, headers: dict[str, str]) -> dict | list:
    response = client.get(path, headers=headers)
    if response.status_code != 200:
        raise AssertionError(f"GET {path} failed: {response.status_code} {response.text}")
    return response.json()


def assert_job_succeeded(job: dict) -> None:
    if job["status"] != RenderJobStatus.SUCCEEDED.value:
        raise AssertionError(f"render job status is {job['status']}, expected SUCCEEDED")
    if job["completed_scene_count"] != 2 or job["failed_scene_count"] != 0:
        raise AssertionError("render job scene summary is not successful")
    for scene in job["scenes"]:
        if not scene["assets"]:
            raise AssertionError(f"scene {scene['id']} has no render asset")
        for asset in scene["assets"]:
            if asset["width"] != 1024 or asset["height"] != 1024:
                raise AssertionError(f"asset {asset['image_url']} has invalid dimensions")
            if not asset["provider_request_id"]:
                raise AssertionError(f"asset {asset['image_url']} missing provider request id")


def assert_static_asset_accessible(client: TestClient, image_url: str) -> None:
    parsed = urlparse(image_url)
    response = client.get(parsed.path)
    if response.status_code != 200:
        raise AssertionError(f"static asset is not accessible: {image_url}")
    if not response.content:
        raise AssertionError(f"static asset is empty: {image_url}")


if __name__ == "__main__":
    main()
