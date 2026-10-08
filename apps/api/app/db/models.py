from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.domains.rendering.schemas import RenderJobStatus


def utcnow() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("openid", name="uq_users_openid"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    openid: Mapped[str] = mapped_column(String(128), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32))
    phone_hash: Mapped[str | None] = mapped_column(String(64))

    quota_entries: Mapped[list["DailyQuotaLedger"]] = relationship(back_populates="user")
    render_jobs: Mapped[list["RenderJob"]] = relationship(back_populates="user")
    consult_leads: Mapped[list["ConsultLead"]] = relationship(back_populates="user")
    created_structure_snapshots: Mapped[list["StructureSnapshot"]] = relationship(
        back_populates="created_by_user",
        foreign_keys="StructureSnapshot.created_by_user_id",
    )


class PlanDocumentRecord(TimestampMixin, Base):
    __tablename__ = "plan_documents"
    __table_args__ = (
        Index("uq_plan_documents_active", "tenant_id", "user_id", "source_plan_id",
              unique=True, sqlite_where=text("deleted_at IS NULL"),
              postgresql_where=text("deleted_at IS NULL")),
        Index("ix_plan_documents_owner_updated", "tenant_id", "user_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source_plan_id: Mapped[str | None] = mapped_column(String(128))
    floor_plan_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("floor_plan_snapshots.id")
    )
    structure_snapshot_id: Mapped[str | None] = mapped_column(ForeignKey("structure_snapshots.id"))
    name: Mapped[str | None] = mapped_column(String(128))
    schema_version: Mapped[int | None] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recent_uploads: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    document: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    document_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DailyQuotaLedger(TimestampMixin, Base):
    __tablename__ = "daily_quota_ledger"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "quota_date",
            "render_job_id",
            "entry_type",
            name="uq_daily_quota_ledger_user_date_job_type",
        ),
        UniqueConstraint("idempotency_key", name="uq_daily_quota_ledger_idempotency_key"),
        UniqueConstraint("reverses_entry_id", name="uq_daily_quota_ledger_reverses_entry"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    render_job_id: Mapped[str | None] = mapped_column(ForeignKey("render_jobs.id"))
    quota_date: Mapped[date] = mapped_column(Date, nullable=False)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="debit")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reverses_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    user: Mapped[User] = relationship(back_populates="quota_entries")
    render_job: Mapped["RenderJob | None"] = relationship(back_populates="quota_entries")


class FloorPlanSnapshot(TimestampMixin, Base):
    __tablename__ = "floor_plan_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_plan_id: Mapped[str] = mapped_column(String(128), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    community_name: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    area_square_meters: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    room_summary: Mapped[str] = mapped_column(String(128), nullable=False)
    raw_snapshot_url: Mapped[str | None] = mapped_column(Text)

    structure_snapshots: Mapped[list["StructureSnapshot"]] = relationship(
        back_populates="floor_plan_snapshot"
    )
    render_jobs: Mapped[list["RenderJob"]] = relationship(back_populates="floor_plan_snapshot")
    consult_leads: Mapped[list["ConsultLead"]] = relationship(back_populates="floor_plan_snapshot")


