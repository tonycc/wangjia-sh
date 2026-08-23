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
    StyleReferenceAssetNotCoverableError,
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

    def delete_object(self, path: str) -> None:
        self.objects.pop(path, None)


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
) -> CreateStyleReferenceAssetRequest:
    return CreateStyleReferenceAssetRequest(
        room_family=room_family,
        image_base64=_image_base64(),
        mime_type="image/png",
        source_name="licensed sample",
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
    assert created.mime_type == "image/png"
    assert (created.width, created.height) == (320, 256)
    assert created.content_hash
    assert storage.objects[created.object_path][0] == "image/png"
    reviewed = service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="active"),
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
            request=UpdateStyleReferenceAssetRequest(status="active"),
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


def test_create_retries_revision_on_unique_conflict(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    original_next_revision = service.repository.next_revision
    state = {"calls": 0}

    def racing_next_revision(**kwargs):
        # 模拟并发：第一次读到 max=0，但提交前已被另一事务占用 revision 1
        state["calls"] += 1
        if state["calls"] == 1:
            return 1
        return original_next_revision(**kwargs)

    occupied = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()
    assert occupied.revision == 1

    monkeypatch.setattr(service.repository, "next_revision", racing_next_revision)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()

    assert created.revision == 2
    assert created.status == "draft"
    assert storage.objects[created.object_path]


def test_set_and_clear_cover(db_session: Session) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()

    with pytest.raises(StyleReferenceAssetNotCoverableError):
        service.set_cover(tenant_id="tenant-a", asset_id=created.id)

    service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="active"),
    )
    covered = service.set_cover(tenant_id="tenant-a", asset_id=created.id)
    db_session.commit()
    assert covered.is_cover is True
    template = db_session.get(db_models.StyleTemplate, "style-1")
    assert template is not None
    assert template.cover_reference_asset_id == created.id

    cleared = service.clear_cover(tenant_id="tenant-a", asset_id=created.id)
    db_session.commit()
    assert cleared.is_cover is False
    assert template.cover_reference_asset_id is None


def test_deactivating_cover_auto_clears_it(db_session: Session) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="active"),
    )
    service.set_cover(tenant_id="tenant-a", asset_id=created.id)
    db_session.commit()

    service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="inactive"),
    )
    db_session.commit()

    template = db_session.get(db_models.StyleTemplate, "style-1")
    assert template is not None
    assert template.cover_reference_asset_id is None


def test_delete_draft_asset_removes_row_and_object(db_session: Session) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()
    object_path = created.object_path
    assert object_path in storage.objects

    service.delete_asset(tenant_id="tenant-a", asset_id=created.id)
    db_session.commit()

    assert db_session.get(db_models.StyleReferenceAsset, created.id) is None
    assert object_path not in storage.objects


def test_delete_rollback_keeps_object(db_session: Session) -> None:
    """commit 失败/回滚时不删除存储对象，避免行回滚后留下悬空路径（审查 P1）。"""
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()
    object_path = created.object_path

    service.delete_asset(tenant_id="tenant-a", asset_id=created.id)
    db_session.rollback()  # 模拟提交失败

    assert object_path in storage.objects


def test_delete_not_triggered_by_nested_savepoint(db_session: Session) -> None:
    """嵌套 savepoint 提交不得提前删除对象（审查 P1 路径一）。"""
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()
    object_path = created.object_path

    service.delete_asset(tenant_id="tenant-a", asset_id=created.id)
    # 删除后嵌套 savepoint 提交（如并发创建走 begin_nested）
    with db_session.begin_nested():
        db_session.add(
            db_models.StyleTemplate(
                id="style-unrelated",
                code="unrelated",
                name="无关模板",
                description="d",
                enabled=True,
                prompt_config={},
            )
        )
    # 外层回滚恢复 A 的行，对象不应已被 savepoint 提交删除
    db_session.rollback()

    assert object_path in storage.objects


def test_delete_cancelled_after_rollback_on_later_commit(db_session: Session) -> None:
    """删除后 rollback，再提交无关修改也不得删除对象（审查 P1 路径二）。"""
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    db_session.commit()
    object_path = created.object_path

    service.delete_asset(tenant_id="tenant-a", asset_id=created.id)
    db_session.rollback()  # 取消待清理

    # 之后提交无关修改：残留监听器不应误删对象
    unrelated = db_models.StyleTemplate(
        id="style-unrelated",
        code="unrelated",
        name="无关模板",
        description="d",
        enabled=True,
        prompt_config={},
    )
    db_session.add(unrelated)
    db_session.commit()

    assert object_path in storage.objects


def test_delete_active_asset_rejected(db_session: Session) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="active"),
    )
    db_session.commit()

    with pytest.raises(StyleReferenceAssetConflictError):
        service.delete_asset(tenant_id="tenant-a", asset_id=created.id)


def test_delete_cover_asset_clears_template_cover(db_session: Session) -> None:
    storage = _MemoryStorage()
    service = StyleReferenceAssetService(db_session, storage)
    created = service.create_asset(
        tenant_id="tenant-a",
        style_template_id="style-1",
        request=_request(),
        created_by_identity_user_id=None,
    )
    service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="active"),
    )
    service.set_cover(tenant_id="tenant-a", asset_id=created.id)
    db_session.commit()
    # 先停用再删
    service.update_asset(
        tenant_id="tenant-a",
        asset_id=created.id,
        request=UpdateStyleReferenceAssetRequest(status="inactive"),
    )
    db_session.commit()

    service.delete_asset(tenant_id="tenant-a", asset_id=created.id)
    db_session.commit()

    template = db_session.get(db_models.StyleTemplate, "style-1")
    assert template is not None
    assert template.cover_reference_asset_id is None
    assert db_session.get(db_models.StyleReferenceAsset, created.id) is None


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
            request=UpdateStyleReferenceAssetRequest(status="active"),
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
            request=UpdateStyleReferenceAssetRequest(status="active"),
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
