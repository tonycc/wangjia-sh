from sqlalchemy import Boolean, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class BrandParty(TenantScopedBase):
    __tablename__ = "brand_parties"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    region: Mapped[str | None] = mapped_column(String(128), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    supplier_category: Mapped[str] = mapped_column(String(16), nullable=False, default="product")
    stock_status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_stock")
    is_annual_standard: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")

    __table_args__ = (Index("ix_brand_parties_tenant_status", "tenant_id", "status"),)


class BrandPartyAccount(TenantScopedBase):
    __tablename__ = "brand_party_accounts"

    brand_party_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("brand_parties.id"), nullable=False
    )
    identity_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index("ix_brand_party_accounts_party", "brand_party_id", "status"),
        Index(
            "uq_brand_party_accounts_user",
            "identity_user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_brand_party_accounts_one_admin",
            "brand_party_id",
            unique=True,
            postgresql_where=text("is_admin AND deleted_at IS NULL"),
            sqlite_where=text("is_admin = 1 AND deleted_at IS NULL"),
        ),
    )
