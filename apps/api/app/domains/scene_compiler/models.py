"""CompiledSceneArtifact 持久化模型（COMPILER-001）。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class CompiledSceneArtifact(Base):
    """insert-only preview/render 编译产物。"""

    __tablename__ = "compiled_scene_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "scene_spec_snapshot_id",
            "artifact_kind",
            "compiler_version",
            name="uq_compiled_scene_artifacts_snapshot_kind_version",
        ),
        Index(
            "ix_compiled_scene_artifacts_tenant_snapshot",
            "tenant_id",
            "scene_spec_snapshot_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    scene_spec_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("scene_spec_snapshots.id"), nullable=False
    )
    artifact_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    compiler_version: Mapped[str] = mapped_column(String(64), nullable=False)
    scene_spec_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_bindings_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    compile_input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    glb_object_path: Mapped[str] = mapped_column(String(512), nullable=False)
    glb_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    glb_byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    glb_content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    manifest_object_path: Mapped[str] = mapped_column(String(512), nullable=False)
    manifest_canonical_json: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class PreviewComputationCache(Base):
    """内容寻址的权威求解结果/产物指针，不保存签名 URL 或访问凭据。"""

    __tablename__ = "preview_computation_cache"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow,
    )
