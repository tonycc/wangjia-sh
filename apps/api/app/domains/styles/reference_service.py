from __future__ import annotations

import base64
import binascii
import hashlib
import io
import logging
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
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
# 并发上传同房间族时 revision 唯一约束冲突的重试上限
MAX_REVISION_INSERT_RETRIES = 5

_logger = logging.getLogger(__name__)

_PENDING_OBJECT_DELETES_KEY = "style_reference_pending_object_deletes"


def _register_after_commit_cleanup(session: Session) -> None:
    """注册会话级清理监听：仅根事务提交时清理，回滚/嵌套 savepoint 取消。

    非 once：同一 Session 多次删除共用一个监听器。after_commit 取走并清空队列；
    after_rollback / after_soft_rollback 清空队列，确保回滚后不再误删对象。
    嵌套 savepoint 提交不会触发 session 级 after_commit（仅 transaction 级）。
    """
    if session.info.get("_style_reference_cleanup_registered"):
        return
    session.info["_style_reference_cleanup_registered"] = True

    def _drain(sess: Session) -> None:
        # after_commit 在嵌套 savepoint 提交时也触发：此时仍在嵌套事务内，
        # 外层仍可能回滚，故跳过，待真正的根事务提交（非嵌套）时再清理
        if sess.in_nested_transaction():
            return
        pending = sess.info.pop(_PENDING_OBJECT_DELETES_KEY, [])
        for storage, path in pending:
            try:
                storage.delete_object(path)
            except Exception:  # noqa: BLE001 — 清理失败留下可回收孤儿，不阻断
                _logger.warning(
                    "style_reference delete_object failed: %s", path, exc_info=True
                )

    def _cancel(sess: Session, *args: object) -> None:
        sess.info.pop(_PENDING_OBJECT_DELETES_KEY, None)

    event.listen(session, "after_commit", _drain)
    # 仅在真根事务回滚时取消；嵌套 savepoint 回滚走 after_soft_rollback，不影响根清理队列
    event.listen(session, "after_rollback", _cancel)


def _schedule_object_delete_after_root_commit(
    session: Session, storage: Storage, object_path: str
) -> None:
    _register_after_commit_cleanup(session)
    session.info.setdefault(_PENDING_OBJECT_DELETES_KEY, []).append((storage, object_path))


class StyleReferenceAssetNotFoundError(Exception):
    pass


class StyleReferenceAssetValidationError(ValueError):
    pass


class StyleReferenceAssetConflictError(ValueError):
    pass


