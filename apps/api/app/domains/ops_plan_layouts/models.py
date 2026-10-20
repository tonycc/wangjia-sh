from datetime import UTC, datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class OpsPlanLayout(Base):
    __tablename__ = "ops_plan_layouts"
    __table_args__ = (
        UniqueConstraint(
            "kujiale_plan_id",
            "structure_content_hash",
            name="uq_ops_plan_layouts_plan_structure",
        ),
        CheckConstraint("version >= 1", name="ck_ops_plan_layouts_version_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kujiale_plan_id: Mapped[str] = mapped_column(String(128), nullable=False)
    structure_content_hash: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
    )