class StructureSnapshot(TimestampMixin, Base):
    __tablename__ = "structure_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "created_by_user_id",
            "edit_request_id",
            name="uq_structure_snapshots_user_edit_request",
        ),
        Index(
            "ix_structure_snapshots_source_structure_snapshot_id",
            "source_structure_snapshot_id",
        ),
        Index(
            "ix_structure_snapshots_created_by_user_id",
            "created_by_user_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    floor_plan_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("floor_plan_snapshots.id"),
        nullable=False,
    )
    rooms: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    walls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    openings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    element_mesh_summary: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    raw_snapshot_url: Mapped[str | None] = mapped_column(Text)
    source_structure_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("structure_snapshots.id"),
        nullable=True,
    )
    created_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )
    edit_revision: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    edit_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    edit_operations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)

    floor_plan_snapshot: Mapped[FloorPlanSnapshot] = relationship(
        back_populates="structure_snapshots"
    )
    source_structure_snapshot: Mapped["StructureSnapshot | None"] = relationship(
        back_populates="derived_structure_snapshots",
        foreign_keys=[source_structure_snapshot_id],
        remote_side="StructureSnapshot.id",
    )
    derived_structure_snapshots: Mapped[list["StructureSnapshot"]] = relationship(
        back_populates="source_structure_snapshot",
        foreign_keys=[source_structure_snapshot_id],
    )
    created_by_user: Mapped["User | None"] = relationship(
        back_populates="created_structure_snapshots",
        foreign_keys=[created_by_user_id],
    )
    render_jobs: Mapped[list["RenderJob"]] = relationship(back_populates="structure_snapshot")