class StyleReferenceAssetNotCoverableError(ValueError):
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
        limit: int | None = None,
        offset: int = 0,
    ) -> list[StyleReferenceAsset]:
        self._require_template(style_template_id)
        return [
            self._to_schema(row)
            for row in self.repository.list_for_template(
                tenant_id=tenant_id,
                style_template_id=style_template_id,
                room_family=room_family,
                limit=limit,
                offset=offset,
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
        # 先写 DB 再写对象存储：存储失败时借助 savepoint 回滚即无残留；
        # revision 命中 (tenant, template, room_family, revision) 唯一约束时重取重试。
        for _attempt in range(MAX_REVISION_INSERT_RETRIES):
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
                byte_size=len(normalized_png),
                revision=revision,
                status="draft",
                source_name=request.source_name,
                source_url=request.source_url,
                license_name=request.license_name,
                created_by_identity_user_id=created_by_identity_user_id,
            )
            try:
                with self.db_session.begin_nested():
                    self.repository.add(row)
                    self.db_session.flush()
            except IntegrityError:
                # 并发撞 revision 唯一约束：savepoint 已回滚，重取 revision 重试
                continue
            self.storage.put_bytes(
                object_path,
                "image/png",
                normalized_png,
                public_read=False,
            )
            self.db_session.refresh(row)
            return self._to_schema(row)
        raise StyleReferenceAssetConflictError(
            "风格参考图上传并发冲突，请重试"
        )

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
        self._lock_template_for_review(tenant_id, row.style_template_id)
        if request.status is not None:
            row.status = request.status
        if "license_name" in request.model_fields_set:
            row.license_name = request.license_name
        # 展示图被停用时自动摘除封面，避免小程序展示失效图
        if row.status != "active":
            self._clear_cover_if_current(row)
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

    def set_cover(
        self,
        *,
        tenant_id: str,
        asset_id: str,
    ) -> StyleReferenceAsset:
        row = self.repository.get(tenant_id=tenant_id, asset_id=asset_id)
        if row is None:
            raise StyleReferenceAssetNotFoundError(asset_id)
        if row.status != "active":
            raise StyleReferenceAssetNotCoverableError(
                "只有已启用的风格参考图才能设为展示图"
            )
        template = self.db_session.get(
            db_models.StyleTemplate, row.style_template_id
        )
        if template is None:
            raise StyleReferenceAssetNotFoundError(row.style_template_id)
        template.cover_reference_asset_id = row.id
        self.db_session.flush()
        self.db_session.refresh(row)
        return self._to_schema(row)

    def clear_cover(
        self,
        *,
        tenant_id: str,
        asset_id: str,
    ) -> StyleReferenceAsset:
        row = self.repository.get(tenant_id=tenant_id, asset_id=asset_id)
        if row is None:
            raise StyleReferenceAssetNotFoundError(asset_id)
        template = self.db_session.get(
            db_models.StyleTemplate, row.style_template_id
        )
        if template is not None and template.cover_reference_asset_id == row.id:
            template.cover_reference_asset_id = None
            self.db_session.flush()
        self.db_session.refresh(row)
        return self._to_schema(row)

    def _clear_cover_if_current(self, row: db_models.StyleReferenceAsset) -> None:
        template = self.db_session.get(
            db_models.StyleTemplate, row.style_template_id
        )
        if template is not None and template.cover_reference_asset_id == row.id:
            template.cover_reference_asset_id = None

    def delete_asset(
        self,
        *,
        tenant_id: str,
        asset_id: str,
    ) -> None:
        row = self.repository.get(tenant_id=tenant_id, asset_id=asset_id)
        if row is None:
            raise StyleReferenceAssetNotFoundError(asset_id)
        if row.status == "active":
            raise StyleReferenceAssetConflictError(
                "已启用的风格参考图不能删除，请先停用"
            )
        object_path = row.object_path
        # 先摘除封面关联，再删行；对象清理仅在根事务提交成功后执行
        self._clear_cover_if_current(row)
        self.repository.delete(row)
        self.db_session.flush()
        # 回滚（含嵌套 savepoint 回滚）时取消清理，避免行恢复后留下悬空路径
        _schedule_object_delete_after_root_commit(
            self.db_session, self.storage, object_path
        )

    def _lock_template_for_review(self, tenant_id: str, style_template_id: str) -> None:
        # 激活上限校验存在 TOCTOU：以模板父行作为锁点串行化同模板的审核写。
        # SQLite（测试库）会忽略 FOR UPDATE，生产 PostgreSQL/MySQL 生效。
        self.db_session.execute(
            select(db_models.StyleTemplate.id)
            .where(db_models.StyleTemplate.id == style_template_id)
            .with_for_update()
        ).first()

    def _enforce_active_limit(self, row: db_models.StyleReferenceAsset) -> None:
        if row.status != "active":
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
            )
        )
        if int(active_count or 0) > MAX_ACTIVE_REFERENCES_PER_ROOM:
            raise StyleReferenceAssetConflictError(
                "每个风格模板和房间族最多启用 3 张风格参考图"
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
        # optimize=True 的压缩收益对参考图很小，但 CPU 开销显著，去掉以缩短请求耗时
        normalized.save(output, format="PNG")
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
            is_cover=self._is_cover(row),
            source_name=row.source_name,
            source_url=row.source_url,
            license_name=row.license_name,
            preview_url=preview_url,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _is_cover(self, row: db_models.StyleReferenceAsset) -> bool:
        template = self.db_session.get(
            db_models.StyleTemplate, row.style_template_id
        )
        return (
            template is not None
            and template.cover_reference_asset_id == row.id
        )
