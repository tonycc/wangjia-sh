from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.domains.brand_party.models import BrandParty
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.identity.models import Organization, Tenant
from app.domains.identity.org_scope import CompanyScope
from app.domains.material.errors import ProductExpiredError
from app.domains.material.image_storage import ProductImageStorage
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
)
from app.domains.material.validity import is_product_expired, product_not_expired_clause
from app.domains.projects.errors import (
    MaterialProductNotFoundError,
    ProjectCodeExistsError,
    ProjectNotFoundError,
    ProjectProductCodeExistsError,
    ProjectProductExistsError,
    ProjectProductNotFoundError,
)
from app.domains.projects.models import Project, ProjectProduct
from app.domains.projects.schemas import (
    DesignSupplierOption,
    ProductCatalogFilterOptionsResponse,
    ProductCatalogItemResponse,
    ProductCategoryGroupResponse,
    ProjectCodePreviewResponse,
    ProjectCreate,
    ProjectProductAdd,
    ProjectProductResponse,
    ProjectResponse,
    ProjectUpdate,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _make_audit_data(subject, action: str, target_type: str, target_id: str) -> dict:
    return {
        "subject_scope": SubjectScope.TENANT,
        "identity_user_id": subject.identity_user_id,
        "client_id": subject.client_id,
        "client_type": subject.client_type,
        "action": action,
        "result": "success",
        "trace_id": "",
        "tenant_id": subject.tenant_id,
        "membership_id": subject.membership_id,
        "target_type": target_type,
        "target_id": target_id,
    }


def _clean(value: str | None) -> str:
    return (value or "").strip()


class ProjectService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self._audit = IdentityAuditService(db_session)
        self._product_images = ProductImageStorage()
        self.company_scope = CompanyScope.allow_all()
        self._company_names: dict[str, tuple[str, dict[str, str]]] = {}
        self._supplier_names: dict[str, str | None] = {}

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------
    def list_projects(self, tenant_id: str, keyword: str | None = None) -> list[ProjectResponse]:
        stmt = select(Project).where(
            Project.tenant_id == tenant_id,
            Project.deleted_at.is_(None),
        )
        normalized_keyword = _clean(keyword).lower()
        if normalized_keyword:
            pattern = f"%{normalized_keyword}%"
            stmt = stmt.where(
                or_(
                    Project.code.ilike(pattern),
                    Project.name.ilike(pattern),
                    Project.client_name.ilike(pattern),
                    Project.address.ilike(pattern),
                    Project.designer_name.ilike(pattern),
                    Project.design_supplier_id.in_(
                        select(BrandParty.id).where(
                            BrandParty.tenant_id == tenant_id,
                            BrandParty.deleted_at.is_(None),
                            BrandParty.name.ilike(pattern),
                        )
                    ),
                )
            )
        if not self.company_scope.unrestricted:
            if self.company_scope.design_supplier_scoped:
                if not self.company_scope.design_supplier_id:
                    return []
                stmt = stmt.where(
                    Project.design_supplier_id == self.company_scope.design_supplier_id
                )
            else:
                if not self.company_scope.organization_ids:
                    return []
                stmt = stmt.where(Project.organization_id.in_(self.company_scope.organization_ids))
        projects = self.db_session.scalars(
            stmt.order_by(Project.created_at.desc(), Project.name)
        ).all()
        self._remember_suppliers(projects)
        return [self._to_project_response(project) for project in projects]

    def list_design_suppliers(self, tenant_id: str) -> list[DesignSupplierOption]:
        parties = self.db_session.scalars(
            select(BrandParty)
            .where(
                BrandParty.tenant_id == tenant_id,
                BrandParty.deleted_at.is_(None),
                BrandParty.supplier_category == "design",
                BrandParty.status == "active",
            )
            .order_by(BrandParty.name, BrandParty.id)
        ).all()
        return [
            DesignSupplierOption(id=party.id, name=party.name, status=party.status)
            for party in parties
        ]

    def preview_next_code(self, tenant_id: str) -> ProjectCodePreviewResponse:
        return ProjectCodePreviewResponse(code=self._next_code(tenant_id))

    def create_project(
        self,
        tenant_id: str,
        data: ProjectCreate,
        subject,
    ) -> ProjectResponse:
        code = _clean(data.code) or self._next_code(tenant_id)
        self._ensure_code_available(tenant_id, code)
        name = _clean(data.name)
        if not name:
            raise ValueError("项目名称不能为空")
        project = Project(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=code,
            name=name,
            client_name=_clean(data.client_name),
            address=_clean(data.address),
            designer_name=_clean(data.designer_name),
            phone=_clean(data.phone),
            remark=_clean(data.remark),
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self._assign_company(project, data, tenant_id, creating=True)
        self._assign_design_supplier(project, data, tenant_id, creating=True)
        self.db_session.add(project)
        try:
            self.db_session.flush()
        except IntegrityError as error:
            self.db_session.rollback()
            raise ProjectCodeExistsError(code) from error
        self._audit.record_event(
            **_make_audit_data(subject, "project.create", "project", project.id),
        )
        return self._to_project_response(project)

    def get_project(self, tenant_id: str, project_id: str) -> ProjectResponse:
        return self._to_project_response(self._get_project_or_raise(project_id, tenant_id))

    def update_project(
        self,
        tenant_id: str,
        project_id: str,
        data: ProjectUpdate,
        subject,
    ) -> ProjectResponse:
        project = self._get_project_or_raise(project_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if "name" in changes:
            name = _clean(changes.pop("name"))
            if not name:
                raise ValueError("项目名称不能为空")
            if name != project.name:
                project.name = name
                self._sync_quantity_sheet_name(tenant_id, project.code, name)
        for field in ("client_name", "address", "designer_name", "phone", "remark"):
            if field in changes:
                setattr(project, field, _clean(changes[field]))
        self._assign_company(project, data, tenant_id, creating=False)
        self._assign_design_supplier(project, data, tenant_id, creating=False)
        if (
            changes
            or "name" in data.model_fields_set
            or self._company_fields_set(data)
            or "design_supplier_id" in data.model_fields_set
        ):
            project.updated_by = subject.identity_user_id
            project.version += 1
            self.db_session.flush()
            self._audit.record_event(
                **_make_audit_data(subject, "project.update", "project", project.id),
            )
        return self._to_project_response(project)

    def _sync_quantity_sheet_name(self, tenant_id: str, project_code: str, name: str) -> None:
        from app.domains.quantity.models import QuantitySheet

        sheet = self.db_session.scalar(
            select(QuantitySheet).where(
                QuantitySheet.tenant_id == tenant_id,
                QuantitySheet.project_code == project_code,
                QuantitySheet.deleted_at.is_(None),
            )
        )
        if sheet is not None:
            sheet.name = name

    def _get_project_or_raise(self, project_id: str, tenant_id: str) -> Project:
        project = self.db_session.scalar(
            select(Project).where(
                Project.id == project_id,
                Project.tenant_id == tenant_id,
                Project.deleted_at.is_(None),
            )
        )
        if project is None or not self._project_visible(project):
            raise ProjectNotFoundError(project_id)
        return project

    def _next_code(self, tenant_id: str) -> str:
        today = datetime.now(UTC).astimezone(SHANGHAI)
        prefix = f"XM-{today:%Y%m%d}-"
        codes = self.db_session.scalars(
            select(Project.code).where(
                Project.tenant_id == tenant_id,
                Project.code.like(f"{prefix}%"),
            )
        ).all()
        highest = 0
        for code in codes:
            try:
                sequence = int(code[len(prefix):])
            except ValueError:
                continue
            highest = max(highest, sequence)
        return f"{prefix}{highest + 1:03d}"

    def _ensure_code_available(self, tenant_id: str, code: str) -> None:
        exists = self.db_session.scalar(
            select(Project.id).where(
                Project.tenant_id == tenant_id,
                Project.code == code,
            )
        )
        if exists is not None:
            raise ProjectCodeExistsError(code)

    def _project_visible(self, project: Project) -> bool:
        if self.company_scope.unrestricted:
            return True
        if self.company_scope.design_supplier_scoped:
            return (
                self.company_scope.design_supplier_id is not None
                and project.design_supplier_id == self.company_scope.design_supplier_id
            )
        return project.organization_id in self.company_scope.organization_ids

    @staticmethod
    def _company_fields_set(data) -> bool:
        return "headquarters" in data.model_fields_set or "organization_id" in data.model_fields_set

    def _assign_company(self, project: Project, data, tenant_id: str, *, creating: bool) -> None:
        if not creating and not self._company_fields_set(data):
            return
        headquarters = bool(data.headquarters)
        organization_id = _clean(data.organization_id) or None
        if headquarters and organization_id:
            raise ValueError("所属公司只能选择一个")
        if (
            not creating
            and headquarters == project.headquarters
            and organization_id == project.organization_id
        ):
            return
        if not headquarters and not organization_id:
            if self.company_scope.requires_company:
                raise ValueError("请选择所属公司")
            project.headquarters = False
            project.organization_id = None
            return
        if headquarters:
            if not self.company_scope.unrestricted:
                raise ValueError("所属公司不在当前账号的数据范围内")
            project.headquarters = True
            project.organization_id = None
            return
        org = self.db_session.get(Organization, organization_id)
        if org is None or org.deleted_at is not None or org.tenant_id != tenant_id:
            raise ValueError("所属公司不存在")
        if org.status != "active":
            raise ValueError("所属公司已停用")
        if (
            not self.company_scope.unrestricted
            and org.id not in self.company_scope.organization_ids
        ):
            raise ValueError("所属公司不在当前账号的数据范围内")
        project.headquarters = False
        project.organization_id = org.id

    def _assign_design_supplier(
        self,
        project: Project,
        data,
        tenant_id: str,
        *,
        creating: bool,
    ) -> None:
        if not creating and "design_supplier_id" not in data.model_fields_set:
            return
        supplier_id = _clean(data.design_supplier_id) or None
        if supplier_id is None:
            project.design_supplier_id = None
            return
        if not creating and supplier_id == project.design_supplier_id:
            return
        party = self.db_session.get(BrandParty, supplier_id)
        if (
            party is None
            or party.deleted_at is not None
            or party.tenant_id != tenant_id
        ):
            raise ValueError("设计供应商不存在")
        if party.supplier_category != "design":
            raise ValueError("只能关联设计供应商")
        if party.status != "active":
            raise ValueError("设计供应商已停用")
        project.design_supplier_id = party.id
        self._supplier_names[party.id] = party.name

    def _remember_suppliers(self, projects: list[Project]) -> None:
        supplier_ids = {
            project.design_supplier_id
            for project in projects
            if project.design_supplier_id
        }
        missing = supplier_ids - self._supplier_names.keys()
        if not missing:
            return
        parties = self.db_session.scalars(
            select(BrandParty).where(BrandParty.id.in_(missing))
        ).all()
        found = {party.id for party in parties}
        for party in parties:
            self._supplier_names[party.id] = None if party.deleted_at is not None else party.name
        for supplier_id in missing - found:
            self._supplier_names[supplier_id] = None

    def _supplier_name(self, supplier_id: str | None) -> str | None:
        if not supplier_id:
            return None
        if supplier_id not in self._supplier_names:
            party = self.db_session.get(BrandParty, supplier_id)
            self._supplier_names[supplier_id] = (
                party.name if party is not None and party.deleted_at is None else None
            )
        return self._supplier_names.get(supplier_id)

    def _company_label(self, tenant_id: str, project: Project) -> str | None:
        hq_name, names = self._company_names.get(tenant_id, ("", {}))
        if tenant_id not in self._company_names:
            tenant = self.db_session.get(Tenant, tenant_id)
            orgs = self.db_session.scalars(
                select(Organization).where(Organization.tenant_id == tenant_id)
            ).all()
            hq_name = tenant.name if tenant else ""
            names = {org.id: org.name for org in orgs}
            self._company_names[tenant_id] = (hq_name, names)
        if project.headquarters:
            return hq_name or None
        if project.organization_id:
            return names.get(project.organization_id)
        return None

    def _to_project_response(self, project: Project) -> ProjectResponse:
        response = ProjectResponse.model_validate(project)
        return response.model_copy(
            update={
                "organization_name": self._company_label(project.tenant_id, project),
                "design_supplier_name": self._supplier_name(project.design_supplier_id),
            }
        )

    # ------------------------------------------------------------------
    # Project product library
    # ------------------------------------------------------------------
    def list_project_products(
        self,
        tenant_id: str,
        project_id: str,
        keyword: str | None = None,
    ) -> list[ProjectProductResponse]:
        self._get_project_or_raise(project_id, tenant_id)
        ParentCategory = aliased(MaterialCategory)
        stmt = (
            select(
                ProjectProduct,
                MaterialProduct,
                MaterialCategory,
                MaterialBrand,
                ParentCategory,
            )
            .select_from(MaterialProduct)
            .outerjoin(
                ProjectProduct,
                and_(
                    ProjectProduct.product_id == MaterialProduct.id,
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.project_id == project_id,
                    ProjectProduct.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                MaterialCategory,
                and_(
                    MaterialCategory.id == MaterialProduct.category_id,
                    MaterialCategory.tenant_id == tenant_id,
                    MaterialCategory.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                ParentCategory,
                and_(
                    ParentCategory.id == MaterialCategory.parent_id,
                    ParentCategory.tenant_id == tenant_id,
                    ParentCategory.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                MaterialBrand,
                and_(
                    MaterialBrand.id == MaterialProduct.brand_id,
                    MaterialBrand.tenant_id == tenant_id,
                    MaterialBrand.deleted_at.is_(None),
                ),
            )
            .where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
                MaterialProduct.status == "active",
                product_not_expired_clause(),
            )
        )
        normalized_keyword = _clean(keyword).lower()
        if normalized_keyword:
            pattern = f"%{normalized_keyword}%"
            stmt = stmt.where(
                or_(
                    ProjectProduct.project_product_code.ilike(pattern),
                    MaterialProduct.code.ilike(pattern),
                    MaterialProduct.name.ilike(pattern),
                    MaterialCategory.name.ilike(pattern),
                    ParentCategory.name.ilike(pattern),
                    MaterialBrand.name.ilike(pattern),
                    select(MaterialSku.id).where(
                        MaterialSku.product_id == MaterialProduct.id,
                        MaterialSku.tenant_id == tenant_id,
                        MaterialSku.deleted_at.is_(None),
                        MaterialSku.status == "active",
                        or_(MaterialSku.spec.ilike(pattern), MaterialSku.unit.ilike(pattern)),
                    ).exists(),
                    select(MaterialProductTag.id).join(
                        MaterialTag, MaterialTag.id == MaterialProductTag.tag_id,
                    ).where(
                        MaterialProductTag.product_id == MaterialProduct.id,
                        MaterialProductTag.tenant_id == tenant_id,
                        MaterialProductTag.deleted_at.is_(None),
                        MaterialTag.tenant_id == tenant_id,
                        MaterialTag.deleted_at.is_(None),
                        MaterialTag.name.ilike(pattern),
                    ).exists(),
                )
            )
        rows = self.db_session.execute(
            stmt.order_by(MaterialProduct.created_at.desc(), MaterialProduct.code)
        ).all()
        display_fields = self._project_product_display_fields(
            tenant_id, [row[1].id for row in rows],
        )
        return [
            self._to_project_product_response(
                *row,
                project_id=project_id,
                display_fields=display_fields[row[1].id],
            )
            for row in rows
        ]

    def list_filter_options(
        self,
        tenant_id: str,
    ) -> ProductCatalogFilterOptionsResponse:
        product_filter = (
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.deleted_at.is_(None),
            MaterialProduct.status == "active",
            product_not_expired_clause(),
        )
        ParentCategory = aliased(MaterialCategory)
        category_rows = self.db_session.execute(
            select(ParentCategory.name, MaterialCategory.name)
            .select_from(MaterialCategory)
            .join(MaterialProduct, MaterialProduct.category_id == MaterialCategory.id)
            .outerjoin(
                ParentCategory,
                and_(
                    ParentCategory.id == MaterialCategory.parent_id,
                    ParentCategory.tenant_id == tenant_id,
                    ParentCategory.deleted_at.is_(None),
                ),
            )
            .where(
                *product_filter,
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.deleted_at.is_(None),
            )
            .distinct()
            .order_by(ParentCategory.name, MaterialCategory.name)
        ).all()
        categories: list[str] = []
        category_groups: dict[str, list[str]] = {}
        for parent_name, category_name in category_rows:
            if category_name not in categories:
                categories.append(category_name)
            group_name = parent_name or category_name
            category_groups.setdefault(group_name, [])
            if category_name not in category_groups[group_name]:
                category_groups[group_name].append(category_name)
        brands = self.db_session.scalars(
            select(MaterialBrand.name)
            .join(MaterialProduct, MaterialProduct.brand_id == MaterialBrand.id)
            .where(
                *product_filter,
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.deleted_at.is_(None),
            )
            .distinct()
            .order_by(MaterialBrand.name)
        ).all()
        tags = self.db_session.scalars(
            select(MaterialTag.name)
            .join(MaterialProductTag, MaterialProductTag.tag_id == MaterialTag.id)
            .join(MaterialProduct, MaterialProduct.id == MaterialProductTag.product_id)
            .where(
                *product_filter,
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.deleted_at.is_(None),
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.deleted_at.is_(None),
            )
            .distinct()
            .order_by(MaterialTag.name)
        ).all()
        return ProductCatalogFilterOptionsResponse(
            categories=categories,
            category_groups=[
                ProductCategoryGroupResponse(name=name, children=children)
                for name, children in category_groups.items()
            ],
            brands=list(brands),
            tags=list(tags),
        )

    def list_available_products(
        self,
        tenant_id: str,
        project_id: str,
        *,
        keyword: str | None = None,
        category_parent_name: str | None = None,
        category_name: str | None = None,
        brand_name: str | None = None,
        tag_name: str | None = None,
    ) -> list[ProductCatalogItemResponse]:
        self._get_project_or_raise(project_id, tenant_id)
        assigned_exists = select(ProjectProduct.id).where(
            ProjectProduct.tenant_id == tenant_id,
            ProjectProduct.project_id == project_id,
            ProjectProduct.product_id == MaterialProduct.id,
            ProjectProduct.deleted_at.is_(None),
        ).exists()
        ParentCategory = aliased(MaterialCategory)
        stmt = (
            select(MaterialProduct, MaterialCategory, MaterialBrand, ParentCategory)
            .join(
                MaterialCategory,
                and_(
                    MaterialCategory.id == MaterialProduct.category_id,
                    MaterialCategory.tenant_id == tenant_id,
                    MaterialCategory.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                MaterialBrand,
                and_(
                    MaterialBrand.id == MaterialProduct.brand_id,
                    MaterialBrand.tenant_id == tenant_id,
                    MaterialBrand.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                ParentCategory,
                and_(
                    ParentCategory.id == MaterialCategory.parent_id,
                    ParentCategory.tenant_id == tenant_id,
                    ParentCategory.deleted_at.is_(None),
                ),
            )
            .where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
                MaterialProduct.status == "active",
                product_not_expired_clause(),
                ~assigned_exists,
            )
        )
        normalized_keyword = _clean(keyword).lower()
        if normalized_keyword:
            pattern = f"%{normalized_keyword}%"
            stmt = stmt.where(
                or_(
                    MaterialProduct.code.ilike(pattern),
                    MaterialProduct.name.ilike(pattern),
                )
            )
        if _clean(category_parent_name):
            stmt = stmt.where(ParentCategory.name == _clean(category_parent_name))
        if _clean(category_name):
            stmt = stmt.where(MaterialCategory.name == _clean(category_name))
        if _clean(brand_name):
            stmt = stmt.where(MaterialBrand.name == _clean(brand_name))
        if _clean(tag_name):
            tag_exists = (
                select(MaterialProductTag.id)
                .join(MaterialTag, MaterialTag.id == MaterialProductTag.tag_id)
                .where(
                    MaterialProductTag.product_id == MaterialProduct.id,
                    MaterialProductTag.tenant_id == tenant_id,
                    MaterialProductTag.deleted_at.is_(None),
                    MaterialTag.tenant_id == tenant_id,
                    MaterialTag.deleted_at.is_(None),
                    MaterialTag.name == _clean(tag_name),
                )
                .exists()
            )
            stmt = stmt.where(tag_exists)
        rows = self.db_session.execute(
            stmt.order_by(MaterialProduct.name)
        ).all()
        return [
            self._to_catalog_item_response(product, category, brand, parent_category)
            for product, category, brand, parent_category in rows
        ]

    def add_project_product(
        self,
        tenant_id: str,
        project_id: str,
        data: ProjectProductAdd,
        subject,
    ) -> ProjectProductResponse:
        return self.add_project_products(tenant_id, project_id, [data], subject)[0]

    def add_project_products(
        self,
        tenant_id: str,
        project_id: str,
        items: list[ProjectProductAdd],
        subject,
    ) -> list[ProjectProductResponse]:
        self._get_project_or_raise(project_id, tenant_id)
        product_ids = [item.product_id for item in items]
        if len(set(product_ids)) != len(product_ids):
            raise ProjectProductExistsError(product_ids[0])
        products = self.db_session.scalars(
            select(MaterialProduct).where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.id.in_(product_ids),
                MaterialProduct.deleted_at.is_(None),
            )
        ).all()
        products_by_id = {product.id: product for product in products}
        for product_id in product_ids:
            product = products_by_id.get(product_id)
            if product is None:
                raise MaterialProductNotFoundError(product_id)
            if is_product_expired(product.valid_until):
                raise ProductExpiredError(product.id, product.name)

        assigned_product_ids = set(
            self.db_session.scalars(
                select(ProjectProduct.product_id).where(
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.project_id == project_id,
                    ProjectProduct.deleted_at.is_(None),
                )
            ).all()
        )
        assigned_codes = set(
            self.db_session.scalars(
                select(ProjectProduct.project_product_code).where(
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.project_id == project_id,
                    ProjectProduct.deleted_at.is_(None),
                    ProjectProduct.project_product_code != "",
                )
            ).all()
        )
        selected_codes: set[str] = set()
        mappings: list[ProjectProduct] = []
        for item in items:
            if item.product_id in assigned_product_ids:
                raise ProjectProductExistsError(item.product_id)
            code = _clean(item.project_product_code)
            if code and (code in assigned_codes or code in selected_codes):
                raise ProjectProductCodeExistsError(code)
            if code:
                selected_codes.add(code)
            mapping = ProjectProduct(
                id=str(uuid4()),
                tenant_id=tenant_id,
                project_id=project_id,
                product_id=item.product_id,
                project_product_code=code,
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
            mappings.append(mapping)
            assigned_product_ids.add(item.product_id)
        self.db_session.add_all(mappings)
        self.db_session.flush()
        for mapping in mappings:
            self._audit.record_event(
                **_make_audit_data(
                    subject,
                    "project_product.create",
                    "project_product",
                    mapping.id,
                ),
            )
        return [
            self._project_product_response_by_id(
                tenant_id,
                mapping.project_id,
                mapping.id,
            )
            for mapping in mappings
        ]

    def update_project_product_code(
        self,
        tenant_id: str,
        project_id: str,
        project_product_id: str,
        project_product_code: str,
        subject,
    ) -> ProjectProductResponse:
        mapping = self.db_session.scalar(
            select(ProjectProduct).where(
                ProjectProduct.id == project_product_id,
                ProjectProduct.tenant_id == tenant_id,
                ProjectProduct.project_id == project_id,
                ProjectProduct.deleted_at.is_(None),
            )
        )
        if mapping is None:
            raise ProjectProductNotFoundError(project_product_id)
        code = _clean(project_product_code)
        if code:
            duplicate = self.db_session.scalar(
                select(ProjectProduct.id).where(
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.project_id == project_id,
                    ProjectProduct.id != project_product_id,
                    ProjectProduct.project_product_code == code,
                    ProjectProduct.deleted_at.is_(None),
                )
            )
            if duplicate is not None:
                raise ProjectProductCodeExistsError(code)
        mapping.project_product_code = code
        mapping.updated_by = subject.identity_user_id
        mapping.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "project_product.update_code",
                "project_product",
                mapping.id,
            ),
        )
        return self._project_product_response_by_id(
            tenant_id,
            mapping.project_id,
            mapping.id,
        )

    def remove_project_product(
        self,
        tenant_id: str,
        project_id: str,
        project_product_id: str,
        subject,
    ) -> None:
        mapping = self.db_session.scalar(
            select(ProjectProduct).where(
                ProjectProduct.id == project_product_id,
                ProjectProduct.tenant_id == tenant_id,
                ProjectProduct.project_id == project_id,
                ProjectProduct.deleted_at.is_(None),
            )
        )
        if mapping is None:
            raise ProjectProductNotFoundError(project_product_id)
        mapping.deleted_at = datetime.now(UTC)
        mapping.updated_by = subject.identity_user_id
        mapping.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "project_product.delete",
                "project_product",
                mapping.id,
            ),
        )

    def _project_product_context_statement(self, tenant_id: str, project_id: str):
        ParentCategory = aliased(MaterialCategory)
        return (
            select(
                ProjectProduct,
                MaterialProduct,
                MaterialCategory,
                MaterialBrand,
                ParentCategory,
            )
            .join(
                MaterialProduct,
                and_(
                    MaterialProduct.id == ProjectProduct.product_id,
                    MaterialProduct.tenant_id == tenant_id,
                    MaterialProduct.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                MaterialCategory,
                and_(
                    MaterialCategory.id == MaterialProduct.category_id,
                    MaterialCategory.tenant_id == tenant_id,
                    MaterialCategory.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                ParentCategory,
                and_(
                    ParentCategory.id == MaterialCategory.parent_id,
                    ParentCategory.tenant_id == tenant_id,
                    ParentCategory.deleted_at.is_(None),
                ),
            )
            .outerjoin(
                MaterialBrand,
                and_(
                    MaterialBrand.id == MaterialProduct.brand_id,
                    MaterialBrand.tenant_id == tenant_id,
                    MaterialBrand.deleted_at.is_(None),
                ),
            )
            .where(
                ProjectProduct.tenant_id == tenant_id,
                ProjectProduct.project_id == project_id,
                ProjectProduct.deleted_at.is_(None),
            )
        )

    def _project_product_response_by_id(
        self,
        tenant_id: str,
        project_id: str,
        project_product_id: str,
    ) -> ProjectProductResponse:
        row = self.db_session.execute(
            self._project_product_context_statement(tenant_id, project_id)
            .where(ProjectProduct.id == project_product_id)
        ).one_or_none()
        if row is None:
            raise ProjectProductNotFoundError(project_product_id)
        return self._to_project_product_response(*row)

    def _to_project_product_response(
        self,
        mapping: ProjectProduct | None,
        product: MaterialProduct,
        category: MaterialCategory | None,
        brand: MaterialBrand | None,
        parent_category: MaterialCategory | None = None,
        *,
        project_id: str | None = None,
        display_fields: dict | None = None,
    ) -> ProjectProductResponse:
        if display_fields is None:
            display_fields = self._project_product_display_fields(
                product.tenant_id, [product.id],
            )[product.id]
        return ProjectProductResponse(
            id=mapping.id if mapping is not None else product.id,
            project_id=mapping.project_id if mapping is not None else (project_id or ""),
            product_id=product.id,
            catalog_code=product.code,
            product_name=product.name,
            category_id=category.id if category else None,
            category_parent_id=parent_category.id if parent_category else None,
            category_parent_name=parent_category.name if parent_category else "",
            category_name=category.name if category else "",
            brand_name=brand.name if brand else "",
            tag_names=display_fields["tag_names"],
            spec=display_fields["spec"],
            unit=display_fields["unit"],
            primary_image_url=self._product_images.url(
                product.tenant_id, product.id, product.primary_image_key,
            ),
            project_product_code=mapping.project_product_code if mapping is not None else "",
            added_at=mapping.created_at if mapping is not None else product.created_at,
        )

    def _project_product_display_fields(
        self, tenant_id: str, product_ids: list[str],
    ) -> dict[str, dict]:
        """批量汇总展示资料；项目关联仍指向产品，不替用户挑选某个 SKU。"""
        fields = {product_id: {"spec": None, "unit": None, "tag_names": []}
                  for product_id in product_ids}
        if not product_ids:
            return fields
        sku_values: dict[str, dict[str, list[str]]] = {}
        rows = self.db_session.execute(
            select(MaterialSku.product_id, MaterialSku.spec, MaterialSku.unit).where(
                MaterialSku.product_id.in_(product_ids),
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialSku.status == "active",
            ).order_by(MaterialSku.code, MaterialSku.id)
        ).all()
        for product_id, spec, unit in rows:
            values = sku_values.setdefault(product_id, {"spec": [], "unit": []})
            for key, raw in (("spec", spec), ("unit", unit)):
                value = _clean(raw)
                if value and value not in values[key]:
                    values[key].append(value)
        for product_id, values in sku_values.items():
            fields[product_id]["spec"] = " / ".join(values["spec"]) or None
            fields[product_id]["unit"] = " / ".join(values["unit"]) or None
        tag_rows = self.db_session.execute(
            select(MaterialProductTag.product_id, MaterialTag.name)
            .join(MaterialTag, MaterialTag.id == MaterialProductTag.tag_id)
            .where(
                MaterialProductTag.product_id.in_(product_ids),
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.deleted_at.is_(None),
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.deleted_at.is_(None),
            ).order_by(MaterialTag.sort_order, MaterialTag.name)
        ).all()
        for product_id, name in tag_rows:
            fields[product_id]["tag_names"].append(name)
        return fields

    def _to_catalog_item_response(
        self,
        product: MaterialProduct,
        category: MaterialCategory,
        brand: MaterialBrand | None,
        parent_category: MaterialCategory | None,
    ) -> ProductCatalogItemResponse:
        return ProductCatalogItemResponse(
            id=product.id,
            code=product.code,
            name=product.name,
            category_parent_name=parent_category.name if parent_category else "",
            category_name=category.name,
            brand_name=brand.name if brand else "",
            tag_names=self._get_tag_names(product.tenant_id, product.id),
        )

    def _get_tag_names(self, tenant_id: str, product_id: str) -> list[str]:
        return list(
            self.db_session.scalars(
                select(MaterialTag.name)
                .join(MaterialProductTag, MaterialProductTag.tag_id == MaterialTag.id)
                .where(
                    MaterialTag.tenant_id == tenant_id,
                    MaterialTag.deleted_at.is_(None),
                    MaterialProductTag.tenant_id == tenant_id,
                    MaterialProductTag.product_id == product_id,
                    MaterialProductTag.deleted_at.is_(None),
                )
                .order_by(MaterialTag.sort_order, MaterialTag.name)
            ).all()
        )
