from sqlalchemy import Boolean, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.brand_party.models import BrandParty as BrandParty  # noqa: F401
from app.domains.identity.base import TenantScopedBase
from app.domains.identity.models import Organization as Organization  # noqa: F401


class Project(TenantScopedBase):
    __tablename__ = "projects_projects"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    client_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    address: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    designer_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    headquarters: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("identity_organizations.id"), nullable=True
    )
    design_supplier_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("brand_parties.id"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_projects_tenant_code"),
        Index("ix_projects_tenant_updated", "tenant_id", "updated_at"),
        Index("ix_projects_organization", "tenant_id", "organization_id"),
        Index("ix_projects_design_supplier", "tenant_id", "design_supplier_id"),
    )


class ProjectProduct(TenantScopedBase):
    __tablename__ = "projects_project_products"

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects_projects.id"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("materials_products.id"), nullable=False
    )
    project_product_code: Mapped[str] = mapped_column(
        String(64), nullable=False, default=""
    )

    __table_args__ = (
        Index(
            "ix_project_products_tenant_project",
            "tenant_id",
            "project_id",
        ),
        Index(
            "uq_project_products_active_product",
            "tenant_id",
            "project_id",
            "product_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_project_products_active_code",
            "tenant_id",
            "project_id",
            "project_product_code",
            unique=True,
            postgresql_where=text(
                "deleted_at IS NULL AND project_product_code <> ''"
            ),
            sqlite_where=text(
                "deleted_at IS NULL AND project_product_code <> ''"
            ),
        ),
    )
