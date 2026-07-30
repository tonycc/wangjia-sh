from __future__ import annotations

import base64
import binascii
import hashlib
import io
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.storage import Storage, normalize_storage_path
from app.db import models as db_models
from app.domains.styles.reference_repository import StyleReferenceAssetRepository
from app.domains.styles.schemas import (
    CreateStyleReferenceAssetRequest,
    StyleReferenceAsset,
    StyleReferenceRoomFamily,
    UpdateStyleReferenceAssetRequest,
)

MAX_STYLE_REFERENCE_BYTES = 10 * 1024 * 1024
MIN_STYLE_REFERENCE_EDGE = 256
MAX_STYLE_REFERENCE_EDGE = 8192
MAX_ACTIVE_REFERENCES_PER_ROOM = 3


class StyleReferenceAssetNotFoundError(Exception):
    pass


class StyleReferenceAssetValidationError(ValueError):
    pass


class StyleReferenceAssetConflictError(ValueError):
    pass


def room_family_for_room(
    room_type: str,
    room_name: str = "",
) -> StyleReferenceRoomFamily:
    label = f"{room_type} {room_name}".lower()
    mappings = (
        ("bedroom", ("bedroom", "卧室", "主卧", "次卧", "儿童房")),
        ("living_room", ("living", "客厅", "起居", "客餐厅")),
        ("dining_room", ("dining", "餐厅")),
        ("bathroom", ("bath", "卫生间", "浴室")),
        ("kitchen", ("kitchen", "厨房")),
        ("balcony", ("balcony", "阳台")),
        ("wardrobe", ("wardrobe", "衣帽")),
    )
    for family, tokens in mappings:
        if any(token in label for token in tokens):
            return family
    return "other"


