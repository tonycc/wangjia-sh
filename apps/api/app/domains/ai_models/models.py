from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class AiModelConfig(TenantScopedBase):
    __tablename__ = "ai_model_configs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "name",
            name="uq_ai_model_configs_tenant_name",
        ),
        Index(
            "uq_ai_model_configs_tenant_default",
            "tenant_id",
            unique=True,
            sqlite_where=text("is_default = 1"),
            postgresql_where=text("is_default = true"),
        ),
        Index(
            "ix_ai_model_configs_tenant_updated",
            "tenant_id",
            "updated_at",
        ),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_preset: Mapped[str] = mapped_column(String(32), nullable=False)
    protocol: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    api_key_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    verification_status: Mapped[str] = mapped_column(
        String(16),
        default="unverified",
        nullable=False,
    )
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_message: Mapped[str | None] = mapped_column(Text)
