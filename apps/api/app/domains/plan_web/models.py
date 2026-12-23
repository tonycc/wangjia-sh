from datetime import UTC, datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UserPlan(Base):
    """网站用户保存的方案；同一户型可以有多份。"""

    __tablename__ = "user_plans"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_user_plans_version_positive"),
        Index("ix_user_plans_user_updated", "user_id", "updated_at"),
    )

    # 由网页生成，重复提交不会产生两份。
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    structure_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("structure_snapshots.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    document: Mapped[dict] = mapped_column(JSON, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