class StyleReferenceAssetService:
    def __init__(self, db_session: Session, storage: Storage) -> None:
        self.db_session = db_session
        self.storage = storage
        self.repository = StyleReferenceAssetRepository(db_session)

    def list_assets(
        self,
        *,
        tenant_id: str,
        style_template_id: str,
        room_family: str | None = None,
    ) -> list[StyleReferenceAsset]:
        self._require_template(style_template_id)
        return [
            self._to_schema(row)
            for row in self.repository.list_for_template(
                tenant_id=tenant_id,
                style_template_id=style_template_id,
                room_family=room_family,
            )
        ]

    def create_asset(
        self,
        *,
        tenant_id: str,
        style_template_id: str,
        request: CreateStyleReferenceAssetRequest,
        created_by_identity_user_id: str | None,
    ) -> StyleReferenceAsset:
        self._require_template(style_template_id)
        room_family = request.room_family.strip().lower()
        normalized_png, width, height = self._decode_and_normalize(
            request.image_base64,
            request.mime_type,
        )
        content_hash = hashlib.sha256(normalized_png).hexdigest()
        revision = self.repository.next_revision(
            tenant_id=tenant_id,
            style_template_id=style_template_id,
            room_family=room_family,
        )
        object_path = normalize_storage_path(
            "style-references/"
            f"{tenant_id}/{style_template_id}/{room_family}/"
            f"r{revision}-{content_hash[:16]}.png"
        )
        stored = self.storage.put_bytes(
            object_path,
            "image/png",
            normalized_png,
            public_read=False,
        )
        row = db_models.StyleReferenceAsset(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            style_template_id=style_template_id,
            room_family=room_family,
            object_path=object_path,
            content_hash=content_hash,
            mime_type="image/png",
            width=width,
            height=height,
            byte_size=stored.size_bytes,
            revision=revision,
            status="draft",
            quality_status="pending",
            source_name=request.source_name,
            source_url=request.source_url,
            license_status=request.license_status,
            license_name=request.license_name,
            created_by_identity_user_id=created_by_identity_user_id,
        )
        self.repository.add(row)
        self.db_session.flush()
        self.db_session.refresh(row)
        return self._to_schema(row)

    def update_asset(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        request: UpdateStyleReferenceAssetRequest,
    ) -> StyleReferenceAsset:
        row = self.repository.get(tenant_id=tenant_id, asset_id=asset_id)
        if row is None:
            raise StyleReferenceAssetNotFoundError(asset_id)
        for field in ("status", "quality_status", "license_status"):
            value = getattr(request, field)
            if value is not None:
                setattr(row, field, value)
        if "license_name" in request.model_fields_set:
            row.license_name = request.license_name
        self.db_session.flush()
        self._enforce_active_limit(row)
        self.db_session.refresh(row)
        return self._to_schema(row)

    def select_for_room(
        self,
        *,
        tenant_id: str,
        style_template_id: str,
        room_family: str,
    ) -> db_models.StyleReferenceAsset | None:
        rows = self.repository.eligible_for_room(
            tenant_id=tenant_id,
            style_template_id=style_template_id,
            room_family=room_family,
        )
        return rows[0] if rows else None

    def _require_template(self, style_template_id: str) -> None:
        if self.db_session.get(db_models.StyleTemplate, style_template_id) is None:
            raise StyleReferenceAssetNotFoundError(style_template_id)

    def _enforce_active_limit(self, row: db_models.StyleReferenceAsset) -> None:
        if not (
            row.status == "active"
            and row.quality_status == "approved"
            and row.license_status == "approved"
        ):
            return
        active_count = self.db_session.scalar(
            select(func.count())
            .select_from(db_models.StyleReferenceAsset)
            .where(
                db_models.StyleReferenceAsset.tenant_id == row.tenant_id,
                db_models.StyleReferenceAsset.style_template_id
                == row.style_template_id,
                db_models.StyleReferenceAsset.room_family == row.room_family,
                db_models.StyleReferenceAsset.status == "active",
                db_models.StyleReferenceAsset.quality_status == "approved",
                db_models.StyleReferenceAsset.license_status == "approved",
            )
        )
        if int(active_count or 0) > MAX_ACTIVE_REFERENCES_PER_ROOM:
            raise StyleReferenceAssetConflictError(
                "每个风格模板和房间族最多启用 3 张已审核风格参考图"
            )

    def _decode_and_normalize(
        self,
        image_base64: str,
        declared_mime_type: str,
    ) -> tuple[bytes, int, int]:
        try:
            raw = base64.b64decode(image_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise StyleReferenceAssetValidationError("图片 base64 非法") from exc
        if not raw or len(raw) > MAX_STYLE_REFERENCE_BYTES:
            raise StyleReferenceAssetValidationError("图片为空或超过 10 MiB")
        try:
            with Image.open(io.BytesIO(raw)) as source:
                source.load()
                detected = source.format
                expected_formats = {
                    "image/png": "PNG",
                    "image/jpeg": "JPEG",
                    "image/webp": "WEBP",
                }
                if detected != expected_formats[declared_mime_type]:
                    raise StyleReferenceAssetValidationError(
                        "图片内容格式与声明 MIME 不一致"
                    )
                normalized = ImageOps.exif_transpose(source).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise StyleReferenceAssetValidationError("无法解码图片") from exc
        width, height = normalized.size
        if (
            min(width, height) < MIN_STYLE_REFERENCE_EDGE
            or max(width, height) > MAX_STYLE_REFERENCE_EDGE
        ):
            raise StyleReferenceAssetValidationError(
                "图片尺寸必须在 256×256 至 8192×8192 范围内"
            )
        output = io.BytesIO()
        normalized.save(output, format="PNG", optimize=True)
        png = output.getvalue()
        if len(png) > MAX_STYLE_REFERENCE_BYTES:
            raise StyleReferenceAssetValidationError("规范化图片超过 10 MiB")
        return png, width, height

    def _to_schema(self, row: db_models.StyleReferenceAsset) -> StyleReferenceAsset:
        try:
            preview_url = self.storage.signed_url(row.object_path, 3600)
        except Exception:
            preview_url = None
        return StyleReferenceAsset(
            id=row.id,
            tenant_id=row.tenant_id,
            style_template_id=row.style_template_id,
            room_family=row.room_family,
            object_path=row.object_path,
            content_hash=row.content_hash,
            mime_type=row.mime_type,
            width=row.width,
            height=row.height,
            byte_size=row.byte_size,
            revision=row.revision,
            status=row.status,
            quality_status=row.quality_status,
            source_name=row.source_name,
            source_url=row.source_url,
            license_status=row.license_status,
            license_name=row.license_name,
            preview_url=preview_url,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
