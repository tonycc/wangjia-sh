import json
from collections.abc import Generator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import (
    StoragePathError,
    build_design_model_storage,
    build_storage,
    normalize_storage_path,
)
from app.core.storage_s3 import S3Storage
from app.core.storage_signing import verify_storage_signature
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.schemas import CreateRenderJobRequest
from app.domains.rendering.service import RenderJobService
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.ai_models import seed_default_ai_model
from tests.helpers.rendering import frozen_pipeline_kwargs


class FakeS3Client:
    def __init__(self) -> None:
        self.get_calls: list[dict] = []
        self.get_response: dict = {}
        self.head_calls: list[dict] = []
        self.put_calls: list[dict] = []
        self.copy_calls: list[dict] = []
        self.delete_calls: list[dict] = []
        self.presign_calls: list[dict] = []
        self.objects: dict[str, tuple[str, bytes]] = {}
        self.object_metadata: dict[str, dict[str, str]] = {}

    def get_object(self, **kwargs):
        self.get_calls.append(kwargs)
        if self.get_response:
            return self.get_response
        content_type, data = self.objects[kwargs["Key"]]
        return {
            "Body": FakeStreamingBody(data),
            "ContentLength": len(data),
            "ContentType": content_type,
        }

    def put_object(self, **kwargs) -> None:
        self.put_calls.append(kwargs)
        self.objects[kwargs["Key"]] = (
            kwargs["ContentType"],
            kwargs["Body"],
        )
        self.object_metadata[kwargs["Key"]] = kwargs.get("Metadata", {})

    def head_object(self, **kwargs):
        self.head_calls.append(kwargs)
        content_type, data = self.objects[kwargs["Key"]]
        return {
            "ContentLength": len(data),
            "ContentType": content_type,
            "Metadata": self.object_metadata.get(kwargs["Key"], {}),
        }

    def copy_object(self, **kwargs) -> None:
        self.copy_calls.append(kwargs)
        source_key = kwargs["CopySource"]["Key"]
        content_type, data = self.objects[source_key]
        self.objects[kwargs["Key"]] = (kwargs.get("ContentType", content_type), data)
        self.object_metadata[kwargs["Key"]] = kwargs.get(
            "Metadata", self.object_metadata.get(source_key, {})
        )

    def delete_object(self, **kwargs) -> None:
        self.delete_calls.append(kwargs)
        self.objects.pop(kwargs["Key"], None)
        self.object_metadata.pop(kwargs["Key"], None)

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


class FakeRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        pass


class FakeStreamingBody:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 65536):
        yield self.data

    def read(self) -> bytes:
        return self.data

    def close(self) -> None:
        self.closed = True


class BytesRenderer:
    protocol = "ali_multimodal"

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        return AiRenderResult(
            image_url=f"wanxiang://images/{request.scene_id}",
            image_bytes=b"real-image-bytes",
            mime_type="image/png",
            width=1024,
            height=1024,
            provider_request_id=f"req-{request.scene_id}",
        )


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


def test_storage_path_normalization_rejects_unsafe_paths() -> None:
    for unsafe_path in ["", "/absolute/path.json", "../escape.json", "safe/../escape.json"]:
        with pytest.raises(StoragePathError):
            normalize_storage_path(unsafe_path)


def test_start_local_configures_minio_bucket_policy_and_global_cors() -> None:
    script = Path(__file__).resolve().parents[4] / "scripts" / "start-local.sh"
    compose = Path(__file__).resolve().parents[4] / "infra" / "docker" / "docker-compose.local.yml"
    source = script.read_text(encoding="utf-8")
    compose_source = compose.read_text(encoding="utf-8")

    assert "put_bucket_policy" in source
    assert '"s3:GetObject"' in source
    assert '"arn:aws:s3:::%s/*" % s.object_storage_bucket' in source
    assert "put_bucket_cors" not in source
    assert "MINIO_API_CORS_ALLOW_ORIGIN" in compose_source
    assert "http://localhost:5173,http://localhost:5174" in compose_source


def test_s3_storage_puts_objects_and_generates_signed_urls() -> None:
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-test",
        region="ap-southeast-1",
        endpoint_url="https://s3.test",
        public_base_url=None,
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


def test_signed_url_local_internal_returns_plain_url() -> None:
    """M4-5 实测修复：本地 MinIO(environment=local + 内部 endpoint)下发明文 URL。

    微信 downloadFile/GLTF loader 会对 query 二次编码破坏预签名(%2B→+)→403；
    本地 MinIO 对象 public-read，明文 URL 无签名参数，微信无从破坏。
    """
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-local",
        region="us-east-1",
        endpoint_url="http://127.0.0.1:9000",
        public_base_url=None,
        access_key_id="minioadmin",
        secret_access_key="minioadmin",
        client=client,
        environment="local",
    )
    url = storage.signed_url("design-assets/x/y.glb", expires_seconds=3600)
    assert url == "http://127.0.0.1:9000/ai-interior-local/design-assets/x/y.glb"
    assert "Signature" not in url and "AWSAccessKeyId" not in url


