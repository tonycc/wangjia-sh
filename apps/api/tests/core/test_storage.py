import json
from collections.abc import Generator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.storage import StoragePathError, build_storage
from app.core.storage_local import LocalStorage
from app.core.storage_s3 import S3Storage
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.schemas import CreateRenderJobRequest
from app.domains.rendering.service import NoopRenderJobQueue, RenderJobService
from app.integrations.ai_render.mock import MockAiRenderAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.main import app


class FakeS3Client:
    def __init__(self) -> None:
        self.put_calls: list[dict] = []
        self.presign_calls: list[dict] = []

    def put_object(self, **kwargs) -> None:
        self.put_calls.append(kwargs)

    def generate_presigned_url(
        self,
        ClientMethod: str,
        Params: dict,
        ExpiresIn: int,
    ) -> str:
        self.presign_calls.append(
            {
                "ClientMethod": ClientMethod,
                "ExpiresIn": ExpiresIn,
                "Params": Params,
            }
        )
        return f"https://signed.test/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_local_storage_writes_json_bytes_and_signed_urls(tmp_path) -> None:
    storage = LocalStorage(root=tmp_path, public_base_url="http://assets.test")

    json_object = storage.put_json("snapshots/raw.json", {"name": "阳光花园"})
    bytes_object = storage.put_bytes("renders/scene.jpg", "image/jpeg", b"fake-image")
    signed_url = storage.signed_url("renders/scene.jpg", expires_seconds=60)

    assert json_object.path == "snapshots/raw.json"
    assert json_object.url == "http://assets.test/snapshots/raw.json"
    assert json_object.content_type == "application/json"
    assert json.loads((tmp_path / "snapshots/raw.json").read_text(encoding="utf-8")) == {
        "name": "阳光花园"
    }
    assert bytes_object.size_bytes == len(b"fake-image")
    assert (tmp_path / "renders/scene.jpg").read_bytes() == b"fake-image"
    assert signed_url == "http://assets.test/renders/scene.jpg?expires=60"


def test_local_storage_rejects_unsafe_paths(tmp_path) -> None:
    storage = LocalStorage(root=tmp_path, public_base_url="http://assets.test")

    for unsafe_path in ["", "/absolute/path.json", "../escape.json", "safe/../escape.json"]:
        with pytest.raises(StoragePathError):
            storage.put_json(unsafe_path, {"unsafe": True})


def test_local_storage_route_serves_files_from_configured_root(tmp_path) -> None:
    stored = LocalStorage(
        root=tmp_path,
        public_base_url="http://testserver/local-storage",
    ).put_bytes("renders/scene.jpg", "image/jpeg", b"fake-image")
    app.dependency_overrides[get_settings] = lambda: Settings(
        object_storage_backend="local",
        object_storage_local_root=str(tmp_path),
        object_storage_public_base_url="http://testserver/local-storage",
    )
    try:
        with TestClient(app) as client:
            response = client.get(stored.url.removeprefix("http://testserver"))
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.content == b"fake-image"
    assert response.headers["content-type"] == "image/jpeg"


def test_local_storage_route_rejects_missing_unsafe_and_non_local_paths(tmp_path) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        object_storage_backend="local",
        object_storage_local_root=str(tmp_path),
    )
    try:
        client = TestClient(app)
        missing_response = client.get("/local-storage/not-found.jpg")
        unsafe_response = client.get("/local-storage/../secret.txt")
    finally:
        app.dependency_overrides.clear()

    app.dependency_overrides[get_settings] = lambda: Settings(
        object_storage_backend="s3",
        object_storage_local_root=str(tmp_path),
    )
    try:
        with TestClient(app) as client:
            non_local_response = client.get("/local-storage/renders/scene.jpg")
    finally:
        app.dependency_overrides.clear()

    assert missing_response.status_code == 404
    assert unsafe_response.status_code == 404
    assert non_local_response.status_code == 404


def test_s3_storage_puts_objects_and_generates_signed_urls() -> None:
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-test",
        region="ap-southeast-1",
        endpoint_url="https://minio.test",
        access_key_id="access-key",
        secret_access_key="secret-key",
        client=client,
    )

    stored = storage.put_json("snapshots/raw.json", {"plan_id": "plan-001"})
    url = storage.signed_url("snapshots/raw.json", expires_seconds=120)

    assert stored.path == "snapshots/raw.json"
    assert stored.url == "s3://ai-interior-test/snapshots/raw.json"
    assert client.put_calls == [
        {
            "Body": b'{"plan_id":"plan-001"}',
            "Bucket": "ai-interior-test",
            "ContentType": "application/json",
            "Key": "snapshots/raw.json",
        }
    ]
    assert url == "https://signed.test/ai-interior-test/snapshots/raw.json?expires=120"
    assert client.presign_calls[0]["ClientMethod"] == "get_object"


def test_build_storage_returns_local_or_s3(tmp_path) -> None:
    local_settings = SimpleNamespace(
        object_storage_backend="local",
        object_storage_bucket="ai-interior-local",
        object_storage_local_root=str(tmp_path),
        object_storage_public_base_url="http://assets.test",
    )
    s3_settings = SimpleNamespace(
        object_storage_access_key_id="access-key",
        object_storage_backend="s3",
        object_storage_bucket="ai-interior-s3",
        object_storage_endpoint_url="https://minio.test",
        object_storage_region="ap-southeast-1",
        object_storage_secret_access_key="secret-key",
    )

    assert isinstance(build_storage(local_settings), LocalStorage)
    assert isinstance(build_storage(s3_settings, s3_client=FakeS3Client()), S3Storage)


def test_floorplan_service_stores_raw_snapshots(
    db_session: Session,
    tmp_path,
) -> None:
    storage = LocalStorage(root=tmp_path, public_base_url="http://assets.test")
    service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        storage=storage,
    )

    response = service.create_snapshots("kjl-sz-sunshine-a2")

    raw_path = tmp_path / "kujiale/floorplans/kjl-sz-sunshine-a2/raw.json"
    mesh_path = tmp_path / "kujiale/floorplans/kjl-sz-sunshine-a2/mesh.json"
    assert response.floor_plan_snapshot.raw_snapshot_url == (
        "http://assets.test/kujiale/floorplans/kjl-sz-sunshine-a2/raw.json"
    )
    assert response.structure_snapshot.raw_snapshot_url == (
        "http://assets.test/kujiale/floorplans/kjl-sz-sunshine-a2/mesh.json"
    )
    assert json.loads(raw_path.read_text(encoding="utf-8"))["plan_id"] == "kjl-sz-sunshine-a2"
    assert json.loads(mesh_path.read_text(encoding="utf-8"))["roomInfoList"]


def test_render_pipeline_stores_mock_render_assets(
    db_session: Session,
    tmp_path,
) -> None:
    user = db_models.User(id="user-001", openid="mock-openid-storage-001")
    db_session.add(user)
    db_session.commit()
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=NoopRenderJobQueue(),
    )
    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
        ),
    )
    storage = LocalStorage(root=tmp_path, public_base_url="http://assets.test")

    RenderPipeline(
        db_session=db_session,
        renderer=MockAiRenderAdapter(),
        storage=storage,
    ).run(job.id)

    assets = db_session.scalars(select(db_models.RenderAsset)).all()
    assert len(assets) == 2
    for asset in assets:
        assert asset.image_url == f"http://assets.test/render-jobs/{job.id}/scenes/{asset.scene.id}.jpg"
        stored_file = tmp_path / f"render-jobs/{job.id}/scenes/{asset.scene.id}.jpg"
        assert stored_file.read_bytes().startswith(b"mock://render-jobs/")
