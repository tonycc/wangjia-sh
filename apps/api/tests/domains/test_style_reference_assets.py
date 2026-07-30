import base64
import io

import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import StorageDownload, StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.styles.reference_service import (
    StyleReferenceAssetConflictError,
    StyleReferenceAssetService,
    StyleReferenceAssetValidationError,
    room_family_for_room,
)
from app.domains.styles.schemas import (
    CreateStyleReferenceAssetRequest,
    UpdateStyleReferenceAssetRequest,
)


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        del public_read
        self.objects[path] = (content_type, data)
        return StorageObject(
            path=path,
            url=f"memory://{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def put_json(self, path: str, data) -> StorageObject:
        raise NotImplementedError

    def open_object(self, path: str) -> StorageDownload:
        content_type, data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data),
            content_type=content_type,
            content_length=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.example/{path}?expires={expires_seconds}"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    session.add(
        db_models.StyleTemplate(
            id="style-1",
            code="modern_minimal",
            name="现代简约",
            description="d",
            enabled=True,
            prompt_config={},
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()


def _image_base64(
    *,
    size: tuple[int, int] = (320, 256),
    image_format: str = "PNG",
) -> str:
    output = io.BytesIO()
    Image.new("RGB", size, (210, 190, 160)).save(output, format=image_format)
    return base64.b64encode(output.getvalue()).decode("ascii")


def _request(
    *,
    room_family: str = "bedroom",
    license_status: str = "approved",
) -> CreateStyleReferenceAssetRequest:
    return CreateStyleReferenceAssetRequest(
        room_family=room_family,
        image_base64=_image_base64(),
        mime_type="image/png",
        source_name="licensed sample",
        license_status=license_status,
        license_name="internal licensed",
    )


def test_create_review_list_and_select_asset(db_session: Session) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)

    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id="admin-1",
    )
    db_session.commit()

    assert created.revision == 1
    assert created.status == "draft"
    assert created.quality_status == "pending"
    assert created.mime_type == "image/png"
    assert (created.width, created.height) == (320, 256)
    assert created.content_hash
    assert storage.objects[created.object_path][0] == "image/png"
    reviewed = service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(
            status="active",
            quality_status="approved",
        ),
    )
    db_session.commit()

    assert reviewed.preview_url and reviewed.preview_url.startswith("https://")
    cleared = service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(license_name=None),
    )
    assert cleared.license_name is None
    selected = service.select_for_room(
        tenant_id="tenant-a",
        style_template_id="style-1",
        room_family="bedroom",
    )
    assert selected is not None and selected.id == created.id
    assert service.select_for_room(
        tenant_id="tenant-b",
        style_template_id="style-1",
        room_family="bedroom",
    ) is None


def test_exact_room_family_beats_all_and_newer_revision_wins(
    db_session: Session,
) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = []
    for family in ("all", "bedroom", "bedroom"):
        asset = service.create_asset(
            tenant_id="tenant-a",
            style_template_id="style-1",
            request=_request(room_family=family),
            created_by_identity_user_id=None,
        )
        service.update_asset(
            tenant_id="tenant-a",
            asset_id=asset.id,
            request=UpdateStyleReferenceAssetRequest(
                status="active",
                quality_status="approved",
            ),
        )
        created.append(asset)
    db_session.commit()

    selected = service.select_for_room(
        tenant_id="tenant-a",
        style_template_id="style-1",
        room_family="bedroom",
    )

    assert selected is not None
    assert selected.id == created[-1].id
    assert selected.room_family == "bedroom"
    assert selected.revision == 2


def test_rejects_invalid_image_and_mime_mismatch(db_session: Session) -> None:
    service = StyleReferenceAssetService(db_session, _MemoryStorage())

    with pytest.raises(StyleReferenceAssetValidationError, match="base64"):
        service.create_asset(
            tenant_id="tenant-a",
            style_template_id="style-1",
            request=CreateStyleReferenceAssetRequest(
                room_family="bedroom",
                image_base64="not-base64",
                mime_type="image/png",
            ),
            created_by_identity_user_id=None,
        )
    with pytest.raises(StyleReferenceAssetValidationError, match="MIME"):
        service.create_asset(
            tenant_id="tenant-a",
            style_template_id="style-1",
            request=CreateStyleReferenceAssetRequest(
                room_family="bedroom",
                image_base64=_image_base64(image_format="JPEG"),
                mime_type="image/png",
            ),
            created_by_identity_user_id=None,
        )


def test_limits_eligible_assets_to_three_per_room(db_session: Session) -> None:
    service = StyleReferenceAssetService(db_session, _MemoryStorage())
    for _ in range(3):
        asset = service.create_asset(
            tenant_id="tenant-a",
            style_template_id="style-1",
            request=_request(),
            created_by_identity_user_id=None,
        )
        service.update_asset(
            tenant_id="tenant-a",
            asset_id=asset.id,
            request=UpdateStyleReferenceAssetRequest(
                status="active",
                quality_status="approved",
            ),
        )
    fourth = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )

    with pytest.raises(StyleReferenceAssetConflictError):
        service.update_asset(
            tenant_id="tenant-a",
            asset_id=fourth.id,
            request=UpdateStyleReferenceAssetRequest(
                status="active",
                quality_status="approved",
            ),
        )


@pytest.mark.parametrize(
    ("room_type", "room_name", "expected"),
    [
        ("bedroom", "次卧", "bedroom"),
        ("living_room", "客餐厅", "living_room"),
        ("bathroom", "卫生间", "bathroom"),
        ("unknown", "储藏室", "other"),
    ],
)
def test_room_family_mapping(
    room_type: str,
    room_name: str,
    expected: str,
) -> None:
    assert room_family_for_room(room_type, room_name) == expected
