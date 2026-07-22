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

    floor_plan_snapshot: Mapped[FloorPlanSnapshot] = relationship(
        back_populates="structure_snapshots"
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
    # ROLLOUT-001: 每个新任务在创建时冻结 ai|pbr，避免运营开关变更影响排队任务。
    # 此列由 RENDER-002 migration 创建；历史行允许 NULL，并在读取时按 ai 解释。
    render_strategy: Mapped[str | None] = mapped_column(String(32), nullable=True)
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
    # 用户选定机位(小程序 3D 预览):{"v":1,"eye":[x,y],"target":[x,y]} 世界毫米;
    # None=启发式机位。几何非法由 pipeline 回退启发式,不使渲染失败
    camera_params: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # SCENE-002:旁路冻结 SceneSpec；历史行允许 NULL，新建任务应用层强制非空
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
    # RENDER-002:preview | pbr_base | ai_enhanced；历史 selected AI 资产默认 ai_enhanced。
    variant: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="ai_enhanced"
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
    compiled_scene_artifact_id: Mapped[str | None] = mapped_column(
        ForeignKey("compiled_scene_artifacts.id"), nullable=True
    )
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    renderer_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    runtime_version_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    scene: Mapped[RenderScene] = relationship(back_populates="attempts")


# ---------------------------------------------------------------------------
# SHADOW-001 新旧链双轨影子评测（评测/准入任务，不触达正式链）
# ---------------------------------------------------------------------------


class ShadowEvaluationRun(TimestampMixin, Base):
    """一个不可变评测批次。封存（SEALED）后 insert-only，不得重跑覆盖。

    聚合 ``summary_json`` 仅作索引，权威结果以可复算 canonical report 与 case
    原始证据为准（§3.2）。同一 tenant + config_hash 只允许一个活动 run，由
    ``uq_shadow_eval_runs_active_tenant_config`` partial unique index 在数据库层
    保证（封存/取消后可用新 config 新建 run），消除先查后插竞态。
    """

    __tablename__ = "shadow_evaluation_runs"
    __table_args__ = (
        CheckConstraint(
            "status in ('DRAFT', 'SAMPLE_FROZEN', 'EVALUATING', 'SEALED', 'CANCELLED')",
            name="ck_shadow_eval_runs_status",
        ),
        CheckConstraint(
            "decision is null or decision in ('GO', 'EXTEND', 'NO_GO')",
            name="ck_shadow_eval_runs_decision",
        ),
        Index("ix_shadow_eval_runs_tenant_config", "tenant_id", "config_hash"),
        # 活动 run 唯一性（#6）：partial unique index 仅在活动状态集合上约束
        # (tenant_id, config_hash) 唯一，数据库层消除 create_run 先查后插竞态。
        # 封存/取消后退出活动集合，可用新 config（新 hash）新建。
        Index(
            "uq_shadow_eval_runs_active_tenant_config",
            "tenant_id",
            "config_hash",
            unique=True,
            postgresql_where=text(
                "status IN ('DRAFT', 'SAMPLE_FROZEN', 'EVALUATING')"
            ),
            sqlite_where=text("status IN ('DRAFT', 'SAMPLE_FROZEN', 'EVALUATING')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT")
    # 冻结的 ShadowEvaluationConfigV1（canonical）及其内容 hash。
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 样本选择截止时间（冻结后不再纳入新 case）。
    sample_window_end_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 内容寻址的最终 canonical report（对象路径/hash）与决策。
    report_object_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    report_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(16), nullable=True)
    decision_reasons_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # 隔离验证（由编排/故障注入步骤记录）：封存认证前必须 verified；violated 直接 NO_GO。
    isolation_verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    isolation_violated: Mapped[bool] = mapped_column(default=False, nullable=False)
    # 隔离验证证据的内容寻址 hash（对账 quota/selected/状态/通知零差异的原始证据）。
    isolation_evidence_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 固定夹具回归通过率（CI 记录）：None 表示未跑，结构证据缺失。
    fixture_regression_pass_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 4), nullable=True
    )
    # 固定夹具回归报告的内容寻址 hash（通过率必须可追溯到原始报告）。
    fixture_regression_report_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )

    cases: Mapped[list["ShadowEvaluationCase"]] = relationship(back_populates="run")