def test_signed_url_production_public_endpoint_still_signs() -> None:
    """生产/公网 endpoint(或 environment!=local)不受影响，仍走预签名。"""
    client = FakeS3Client()
    # 公网 endpoint：即便 environment=local 也应签名（不误判为本地）
    storage = S3Storage(
        bucket="b",
        region="r",
        endpoint_url="https://cos.ap-guangzhou.myqcloud.com",
        public_base_url=None,
        access_key_id="k",
        secret_access_key="s",
        client=client,
        environment="local",
    )
    url = storage.signed_url("x/y.glb", expires_seconds=120)
    assert url == "https://signed.test/b/x/y.glb?expires=120"
    assert client.presign_calls[0]["ClientMethod"] == "get_object"


def test_s3_storage_supports_direct_upload_finalize_and_exact_cleanup() -> None:
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-test",
        region="ap-guangzhou",
        endpoint_url="https://cos.ap-guangzhou.myqcloud.com",
        public_base_url=None,
        access_key_id="access-key",
        secret_access_key="secret-key",
        client=client,
    )
    staging_path = "design-assets/tenant/asset/version/source-staging/intent/model.fbx"
    final_path = "design-assets/tenant/asset/version/source/abc.fbx"

    url = storage.presigned_put_url(
        staging_path,
        "application/octet-stream",
        900,
        metadata={"upload-intent-id": "intent"},
    )
    assert url.endswith("?expires=900")
    assert client.presign_calls[-1] == {
        "ClientMethod": "put_object",
        "ExpiresIn": 900,
        "Params": {
            "Bucket": "ai-interior-test",
            "ContentType": "application/octet-stream",
            "Key": staging_path,
            "Metadata": {"upload-intent-id": "intent"},
        },
    }

    client.put_object(
        Body=b"fbx-bytes",
        Bucket="ai-interior-test",
        ContentType="application/octet-stream",
        Key=staging_path,
        Metadata={"upload-intent-id": "intent"},
    )
    stat = storage.stat_object(staging_path)
    assert stat.size_bytes == 9
    assert stat.metadata == {"upload-intent-id": "intent"}

    copied = storage.copy_object(
        staging_path,
        final_path,
        "application/octet-stream",
        metadata={"sha256": "abc"},
    )
    assert copied.path == final_path
    assert client.objects[final_path][1] == b"fbx-bytes"
    assert client.object_metadata[final_path] == {"sha256": "abc"}

    storage.delete_object(staging_path)
    assert staging_path not in client.objects
    assert client.delete_calls == [{"Bucket": "ai-interior-test", "Key": staging_path}]


def test_s3_storage_uses_signed_api_proxy_for_private_object_urls() -> None:
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-test",
        region="us-east-1",
        endpoint_url="http://minio:9000",
        public_base_url=None,
        access_key_id="access-key",
        secret_access_key="secret-key",
        client=client,
        api_public_base_url="https://api.example.com/",
        signing_secret="proxy-signing-secret",
    )

    url = storage.signed_url(
        "render-jobs/job-1/control-maps/scene-1/1-whitebox.png",
        expires_seconds=1800,
    )
    parsed = urlsplit(url)

    assert parsed.scheme == "https"
    assert parsed.netloc == "api.example.com"
    assert parsed.path == "/storage/render-jobs/job-1/control-maps/scene-1/1-whitebox.png"
    assert verify_storage_signature(
        parsed.path,
        parsed.query,
        "proxy-signing-secret",
    )
    assert client.presign_calls == []


def test_s3_storage_opens_private_object_with_credentials() -> None:
    client = FakeS3Client()
    client.get_response = {
        "Body": FakeStreamingBody(b"private-image"),
        "ContentType": "image/webp",
        "ContentLength": 13,
    }
    storage = S3Storage(
        bucket="ai-interior-test",
        region="us-east-1",
        endpoint_url="http://minio:9000",
        public_base_url=None,
        access_key_id="access",
        secret_access_key="secret",
        client=client,
    )

    opened = storage.open_object("renders/scene.webp")

    assert client.get_calls == [{"Bucket": "ai-interior-test", "Key": "renders/scene.webp"}]
    assert opened.content_type == "image/webp"
    assert b"".join(opened.body.iter_chunks()) == b"private-image"


def test_s3_storage_uses_public_base_url_for_stored_object_urls() -> None:
    storage = S3Storage(
        bucket="ai-interior-test",
        region="ap-southeast-1",
        endpoint_url="https://s3.test",
        public_base_url="https://assets.example.com/interior/",
        access_key_id="access-key",
        secret_access_key="secret-key",
        client=FakeS3Client(),
    )

    stored = storage.put_bytes("renders/scene.webp", "image/webp", b"image-bytes")

    assert stored.url == "https://assets.example.com/interior/renders/scene.webp"


