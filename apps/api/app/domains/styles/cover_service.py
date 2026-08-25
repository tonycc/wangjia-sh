"""平台拥有的全局风格封面资产 service（STYLE-COVER-001-P1，#8 阶段 1）。

不变量：
- 不可变内容资产 + 原子指针切换：对象写入并 stat 校验后才切换 DB active 指针；
  禁止先提交 DB 路径再上传对象。
- 内容寻址路径 ``style-covers/{style_template_id}/{content_hash}.png``，同 hash 幂等复用。
- CAS：``expected_cover_content_hash`` 与当前 active hash 不符返回 409，不切换指针。
- 审计：同一 DB 事务内记录 set/clear 事件（成功/冲突/失败）。
- 清除只清 active 指针，不同步删除对象；旧对象由延迟 GC 回收。
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import Storage, StorageObjectNotFoundError, normalize_storage_path
from app.db import models as db_models
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.styles.audit import record_style_audit_isolated
from app.domains.styles.image_normalization import (
    StyleImageValidationError,
    normalize_style_image,
    style_image_content_hash,
)

_logger = logging.getLogger(__name__)

COVER_OBJECT_SCHEMA_VERSION = "v1"
# 替换/清除后旧对象的默认保留期，覆盖签名 URL 过期与误操作恢复
COVER_RETENTION_DAYS = 7

SOURCE_TYPE_UPLOAD = "upload"
SOURCE_TYPE_LEGACY_BACKFILL = "legacy_backfill"


class StyleCoverError(Exception):
    pass


class StyleCoverNotFoundError(StyleCoverError):
    pass


class StyleCoverConflictError(StyleCoverError):
    """expected_cover_content_hash 与当前值不符（对应 HTTP 409）。"""


class StyleCoverValidationError(StyleCoverError, ValueError):
    """图片/授权声明校验失败（对应 HTTP 422）。"""


class StyleCoverStorageError(StyleCoverError):
    """对象写入或 stat 校验失败；数据库不发生任何变化。"""


@dataclass(frozen=True)
class CoverSetResult:
    template_id: str
    cover_asset_id: str
    content_hash: str
    object_path: str
    width: int
    height: int
    byte_size: int
    created: bool  # True=新建资产行；False=同 hash 幂等复用


def cover_object_path(style_template_id: str, content_hash: str) -> str:
    return normalize_storage_path(f"style-covers/{style_template_id}/{content_hash}.png")


class StyleCoverService:
    def __init__(
        self,
        db_session: Session,
        storage: Storage,
        audit_session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self.db_session = db_session
        self.storage = storage
        self._audit = IdentityAuditService(db_session)
        # P2-1：失败/冲突审计走独立事务（不被业务回滚）；成功审计留业务事务
        self._audit_session_factory = audit_session_factory

    # ------------------------------------------------------------------
    # 读取
    # ------------------------------------------------------------------
    def get_active_cover(
        self, template: db_models.StyleTemplate
    ) -> db_models.StyleTemplateCoverAsset | None:
        if template.active_cover_asset_id is None:
            return None
        return self.db_session.get(
            db_models.StyleTemplateCoverAsset, template.active_cover_asset_id
        )

    def active_cover_hash(self, template: db_models.StyleTemplate) -> str | None:
        cover = self.get_active_cover(template)
        return cover.content_hash if cover is not None else None

    # ------------------------------------------------------------------
    # 设置 / 替换
    # ------------------------------------------------------------------
    def set_cover(
        self,
        *,
        style_template_id: str,
        image_base64: str,
        mime_type: str,
        expected_cover_content_hash: str | None,
        source_name: str | None,
        source_url: str | None,
        license_name: str | None,
        identity_user_id: str | None,
        client_id: str,
        client_type: str,
        trace_id: str,
    ) -> CoverSetResult:
        if not (license_name or "").strip():
            self._record(
                action="style_template.cover.set",
                result="failure",
                error_code="style_cover_validation_failed",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
            )
            raise StyleCoverValidationError("必须提供版权/授权声明 license_name")

        try:
            png, width, height = normalize_style_image(image_base64, mime_type)
        except StyleImageValidationError as exc:
            self._record(
                action="style_template.cover.set",
                result="failure",
                error_code="style_cover_validation_failed",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
            )
            raise StyleCoverValidationError(str(exc)) from exc
        content_hash = style_image_content_hash(png)
        byte_size = len(png)
        object_path = cover_object_path(style_template_id, content_hash)

        # 1) 先完成不可变对象写入；同路径已存在则 stat 核验后复用（幂等）。
        # P1-2：不区分本次是否新建、失败也不做同步删除——内容寻址对象可能被并发
        # 胜者引用，孤儿对象由并发安全 GC 对账回收。
        try:
            self._put_or_reuse_object(
                object_path=object_path,
                png=png,
                content_hash=content_hash,
                style_template_id=style_template_id,
                byte_size=byte_size,
            )
        except StyleCoverStorageError:
            self._record(
                action="style_template.cover.set",
                result="failure",
                error_code="style_cover_storage_failed",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
            )
            raise

        # 2) 锁模板行，CAS 校验后切换指针并写审计。
        template = self.db_session.scalars(
            select(db_models.StyleTemplate)
            .where(db_models.StyleTemplate.id == style_template_id)
            .with_for_update()
        ).first()
        if template is None:
            # 模板不存在 → DB 不提交。本次新建对象不做同步删除（P1-2：并发胜者可能
            # 引用同一内容寻址路径，同步删除会误删其封面）；孤儿对象由并发安全 GC 回收。
            self._record(
                action="style_template.cover.set",
                result="failure",
                error_code="style_template_not_found",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
            )
            raise StyleCoverNotFoundError(style_template_id)

        current_hash = self.active_cover_hash(template)
        if current_hash != expected_cover_content_hash:
            # CAS 冲突 → DB 不提交。不同步删除本次新建对象（P1-2 同上），由 GC 回收。
            self._record(
                action="style_template.cover.set",
                result="conflict",
                error_code="style_cover_conflict",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
                payload_diff={
                    "expected_cover_content_hash": expected_cover_content_hash,
                    "actual_cover_content_hash": current_hash,
                },
            )
            raise StyleCoverConflictError(
                f"封面已被更新：expected={expected_cover_content_hash} actual={current_hash}"
            )

        # P1-5：持模板锁后、建 asset 行前重 stat/重写——若并发 GC 先获锁并删除了本路径
        # 孤儿对象（含步 1 刚写入、但 GC 已删的复用场景），此处重新写入并校验，
        # 避免建立指向缺失对象的 active pointer。_put_or_reuse_object 幂等（同路径
        # 内容相同则 stat 校验通过，不重复写）。
        try:
            self._put_or_reuse_object(
                object_path=object_path,
                png=png,
                content_hash=content_hash,
                style_template_id=style_template_id,
                byte_size=byte_size,
            )
        except StyleCoverStorageError:
            self._record(
                action="style_template.cover.set",
                result="failure",
                error_code="style_cover_storage_failed",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
            )
            raise

        asset, created = self._get_or_create_asset(
            template=template,
            object_path=object_path,
            content_hash=content_hash,
            width=width,
            height=height,
            byte_size=byte_size,
            source_type=SOURCE_TYPE_UPLOAD,
            source_name=source_name,
            source_url=source_url,
            license_name=license_name.strip(),
            identity_user_id=identity_user_id,
        )

        previous_asset_id = template.active_cover_asset_id
        previous_hash = current_hash
        # 重新激活时清 retired；同 asset 不可同时 active 与 retired
        asset.retired_at = None
        template.active_cover_asset_id = asset.id
        self._retire_previous(previous_asset_id, keep_id=asset.id)

        self._record(
            action="style_template.cover.set",
            result="success",
            target_id=style_template_id,
            identity_user_id=identity_user_id,
            client_id=client_id,
            client_type=client_type,
            trace_id=trace_id,
            payload_diff={
                "previous_cover_content_hash": previous_hash,
                "new_cover_content_hash": content_hash,
                "cover_asset_id": asset.id,
            },
        )
        self.db_session.flush()
        return CoverSetResult(
            template_id=style_template_id,
            cover_asset_id=asset.id,
            content_hash=content_hash,
            object_path=object_path,
            width=width,
            height=height,
            byte_size=byte_size,
            created=created,
        )

    # ------------------------------------------------------------------
    # 清除
    # ------------------------------------------------------------------
    def clear_cover(
        self,
        *,
        style_template_id: str,
        expected_cover_content_hash: str | None,
        identity_user_id: str | None,
        client_id: str,
        client_type: str,
        trace_id: str,
    ) -> None:
        template = self.db_session.scalars(
            select(db_models.StyleTemplate)
            .where(db_models.StyleTemplate.id == style_template_id)
            .with_for_update()
        ).first()
        if template is None:
            # P2-b：清除封面 404 也记录 failure 审计（独立事务，不随回滚丢失）
            self._record(
                action="style_template.cover.clear",
                result="failure",
                error_code="style_template_not_found",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
            )
            raise StyleCoverNotFoundError(style_template_id)

        current_hash = self.active_cover_hash(template)
        if current_hash != expected_cover_content_hash:
            self._record(
                action="style_template.cover.clear",
                result="conflict",
                error_code="style_cover_conflict",
                target_id=style_template_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
                payload_diff={
                    "expected_cover_content_hash": expected_cover_content_hash,
                    "actual_cover_content_hash": current_hash,
                },
            )
            raise StyleCoverConflictError(
                f"封面已被更新：expected={expected_cover_content_hash} actual={current_hash}"
            )

        previous_asset_id = template.active_cover_asset_id
        template.active_cover_asset_id = None
        self._retire_previous(previous_asset_id, keep_id=None)
        self._record(
            action="style_template.cover.clear",
            result="success",
            target_id=style_template_id,
            identity_user_id=identity_user_id,
            client_id=client_id,
            client_type=client_type,
            trace_id=trace_id,
            payload_diff={
                "previous_cover_content_hash": current_hash,
                "new_cover_content_hash": None,
            },
        )
        self.db_session.flush()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _put_or_reuse_object(
        self,
        *,
        object_path: str,
        png: bytes,
        content_hash: str,
        style_template_id: str,
        byte_size: int,
    ) -> None:
        """写入或复用对象（同路径幂等）。失败路径不做同步删除，孤儿由 GC 回收。"""
        metadata = {
            "sha256": content_hash,
            "style-template-id": style_template_id,
            "cover-schema-version": COVER_OBJECT_SCHEMA_VERSION,
        }
        try:
            existing = self.storage.stat_object(object_path)
        except StorageObjectNotFoundError:
            existing = None
        except Exception as exc:  # backend error
            raise StyleCoverStorageError(f"stat 封面对象失败: {exc}") from exc

        created_new = existing is None
        if created_new:
            try:
                self.storage.put_bytes(object_path, "image/png", png, metadata=metadata)
            except Exception as exc:
                raise StyleCoverStorageError(f"写入封面对象失败: {exc}") from exc
        # 写入或复用后统一 stat 校验 size / content type / sha256 metadata
        try:
            stat = self.storage.stat_object(object_path)
        except Exception as exc:
            raise StyleCoverStorageError(f"封面对象 stat 校验失败: {exc}") from exc
        if stat.size_bytes != byte_size:
            raise StyleCoverStorageError(
                f"封面对象大小不符: expected={byte_size} actual={stat.size_bytes}"
            )
        if stat.content_type != "image/png":
            raise StyleCoverStorageError(f"封面对象类型不符: {stat.content_type}")
        if stat.metadata.get("sha256") != content_hash:
            raise StyleCoverStorageError("封面对象 sha256 metadata 不符")

    def _get_or_create_asset(
        self,
        *,
        template: db_models.StyleTemplate,
        object_path: str,
        content_hash: str,
        width: int,
        height: int,
        byte_size: int,
        source_type: str,
        source_name: str | None,
        source_url: str | None,
        license_name: str | None,
        identity_user_id: str | None,
    ) -> tuple[db_models.StyleTemplateCoverAsset, bool]:
        existing = self.db_session.scalars(
            select(db_models.StyleTemplateCoverAsset).where(
                db_models.StyleTemplateCoverAsset.style_template_id == template.id,
                db_models.StyleTemplateCoverAsset.content_hash == content_hash,
            )
        ).first()
        if existing is not None:
            return existing, False
        asset = db_models.StyleTemplateCoverAsset(
            id=str(uuid.uuid4()),
            style_template_id=template.id,
            object_path=object_path,
            content_hash=content_hash,
            mime_type="image/png",
            width=width,
            height=height,
            byte_size=byte_size,
            source_type=source_type,
            source_name=source_name,
            source_url=source_url,
            license_name=license_name,
            created_by_identity_user_id=identity_user_id,
        )
        self.db_session.add(asset)
        self.db_session.flush()
        return asset, True

    def _retire_previous(self, previous_asset_id: str | None, *, keep_id: str | None) -> None:
        if previous_asset_id is None or previous_asset_id == keep_id:
            return
        previous = self.db_session.get(db_models.StyleTemplateCoverAsset, previous_asset_id)
        if previous is not None and previous.retired_at is None:
            previous.retired_at = datetime.now(UTC)

    def _record(
        self,
        *,
        action: str,
        result: str,
        target_id: str,
        identity_user_id: str | None,
        client_id: str,
        client_type: str,
        trace_id: str,
        payload_diff: dict | None = None,
        error_code: str | None = None,
    ) -> None:
        # P2-1：非 success 结果（conflict/failure）走独立事务，避免业务回滚带走审计；
        # success 结果与业务同事务（保证原子性）。
        if result != "success" and self._audit_session_factory is not None:
            record_style_audit_isolated(
                self._audit_session_factory,
                action=action,
                result=result,
                target_id=target_id,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                trace_id=trace_id,
                payload_diff=payload_diff,
                error_code=error_code,
            )
            return
        self._audit.record_event(
            subject_scope=SubjectScope.PLATFORM,
            identity_user_id=identity_user_id,
            client_id=client_id,
            client_type=client_type,
            action=action,
            target_type="style_template",
            target_id=target_id,
            payload_diff=payload_diff,
            result=result,
            error_code=error_code,
            trace_id=trace_id,
        )


# ----------------------------------------------------------------------
# 延迟 GC 骨架
# ----------------------------------------------------------------------
class StyleCoverGarbageCollector:
    """非 active 且超过保留期的封面资产对象回收（幂等、可重入）。

    删除对象前必须再次确认没有任何 ``active_cover_asset_id`` 引用。P1 仅提供
    可注入的 collect 实现；调度入口（定时命令/worker）在后续接入。
    """

    def __init__(
        self,
        db_session: Session,
        storage: Storage,
        *,
        retention_days: int = COVER_RETENTION_DAYS,
        now: datetime | None = None,
        orphan_known_paths_hook=None,  # 测试注入：known_paths 收集后的交错钩子
    ) -> None:
        self.db_session = db_session
        self.storage = storage
        self.retention_days = retention_days
        self._now = now or datetime.now(UTC)
        self._orphan_known_paths_hook = orphan_known_paths_hook

    def collect(self) -> dict[str, int]:
        from sqlalchemy import delete as sql_delete

        cutoff = self._now - timedelta(days=self.retention_days)
        candidates = list(
            self.db_session.scalars(
                select(db_models.StyleTemplateCoverAsset).where(
                    db_models.StyleTemplateCoverAsset.retired_at.is_not(None),
                    db_models.StyleTemplateCoverAsset.retired_at < cutoff,
                )
            ).all()
        )
        report = {"scanned": len(candidates), "deleted": 0, "skipped_active": 0, "failed": 0}
        for asset in candidates:
            # P1-a：先按 asset.style_template_id 对模板行加 FOR UPDATE 锁（与 set_cover
            # 的模板锁同一把）。set_cover 可能已持锁、完成第二次对象 stat 但尚未重建
            # asset 行——此时条件 DELETE 看不到其未提交指针，会删行+删对象，set_cover
            # 随后建指向缺失对象的 active 指针。持同一锁后 set_cover 必然已提交或回滚，
            # 再重验/删除才安全。
            self.db_session.scalars(
                select(db_models.StyleTemplate.id)
                .where(db_models.StyleTemplate.id == asset.style_template_id)
                .with_for_update()
            ).first()
            # P2-4：原子条件 DELETE（CAS）。仅当行仍 retired 且此刻无 active 引用时才删除；
            # 并发重新激活（set_cover 将 active_cover_asset_id 指回本 asset）会使
            # NOT EXISTS 子查询命中 → DELETE 影响 0 行 → 跳过对象删除，避免误删。
            # 行删除与对象删除虽非同一事务，但先做原子行 CAS：行删成功才删对象；
            # 行删失败（被重新激活）则绝不动对象，不会清掉刚设置的 active pointer。
            active_subq = (
                select(db_models.StyleTemplate.id)
                .where(db_models.StyleTemplate.active_cover_asset_id == asset.id)
                .exists()
            )
            result = self.db_session.execute(
                sql_delete(db_models.StyleTemplateCoverAsset)
                .where(db_models.StyleTemplateCoverAsset.id == asset.id)
                .where(db_models.StyleTemplateCoverAsset.retired_at.is_not(None))
                .where(~active_subq)
            )
            self.db_session.flush()
            if result.rowcount == 0:  # type: ignore[attr-defined]
                # 被并发重新激活或已非 retired → 跳过，不删对象
                report["skipped_active"] += 1
                continue
            try:
                self.storage.delete_object(asset.object_path)
            except StorageObjectNotFoundError:
                pass  # 对象已不存在，视为可回收
            except Exception as exc:
                _logger.warning("cover GC delete failed path=%s err=%s", asset.object_path, exc)
                report["failed"] += 1
                continue
            report["deleted"] += 1

        # 第二阶段（P1-2）：object-only 孤儿对账。set_cover 在模板不存在/CAS 冲突时
        # 不做同步删除（避免误删并发胜者），其残留 object 由本阶段回收。仅回收
        # last_modified 早于 cutoff（保留期）的对象，规避上传与 DB 提交之间的竞态窗口。
        orphan_report = self._collect_orphan_objects(cutoff)
        for key, value in orphan_report.items():
            report[key] = report.get(key, 0) + value
        self.db_session.flush()
        return report

    @staticmethod
    def _template_id_from_cover_path(path: str) -> str | None:
        # object_path 形如 style-covers/{style_template_id}/{content_hash}.png
        parts = path.split("/")
        if len(parts) == 3 and parts[0] == "style-covers" and parts[1]:
            return parts[1]
        return None

    def _collect_orphan_objects(self, cutoff: datetime) -> dict[str, int]:
        report = {"orphan_scanned": 0, "orphan_deleted": 0, "orphan_failed": 0}
        try:
            stats = self.storage.list_object_stats("style-covers")
        except (AttributeError, NotImplementedError):
            return report  # 存储后端不支持列表，跳过孤儿对账
        except Exception as exc:
            _logger.warning("cover GC orphan list failed err=%s", exc)
            report["orphan_failed"] += 1
            return report
        # DB 中所有 cover asset 引用路径（active 与 retired 均算引用，retired 由一阶段处理）
        known_paths = set(
            self.db_session.scalars(select(db_models.StyleTemplateCoverAsset.object_path)).all()
        )
        # 测试钩子：模拟 known_paths 收集后、删除前的并发交错
        if self._orphan_known_paths_hook is not None:
            self._orphan_known_paths_hook()
        for path, last_modified in stats:
            report["orphan_scanned"] += 1
            if path in known_paths:
                continue
            if last_modified >= cutoff:
                continue  # 仍在保留窗口内（可能在途上传），跳过
            # P1-c：删除孤儿前，从 path 解析 template_id 并对该模板行加 with_for_update
            # 锁（与 set_cover 的模板行锁同一把）。持锁后重验 DB 引用——若并发 set_cover
            # 已复用此孤儿对象并建成 active asset 行，重验会命中引用而跳过，避免删除
            # 正在复用的对象导致 active pointer 指向不存在对象。
            template_id = self._template_id_from_cover_path(path)
            if template_id is not None:
                self.db_session.scalars(
                    select(db_models.StyleTemplate.id)
                    .where(db_models.StyleTemplate.id == template_id)
                    .with_for_update()
                ).first()
                # 持锁后重验：该 path 是否已被并发建为 asset 行
                now_known = self.db_session.scalars(
                    select(db_models.StyleTemplateCoverAsset.id).where(
                        db_models.StyleTemplateCoverAsset.object_path == path
                    )
                ).first()
                if now_known is not None:
                    continue
            try:
                self.storage.delete_object(path)
            except StorageObjectNotFoundError:
                pass
            except Exception as exc:
                _logger.warning("cover GC orphan delete failed path=%s err=%s", path, exc)
                report["orphan_failed"] += 1
                continue
            report["orphan_deleted"] += 1
        return report