class ShadowEvaluationCase(TimestampMixin, Base):
    """配对 case：同一不可变 snapshot 下旧 AI 臂与新 PBR 臂的对照证据（§3.3）。

    只存非密钥快照，不复制 prompt 隐私、不存签名 URL。``FAILED_SHADOW`` 是评测
    结果，不映射为正式 ``RenderScene`` 失败。幂等键覆盖 run + scene + snapshot。
    成本 ``*_cost`` 为 NULL 且 ``*_cost_unknown=True`` 表示 unknown，不得按 0 计。
    """

    __tablename__ = "shadow_evaluation_cases"
    __table_args__ = (
        CheckConstraint(
            "status in ("
            "'DISCOVERED', 'INELIGIBLE', 'READY', 'PBR_QUEUED', 'PBR_RUNNING', "
            "'COMPLETE', 'FAILED_SHADOW', 'CANCELLED'"
            ")",
            name="ck_shadow_eval_cases_status",
        ),
        UniqueConstraint(
            "run_id",
            "render_scene_id",
            "snapshot_hash",
            name="uq_shadow_eval_cases_run_scene_snapshot",
        ),
        UniqueConstraint("idempotency_key", name="uq_shadow_eval_cases_idempotency_key"),
        Index("ix_shadow_eval_cases_run_status", "run_id", "status"),
        # 成本 unknown 一致性（#7）：unknown 当且仅当 cost 为 NULL，杜绝 NULL 成本
        # 被误记为已知（从而低估 unknown 比例、影响准入结论）。
        CheckConstraint(
            "ai_cost_unknown = (ai_cost IS NULL)",
            name="ck_shadow_eval_cases_ai_cost_unknown",
        ),
        CheckConstraint(
            "pbr_cost_unknown = (pbr_cost IS NULL)",
            name="ck_shadow_eval_cases_pbr_cost_unknown",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("shadow_evaluation_runs.id"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    render_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_jobs.id"), nullable=True
    )
    render_scene_id: Mapped[str] = mapped_column(
        ForeignKey("render_scenes.id"), nullable=False
    )
    scene_spec_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("scene_spec_snapshots.id"), nullable=False
    )
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DISCOVERED"
    )
    room_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # eligibility 稳定排除码 / 终态码（见 shadow.schemas）。
    ineligible_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    terminal_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # --- 旧 AI 正式臂（复用既有 attempt/asset，不新增 AI 调用） ---
    ai_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_attempts.id"), nullable=True
    )
    ai_asset_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_assets.id"), nullable=True
    )
    ai_success: Mapped[bool | None] = mapped_column(nullable=True)
    ai_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    # NULL 成本即 unknown（#7）：默认 True 与约束 ai_cost_unknown=(ai_cost IS NULL) 一致。
    ai_cost_unknown: Mapped[bool] = mapped_column(default=True, nullable=False)
    ai_evidence_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    # --- 新 PBR 影子臂（candidate/评测证据，绝不 selected） ---
    pbr_render_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_attempts.id"), nullable=True
    )
    pbr_quality_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_attempts.id"), nullable=True
    )
    pbr_asset_id: Mapped[str | None] = mapped_column(
        ForeignKey("render_assets.id"), nullable=True
    )
    pbr_quality_report_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 质量门结论（PASS/FAIL）：从绑定的质量报告推导，结构硬门槛据此统计。
    pbr_structure_passed: Mapped[bool | None] = mapped_column(nullable=True)
    pbr_success: Mapped[bool | None] = mapped_column(nullable=True)
    pbr_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pbr_gpu_seconds: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    pbr_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    # NULL 成本即 unknown（#7）：默认 True 与约束 pbr_cost_unknown=(pbr_cost IS NULL) 一致。
    pbr_cost_unknown: Mapped[bool] = mapped_column(default=True, nullable=False)
    pbr_evidence_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    # --- case 级端到端时长与盲评引用 ---
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    case_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    blind_eval_score_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    run: Mapped[ShadowEvaluationRun] = relationship(back_populates="cases")


class ConsultLead(TimestampMixin, Base):
    __tablename__ = "consult_leads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    render_job_id: Mapped[str | None] = mapped_column(ForeignKey("render_jobs.id"))
    floor_plan_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("floor_plan_snapshots.id"),
        nullable=False,
    )
    style_template_id: Mapped[str] = mapped_column(ForeignKey("style_templates.id"), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    phone_hash: Mapped[str | None] = mapped_column(String(64))
    contact_name: Mapped[str] = mapped_column(String(64), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="new", nullable=False)

    user: Mapped[User] = relationship(back_populates="consult_leads")
    render_job: Mapped[RenderJob | None] = relationship(back_populates="consult_leads")
    floor_plan_snapshot: Mapped[FloorPlanSnapshot] = relationship(back_populates="consult_leads")
    style_template: Mapped[StyleTemplate] = relationship(back_populates="consult_leads")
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
    DesignAssetLod,
    MaterialAssetBinding,
    PbrMaterialAsset,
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
    MaterialSku,
)

# Outbox model
from app.domains.outbox.models import OutboxEvent  # noqa: E402, F401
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
from app.domains.scene_compiler.models import CompiledSceneArtifact  # noqa: E402, F401