class FurnitureLayoutOverride(TimestampMixin, Base):
    """用户对某结构快照的家具摆位覆盖(LI-2)。

    资源身份 = (tenant, user, structure_snapshot):一个用户对一个快照存一份布局。
    overrides 存用户显式设定的家具(按 room_id 分组的 FurnitureItem dict),渲染/读取
    时作 solve 的 fixed_items 做钉住重排。structure_hash 绑结构指纹——快照结构变更后
    旧覆盖失效,需重新校验/迁移。layout_revision 手动乐观锁:写入需匹配当前版本。
    """

    __tablename__ = "furniture_layout_overrides"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "structure_snapshot_id",
            name="uq_furniture_layout_override_scope",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default=DEFAULT_TENANT_ID
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    structure_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("structure_snapshots.id"), nullable=False
    )
    structure_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 用户覆盖只对创建它的求解器目录/规则版本有效；升级后保留行但不再钉住旧布局。
    solver_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    layout_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    overrides: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class StyleTemplate(TimestampMixin, Base):
    __tablename__ = "style_templates"
    __table_args__ = (UniqueConstraint("code", name="uq_style_templates_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    prompt_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # STYLE-001：结构化 StyleKit（可空，兼容历史行）
    style_kit_schema_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    style_kit_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    style_kit_config: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    style_kit_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    render_jobs: Mapped[list["RenderJob"]] = relationship(back_populates="style_template")
    consult_leads: Mapped[list["ConsultLead"]] = relationship(back_populates="style_template")
    style_reference_assets: Mapped[list["StyleReferenceAsset"]] = relationship(
        back_populates="style_template",
        foreign_keys="StyleReferenceAsset.style_template_id",
    )
    # STYLE-COVER-001：平台拥有的全局封面资产指针（唯一事实源）
    active_cover_asset_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("style_template_cover_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    active_cover_asset: Mapped["StyleTemplateCoverAsset | None"] = relationship(
        foreign_keys="StyleTemplate.active_cover_asset_id"
    )


class StyleTemplateCoverAsset(TimestampMixin, Base):
    """平台拥有的全局风格封面资产（不可变内容，#8 阶段 1 expand）。

    内容寻址（object_path 含 content_hash），创建后不可原地修改；替换封面创建/复用
    新行并切换 StyleTemplate.active_cover_asset_id 指针。source_* 仅作来源审计，
    不建外键，源参考图删除不影响本资产。retired_at 仅表示已离开 active 指针；
    对象实际删除由延迟 GC 完成。
    """

    __tablename__ = "style_template_cover_assets"
    __table_args__ = (
        UniqueConstraint(
            "style_template_id",
            "content_hash",
            name="uq_style_template_cover_assets_template_hash",
        ),
        Index("ix_style_template_cover_assets_template", "style_template_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    style_template_id: Mapped[str] = mapped_column(
        ForeignKey("style_templates.id"), nullable=False
    )
    object_path: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    # upload | promoted_reference | legacy_backfill
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    license_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 来源审计值，不建外键
    source_tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_reference_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by_identity_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("identity_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    retired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class StyleReferenceAsset(TimestampMixin, Base):
    __tablename__ = "style_reference_assets"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "style_template_id",
            "room_family",
            "revision",
            name="uq_style_reference_asset_revision",
        ),
        Index(
            "ix_style_reference_asset_selection",
            "tenant_id",
            "style_template_id",
            "room_family",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default=DEFAULT_TENANT_ID
    )
    style_template_id: Mapped[str] = mapped_column(
        ForeignKey("style_templates.id"), nullable=False
    )
    room_family: Mapped[str] = mapped_column(String(64), nullable=False)
    object_path: Mapped[str] = mapped_column(String(512), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    source_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    license_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_identity_user_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )

    style_template: Mapped[StyleTemplate] = relationship(
        back_populates="style_reference_assets",
        foreign_keys=[style_template_id],
    )


class RenderBindingPreparationSnapshot(TimestampMixin, Base):
    """渲染绑定 prepare 短期快照（BINDING-CONTEXT-001-B，规格 §5.3）。

    prepare 创建一份不可变快照：完整 slot 集、每 slot 内部 binding_result_hash、
    整包 binding_set_hash 与过期时间。提交渲染只回传 binding_preparation_token，
    服务端不重解析，仅校验快照。slot_bindings_json 只存 storage:// 句柄与内部 hash，
    不存签名 URL。consumed_render_job_id 标记已被哪个任务消费（幂等）。
    """

    __tablename__ = "render_binding_preparation_snapshots"
    __table_args__ = (
        Index(
            "ix_render_binding_prep_tenant",
            "tenant_id",
            "structure_snapshot_id",
        ),
        # P2-3：清理任务按 expires_at / updated_at 范围谓词批量扫描，需索引避免全表扫描。
        # P2-1：consumed 谓词为范围条件 updated_at < cutoff，updated_at 置首列。
        Index("ix_render_binding_prep_expires_at", "expires_at"),
        Index(
            "ix_render_binding_prep_consumed_updated",
            "updated_at",
            "consumed_render_job_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    structure_snapshot_id: Mapped[str] = mapped_column(String(36), nullable=False)
    structure_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    layout_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    solver_version: Mapped[str] = mapped_column(String(64), nullable=False)
    style_template_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    style_kit_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolver_context_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # [{slot_id, room_id, status, reason_code, design_asset_id,
    #   design_asset_version_id, derivation_job_id, profile_hash,
    #   asset_width_mm, asset_depth_mm, asset_height_mm, default_orientation_deg,
    #   binding_result_hash, artifact_hashes{purpose/variant: hash}}]
    slot_bindings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    structure_room_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    binding_set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_render_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class AdminConfig(TimestampMixin, Base):
    __tablename__ = "admin_configs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key", name="uq_admin_configs_tenant_key"),
        Index("ix_admin_configs_tenant_key", "tenant_id", "key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=DEFAULT_TENANT_ID,
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_by_identity_user_id: Mapped[str | None] = mapped_column(String(36))


class SceneSpecSnapshot(Base):
    """不可变 SceneSpec 快照（SCENE-002）：insert-only，无 updated_at / update 路径。"""

    __tablename__ = "scene_spec_snapshots"
    __table_args__ = (
        Index(
            "ix_scene_spec_snapshots_tenant_content_hash",
            "tenant_id",
            "content_hash",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    structure_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("structure_snapshots.id"), nullable=False
    )
    target_room_id: Mapped[str] = mapped_column(String(128), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    canonical_rules_version: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    structure_snapshot: Mapped[StructureSnapshot] = relationship()
    render_scene: Mapped["RenderScene | None"] = relationship(
        back_populates="scene_spec_snapshot",
        uselist=False,
    )


class RenderJob(TimestampMixin, Base):
    __tablename__ = "render_jobs"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_render_jobs_user_idempotency_key",
        ),
        CheckConstraint(
            "status in ("
            "'CREATED', 'PLAN_RESOLVED', 'STRUCTURE_READY', 'QUEUED', 'RENDERING', "
            "'PARTIAL_READY', 'SUCCEEDED', 'FAILED', 'EXPIRED'"
            ")",
            name="ck_render_jobs_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    floor_plan_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("floor_plan_snapshots.id")
    )
    structure_snapshot_id: Mapped[str | None] = mapped_column(ForeignKey("structure_snapshots.id"))
    style_template_id: Mapped[str] = mapped_column(ForeignKey("style_templates.id"), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default=RenderJobStatus.CREATED.value)
    failure_summary: Mapped[str | None] = mapped_column(Text)
    renderer_config_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    # ROLLOUT-001: 完成通知通过条件更新原子领取；避免重复 worker 消息造成重复发送。
    # 保持 NULL 表示尚未领取，历史任务升级后可按当前通知配置正常领取一次。
    render_done_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped[User] = relationship(back_populates="render_jobs")
    floor_plan_snapshot: Mapped[FloorPlanSnapshot | None] = relationship(
        back_populates="render_jobs"
    )
    structure_snapshot: Mapped[StructureSnapshot | None] = relationship(
        back_populates="render_jobs"
    )
    style_template: Mapped[StyleTemplate] = relationship(back_populates="render_jobs")
    quota_entries: Mapped[list[DailyQuotaLedger]] = relationship(back_populates="render_job")
    scenes: Mapped[list["RenderScene"]] = relationship(back_populates="render_job")
    consult_leads: Mapped[list["ConsultLead"]] = relationship(back_populates="render_job")


class RenderScene(TimestampMixin, Base):
    __tablename__ = "render_scenes"
    __table_args__ = (
        # watchdog 扫描超租期 RENDERING 场景(OPT1-5)
        Index("ix_render_scenes_status_lease", "status", "lease_expires_at"),
        UniqueConstraint(
            "scene_spec_snapshot_id",
            name="uq_render_scenes_scene_spec_snapshot_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    render_job_id: Mapped[str] = mapped_column(ForeignKey("render_jobs.id"), nullable=False)
    room_type: Mapped[str] = mapped_column(String(64), nullable=False)
    structure_room_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 用户选定的完整 v3 相机（小程序 3D 预览），坐标单位为世界毫米；
    # 新建任务应用层强制非空且不提供系统推导。
    camera_params: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 新建任务必须绑定 SceneSpec V2；NULL/旧版本在 worker 中直接失败。
    scene_spec_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("scene_spec_snapshots.id"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    failure_reason: Mapped[str | None] = mapped_column(Text)
    # OPT3-2:结构化失败归因(不解析 failure_reason 字符串)。failure_code=稳定失败码;
    # failure_origin=user|system|provider,配额冲正据此判(system/provider 且整户无交付→冲正)。
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_origin: Mapped[str | None] = mapped_column(String(16), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 场景租约(OPT1-5):单场景执行者标识与到期时间;worker 崩溃后 watchdog 凭此回收
    claim_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 选中资产(OPT1-13 S10):不加 FK——assets→scenes 已有外键,反向再加成环
    # (sqlite create_all 不支持后置 use_alter 约束),由应用层维护。
    selected_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    render_job: Mapped[RenderJob] = relationship(back_populates="scenes")
    scene_spec_snapshot: Mapped[SceneSpecSnapshot | None] = relationship(
        back_populates="render_scene",
    )
    assets: Mapped[list["RenderAsset"]] = relationship(back_populates="scene")
    attempts: Mapped[list["RenderAttempt"]] = relationship(back_populates="scene")


class RenderAsset(TimestampMixin, Base):
    __tablename__ = "render_assets"
    __table_args__ = (
        Index(
            "ix_render_assets_scene_variant_hash",
            "render_scene_id",
            "variant",
            "content_hash",
        ),
        UniqueConstraint(
            "render_scene_id",
            "variant",
            "render_input_hash",
            "renderer_config_hash",
            name="uq_render_assets_scene_variant_input_renderer",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    render_scene_id: Mapped[str] = mapped_column(ForeignKey("render_scenes.id"), nullable=False)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_request_id: Mapped[str | None] = mapped_column(String(128))
    # 候选资产状态(OPT1-13 S10):candidate | selected | rejected
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="selected")
    # AI 主产物使用 ai_primary；ai_repaired/ai_regenerated 由阶段 C repair/A2 写入。
    variant: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="ai_primary"
    )
    object_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    render_input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    renderer_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provenance_manifest_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )

    scene: Mapped[RenderScene] = relationship(back_populates="assets")


class RenderRecoveryDecision(Base):
    """阶段 C 不可变恢复决策证据；不使用 TimestampMixin 以禁止更新语义。"""

    __tablename__ = "render_recovery_decisions"
    __table_args__ = (
        UniqueConstraint(
            "render_scene_id", "mode", "policy_hash", "decision_hash",
            name="uq_render_recovery_decisions_idem",
        ),
        Index("ix_render_recovery_decisions_tenant_scene", "tenant_id", "render_scene_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, default=DEFAULT_TENANT_ID
    )
    render_scene_id: Mapped[str] = mapped_column(
        ForeignKey("render_scenes.id", ondelete="RESTRICT"), nullable=False
    )
    source_asset_id: Mapped[str] = mapped_column(
        ForeignKey("render_assets.id", ondelete="RESTRICT"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(96), nullable=False)
    decision_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RenderRecoveryDecisionReport(Base):
    """决策与质量报告的显式、不可变多对多审计关联。"""

    __tablename__ = "render_recovery_decision_reports"
    __table_args__ = (
        UniqueConstraint(
            "render_recovery_decision_id", "render_quality_report_id",
            name="uq_render_recovery_decision_reports",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    render_recovery_decision_id: Mapped[str] = mapped_column(
        ForeignKey("render_recovery_decisions.id", ondelete="RESTRICT"), nullable=False
    )
    render_quality_report_id: Mapped[str] = mapped_column(
        ForeignKey("render_quality_reports.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RenderQualityReport(Base):
    """不可变质量报告(阶段 B1 / AI-RENDER-300,设计 §5.1)。

    insert-only:不带 updated_at;规则或阈值变化必须生成新 policy_version 和新
    报告,绝不覆盖旧结果。幂等由唯一键 (render_asset_id, report_type,
    schema_version, policy_version, input_hash) 决定;report_hash(canonical
    报告文档 SHA-256)只回答"质量事实是否相同",不参与行身份(§5.2)。

    删除语义(§5.1 硬要求):FK 全部 ON DELETE RESTRICT,ORM 两侧 relationship
    均不配置删除级联——被报告引用的 tenant/scene/asset/attempt 不能硬删除。
    """

    __tablename__ = "render_quality_reports"
    __table_args__ = (
        UniqueConstraint(
            "render_asset_id",
            "report_type",
            "schema_version",
            "policy_version",
            "input_hash",
            name="uq_render_quality_reports_idem",
        ),
        Index(
            "ix_render_quality_reports_tenant_scene",
            "tenant_id",
            "render_scene_id",
        ),
        Index("ix_render_quality_reports_report_hash", "report_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
    )
    render_scene_id: Mapped[str] = mapped_column(
        ForeignKey("render_scenes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    render_asset_id: Mapped[str] = mapped_column(
        ForeignKey("render_assets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # deterministic | semantic(B2);v1 报告固定 deterministic
    report_type: Mapped[str] = mapped_column(String(16), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    # shadow | hard_gate;阶段 B 固定 shadow
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    # PASS | FAIL | UNKNOWN
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    # SceneSpec/相机/布局/ControlBundle/资产/质量配置的组合 hash(唯一键)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # canonical 文档「input」键原文(六个输入分量,§5.3);组合 hash 落
    # input_hash 列参与唯一键,分量存这里供行 → 契约重建与排障,不另入索引
    input_hashes_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # canonical 报告文档 SHA-256(quality_report.compute_report_hash)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_versions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    issues_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    # B2 的 quality_vlm attempt;B1 恒空,由 quality_service 强制(§4.1)
    source_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_attempts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # 代码、规则、依赖版本等运行留痕;不进入 canonical 文档与 report_hash(§5.2)
    runtime_version_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # 应用层以 default=utcnow 写值;DB 侧另有 NOT NULL + server_default
    # (260726 迁移,P2 评审),raw-SQL insert 也能拿到时间戳——两路同义,
    # 模型不落 server_default 与既有惯例一致(见 TimestampMixin)。
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    scene: Mapped[RenderScene] = relationship()
    asset: Mapped[RenderAsset] = relationship()
    source_attempt: Mapped["RenderAttempt | None"] = relationship()


class RenderAttempt(TimestampMixin, Base):
    """AI 渲染调用留痕(OPT1-13 S7):每次真实 HTTP 调用一行,write-ahead 独立 commit。"""

    __tablename__ = "render_attempts"
    __table_args__ = (
        UniqueConstraint(
            "render_scene_id",
            "attempt_type",
            "attempt_no",
            name="uq_render_attempts_scene_type_no",
        ),
        Index("ix_render_attempts_scene", "render_scene_id"),
        Index(
            "ix_render_attempts_scene_type_input",
            "render_scene_id",
            "attempt_type",
            "input_hash",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    render_scene_id: Mapped[str] = mapped_column(ForeignKey("render_scenes.id"), nullable=False)
    # generation | quality_vlm
    attempt_type: Mapped[str] = mapped_column(String(16), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    model_protocol: Mapped[str | None] = mapped_column(String(32))
    model_name: Mapped[str | None] = mapped_column(String(128))
    model_params_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    prompt: Mapped[str | None] = mapped_column(Text)
    negative_prompt: Mapped[str | None] = mapped_column(Text)
    control_image_hash: Mapped[str | None] = mapped_column(String(64))
    # 供应商 seed 是 uint32(可达 ~42 亿),超 int4 上限,须 BIGINT(见 260710 迁移)
    seed: Mapped[int | None] = mapped_column(BigInteger)
    provider_request_id: Mapped[str | None] = mapped_column(String(128))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64))
    usage_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    unit_price_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    asset_id: Mapped[str | None] = mapped_column(String(36))
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    renderer_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    runtime_version_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    scene: Mapped[RenderScene] = relationship(back_populates="attempts")


class ConsultLead(TimestampMixin, Base):
    __tablename__ = "consult_leads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    render_job_id: Mapped[str | None] = mapped_column(ForeignKey("render_jobs.id"))
    floor_plan_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("floor_plan_snapshots.id"),
        nullable=True,
    )
    style_template_id: Mapped[str | None] = mapped_column(
        ForeignKey("style_templates.id"),
        nullable=True,
    )
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    phone_hash: Mapped[str | None] = mapped_column(String(64))
    contact_name: Mapped[str] = mapped_column(String(64), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="new", nullable=False)

    user: Mapped[User] = relationship(back_populates="consult_leads")
    render_job: Mapped[RenderJob | None] = relationship(back_populates="consult_leads")
    floor_plan_snapshot: Mapped[FloorPlanSnapshot | None] = relationship(
        back_populates="consult_leads"
    )
    style_template: Mapped[StyleTemplate | None] = relationship(back_populates="consult_leads")
    followups: Mapped[list["ConsultLeadFollowUp"]] = relationship(
        back_populates="lead",
        order_by="ConsultLeadFollowUp.created_at, ConsultLeadFollowUp.id",
    )


class ConsultLeadFollowUp(TimestampMixin, Base):
    __tablename__ = "consult_lead_followups"
    __table_args__ = (
        Index(
            "ix_consult_lead_followups_tenant_lead_created",
            "tenant_id",
            "lead_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=DEFAULT_TENANT_ID,
    )
    lead_id: Mapped[str] = mapped_column(ForeignKey("consult_leads.id"), nullable=False)
    operator_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)

    lead: Mapped[ConsultLead] = relationship(back_populates="followups")


# ---------------------------------------------------------------------------
# Kujiale cache tables
# ---------------------------------------------------------------------------


class KujialeCommunity(TimestampMixin, Base):
    __tablename__ = "kujiale_communities"
    __table_args__ = (
        Index("ix_kujiale_communities_city_id", "city_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    community_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    province_id: Mapped[int | None] = mapped_column(Integer)
    province_name: Mapped[str | None] = mapped_column(String(64))
    city_id: Mapped[int] = mapped_column(Integer, nullable=False)
    city_name: Mapped[str] = mapped_column(String(64), nullable=False)
    region_id: Mapped[int | None] = mapped_column(Integer)
    region_name: Mapped[str | None] = mapped_column(String(64))

    floorplans: Mapped[list["KujialeFloorplan"]] = relationship(
        "KujialeFloorplan",
        primaryjoin="foreign(KujialeFloorplan.community_id) == KujialeCommunity.community_id",
        back_populates="community",
    )


class KujialeFloorplan(TimestampMixin, Base):
    __tablename__ = "kujiale_floorplans"
    __table_args__ = (
        Index("ix_kujiale_floorplans_community_id", "community_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    community_id: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    area_square_meters: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    room_summary: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    thumbnail_url: Mapped[str | None] = mapped_column(Text)
    province: Mapped[str | None] = mapped_column(String(64))
    city: Mapped[str | None] = mapped_column(String(64))
    design_id: Mapped[str | None] = mapped_column(String(64))

    community: Mapped[KujialeCommunity | None] = relationship(
        "KujialeCommunity",
        primaryjoin="foreign(KujialeFloorplan.community_id) == KujialeCommunity.community_id",
        back_populates="floorplans",
    )
    structure: Mapped["KujialeStructure | None"] = relationship(back_populates="floorplan")


class KujialeStructure(TimestampMixin, Base):
    __tablename__ = "kujiale_structures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("kujiale_floorplans.plan_id"),
        unique=True,
        nullable=False,
    )
    rooms: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    walls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    openings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    elements: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    raw_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    floorplan: Mapped[KujialeFloorplan] = relationship(back_populates="structure")


# Domain models — imported so Alembic can discover them during autogenerate
from app.domains.ai_models.models import AiModelConfig  # noqa: E402, F401

# Design asset catalog (ASSET-001)
from app.domains.design_assets.models import (  # noqa: E402, F401
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetReview,
    DesignAssetSourceUploadIntent,
    DesignAssetValidationReport,
    DesignAssetVersion,
)
from app.domains.identity.models import (  # noqa: E402, F401
    AppClient,
    IdentityAuditEvent,
    IdentityUser,
    Permission,
    RefreshToken,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
    UserSession,
)

# Material domain models
from app.domains.material.models import (  # noqa: E402, F401
    MaterialBrand,
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
    MaterialTagGroup,
)

# Outbox model
from app.domains.outbox.models import OutboxEvent  # noqa: E402, F401
from app.domains.projects.models import Project, ProjectProduct  # noqa: E402, F401
from app.domains.quantity.models import (  # noqa: E402, F401
    QuantityComponent,
    QuantityExport,
    QuantityFace,
    QuantityMaterialSnapshot,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantityPart,
    QuantitySheet,
    QuantitySyncFailure,
)

# Scene compiler artifacts (COMPILER-001)
from app.domains.scene_compiler.models import (  # noqa: E402, F401
    CompiledSceneArtifact,
    PreviewComputationCache,
)