def test_build_storage_returns_s3() -> None:
    settings = type(
        "Settings",
        (),
        {
            "object_storage_access_key_id": "access-key",
            "object_storage_backend": "s3",
            "object_storage_bucket": "ai-interior-s3",
            "object_storage_endpoint_url": "https://s3.test",
            "object_storage_public_base_url": "https://assets.example.com",
            "object_storage_region": "ap-southeast-1",
            "object_storage_secret_access_key": "secret-key",
        },
    )()

    assert isinstance(build_storage(settings, s3_client=FakeS3Client()), S3Storage)


def test_design_model_storage_uses_dedicated_cos_bucket_when_configured() -> None:
    settings = type(
        "Settings",
        (),
        {
            "design_model_storage_access_key_id": "cos-secret-id",
            "design_model_storage_addressing_style": "virtual",
            "design_model_storage_bucket": "models-1234567890",
            "design_model_storage_endpoint_url": "https://cos.ap-guangzhou.myqcloud.com",
            "design_model_storage_region": "ap-guangzhou",
            "design_model_storage_secret_access_key": "cos-secret-key",
            "environment": "production",
            "jwt_secret_key": "signing-secret",
            "storage_url_expire_seconds": 900,
        },
    )()

    storage = build_design_model_storage(settings, s3_client=FakeS3Client())

    assert isinstance(storage, S3Storage)
    assert storage.bucket == "models-1234567890"


def test_design_model_storage_falls_back_to_general_storage() -> None:
    settings = type(
        "Settings",
        (),
        {
            "design_model_storage_bucket": None,
            "object_storage_access_key_id": "access-key",
            "object_storage_backend": "s3",
            "object_storage_bucket": "general",
            "object_storage_endpoint_url": "https://s3.test",
            "object_storage_public_base_url": None,
            "object_storage_region": "ap-southeast-1",
            "object_storage_secret_access_key": "secret-key",
        },
    )()

    storage = build_design_model_storage(settings, s3_client=FakeS3Client())

    assert isinstance(storage, S3Storage)
    assert storage.bucket == "general"


def test_floorplan_service_stores_raw_snapshots_to_s3(
    db_session: Session,
) -> None:
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-test",
        region="ap-southeast-1",
        endpoint_url="https://s3.test",
        public_base_url=None,
        access_key_id="access-key",
        secret_access_key="secret-key",
        client=client,
    )
    service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
        storage=storage,
    )

    response = service.create_snapshots("kjl-sz-sunshine-a2")

    assert response.floor_plan_snapshot.raw_snapshot_url == (
        "s3://ai-interior-test/kujiale/floorplans/kjl-sz-sunshine-a2/raw.json"
    )
    assert response.structure_snapshot.raw_snapshot_url == (
        "s3://ai-interior-test/kujiale/floorplans/kjl-sz-sunshine-a2/mesh.json"
    )
    raw_call, mesh_call = client.put_calls
    assert raw_call["Key"] == "kujiale/floorplans/kjl-sz-sunshine-a2/raw.json"
    assert json.loads(raw_call["Body"])["plan_id"] == "kjl-sz-sunshine-a2"
    assert mesh_call["Key"] == "kujiale/floorplans/kjl-sz-sunshine-a2/mesh.json"
    assert json.loads(mesh_call["Body"])["roomInfoList"]


def test_render_pipeline_stores_real_renderer_bytes_to_s3(
    db_session: Session,
) -> None:
    user = db_models.User(id="user-001", openid="wechat-openid-storage-001")
    db_session.add(user)
    db_session.commit()
    seed_default_ai_model(db_session)
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=FakeRenderJobQueue(),
    )
    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
            structure_room_ids=["843"],
            room_cameras=[{
                "room_id": "843",
                "eye_x_mm": -17800,
                "eye_y_mm": -1700,
                "target_x_mm": -14500,
                "target_y_mm": 500,
                "eye_height_mm": 1600,
                "target_height_mm": 1000,
                "fov_horizontal_deg": 65,
            }],
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )
    frozen_job = db_session.get(db_models.RenderJob, job.id)
    assert frozen_job is not None
    client = FakeS3Client()
    storage = S3Storage(
        bucket="ai-interior-test",
        region="ap-southeast-1",
        endpoint_url="https://s3.test",
        public_base_url=None,
        access_key_id="access-key",
        secret_access_key="secret-key",
        client=client,
    )

    RenderPipeline(
        db_session=db_session,
        renderer=BytesRenderer(),
        storage=storage,
        **frozen_pipeline_kwargs(frozen_job),
    ).run(job.id)

    assets = db_session.scalars(select(db_models.RenderAsset)).all()
    scene_put_calls = [call for call in client.put_calls if "/scenes/" in call["Key"]]
    assert len(assets) == 1
    assert len(scene_put_calls) == 1
    assert all(call["Body"] == b"real-image-bytes" for call in scene_put_calls)
    assert {asset.image_url for asset in assets} == {
        f"s3://ai-interior-test/{call['Key']}" for call in scene_put_calls
    }
