import logging
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import PurePosixPath
from uuid import uuid4

from sqlalchemy import and_, delete, desc, func, or_, select
from sqlalchemy.orm import Session

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.material.errors import (
    BrandNotFoundError,
    BrandRequiredError,
    CategoryHierarchyError,
    CategoryNotFoundError,
    CodeExistsError,
    InvalidValidityError,
    MaterialInUseError,
    PriceRequiredError,
    ProductImportRowError,
    ProductNotFoundError,
    ProductStateError,
    SkuNotFoundError,
    TagGroupNotFoundError,
    TagNotFoundError,
    ValidityRequiredError,
)
from app.domains.material.image_normalization import guess_image_mime, normalize_product_image
from app.domains.material.image_storage import ProductImageStorage
from app.domains.material.models import (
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
from app.domains.material.product_import import parse_price_text, parse_valid_until_text
from app.domains.material.schemas import (
    BrandCreate,
    BrandResponse,
    BrandUpdate,
    CategoryCreate,
    CategoryPathItem,
    CategoryResponse,
    CategoryTreeResponse,
    CategoryUpdate,
    DetailBrandInfo,
    DetailProductInfo,
    MaterialDetailResponse,
    MaterialSearchItem,
    MaterialSearchResponse,
    ProductBatchCategoryResponse,
    ProductBatchCategoryRowResult,
    ProductBatchCategoryUpdate,
    ProductBatchImageItem,
    ProductBatchImagesResponse,
    ProductBatchImagesUnmatched,
    ProductCreate,
    ProductImportItem,
    ProductImportResponse,
    ProductImportRowResult,
    ProductResponse,
    ProductUpdate,
    SearchBrandInfo,
    SearchCategoryPathItem,
    SearchProductInfo,
    SkuCreate,
    SkuResponse,
    SkuUpdate,
    TagCreate,
    TagGroupCreate,
    TagGroupResponse,
    TagGroupUpdate,
    TagResponse,
    TagUpdate,
)
from app.domains.material.validity import (
    current_business_date,
    is_product_expired,
    product_not_expired_clause,
)
from app.domains.outbox.service import OutboxService

logger = logging.getLogger(__name__)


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


class MaterialService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self.owner_party_id: str | None = None
        self._audit = IdentityAuditService(db_session)
        self._outbox = OutboxService(db_session)
        self._product_images = ProductImageStorage()

    # ------------------------------------------------------------------
    # Category
    # ------------------------------------------------------------------
    def list_categories(self, tenant_id: str) -> list[CategoryResponse]:
        categories = self.db_session.scalars(
            select(MaterialCategory)
            .where(
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.deleted_at.is_(None),
            )
            .order_by(MaterialCategory.sort_order, MaterialCategory.name)
        ).all()
        return [self._to_category_response(cat) for cat in categories]

    def get_category_tree(self, tenant_id: str) -> CategoryTreeResponse:
        all_cats = self.list_categories(tenant_id)
        by_parent: dict[str | None, list[CategoryResponse]] = {}
        for cat in all_cats:
            by_parent.setdefault(cat.parent_id, []).append(cat)
        tree = self._build_category_tree(None, by_parent)
        return CategoryTreeResponse(categories=tree)

    def _build_category_tree(
        self,
        parent_id: str | None,
        by_parent: dict[str | None, list[CategoryResponse]],
    ) -> list[CategoryResponse]:
        children = by_parent.get(parent_id, [])
        result: list[CategoryResponse] = []
        for child in children:
            node = child.model_copy(deep=True)
            node.children = self._build_category_tree(child.id, by_parent)
            result.append(node)
        return result

    def create_category(self, tenant_id: str, data: CategoryCreate, subject) -> CategoryResponse:
        if data.parent_id is not None:
            parent = self._get_category_or_raise(data.parent_id, tenant_id)
            if parent.parent_id is not None:
                raise CategoryHierarchyError("Only two category levels are supported")
        cat = MaterialCategory(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_internal_code(MaterialCategory, tenant_id, "cat"),
            name=data.name,
            parent_id=data.parent_id,
            sort_order=data.sort_order,
            description=data.description,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(cat)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "category.create", "material_category", cat.id),
        )
        return self._to_category_response(cat)

    def update_category(
        self, tenant_id: str, category_id: str, data: CategoryUpdate, subject
    ) -> CategoryResponse:
        cat = self._get_category_or_raise(category_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self._to_category_response(cat)
        if "parent_id" in changes:
            self._validate_category_parent_change(tenant_id, cat, changes["parent_id"])
        for field, value in changes.items():
            setattr(cat, field, value)
        cat.updated_by = subject.identity_user_id
        cat.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "category.update", "material_category", cat.id),
        )
        return self._to_category_response(cat)

    def delete_category(self, tenant_id: str, category_id: str, subject) -> None:
        cat = self._get_category_or_raise(category_id, tenant_id)
        # Check no child categories
        child_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialCategory)
            .where(
                MaterialCategory.parent_id == category_id,
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.deleted_at.is_(None),
            )
        )
        if child_count:
            raise MaterialInUseError("category", category_id, "child categories exist")
        # Check no products referencing this category
        product_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialProduct)
            .where(
                MaterialProduct.category_id == category_id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product_count:
            raise MaterialInUseError("category", category_id, "products reference it")
        cat.deleted_at = datetime.now(UTC)
        cat.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "category.delete", "material_category", cat.id),
        )

    def _get_category_or_raise(self, category_id: str, tenant_id: str) -> MaterialCategory:
        cat = self.db_session.scalar(
            select(MaterialCategory).where(
                MaterialCategory.id == category_id,
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.deleted_at.is_(None),
            )
        )
        if cat is None:
            raise CategoryNotFoundError(category_id)
        return cat

    def _validate_category_parent_change(
        self,
        tenant_id: str,
        category: MaterialCategory,
        parent_id: str | None,
    ) -> None:
        if parent_id == category.id:
            raise CategoryHierarchyError("A category cannot be its own parent")

        child_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialCategory)
            .where(
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.parent_id == category.id,
                MaterialCategory.deleted_at.is_(None),
            )
        )
        if parent_id is not None:
            parent = self._get_category_or_raise(parent_id, tenant_id)
            if parent.parent_id is not None:
                raise CategoryHierarchyError("Only two category levels are supported")
            if child_count:
                raise CategoryHierarchyError(
                    "A category with children cannot become a second-level category"
                )
            return

        product_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialProduct)
            .where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.category_id == category.id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product_count:
            raise CategoryHierarchyError(
                "A category referenced by products cannot become a first-level category"
            )

    def _require_second_level_category(self, category_id: str, tenant_id: str) -> MaterialCategory:
        category = self._get_category_or_raise(category_id, tenant_id)
        if category.parent_id is None:
            raise CategoryHierarchyError("Products must belong to a second-level category")
        return category

    def _to_category_response(self, cat: MaterialCategory) -> CategoryResponse:
        return CategoryResponse(
            id=cat.id,
            code=cat.code,
            name=cat.name,
            parent_id=cat.parent_id,
            sort_order=cat.sort_order or 0,
            description=cat.description,
            created_at=cat.created_at,
            updated_at=cat.updated_at,
        )

    # ------------------------------------------------------------------
    # Custom tag groups and tags
    # ------------------------------------------------------------------
    def list_tag_groups(self, tenant_id: str) -> list[TagGroupResponse]:
        groups = self.db_session.scalars(
            select(MaterialTagGroup)
            .where(
                MaterialTagGroup.tenant_id == tenant_id,
                MaterialTagGroup.deleted_at.is_(None),
            )
            .order_by(MaterialTagGroup.sort_order, MaterialTagGroup.name)
        ).all()
        tags = self.list_tags(tenant_id)
        tags_by_group: dict[str, list[TagResponse]] = {}
        for tag in tags:
            tags_by_group.setdefault(tag.group_id, []).append(tag)
        return [
            self._to_tag_group_response(group, tags=tags_by_group.get(group.id, []))
            for group in groups
        ]

    def create_tag_group(self, tenant_id: str, data: TagGroupCreate, subject) -> TagGroupResponse:
        self._check_code_unique(MaterialTagGroup, tenant_id, data.code, "Tag group")
        group = MaterialTagGroup(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            description=data.description,
            sort_order=data.sort_order,
            status="active",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(group)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "tag_group.create", "material_tag_group", group.id),
        )
        return self._to_tag_group_response(group)

    def update_tag_group(
        self,
        tenant_id: str,
        group_id: str,
        data: TagGroupUpdate,
        subject,
    ) -> TagGroupResponse:
        group = self._get_tag_group_or_raise(group_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        for field, value in changes.items():
            setattr(group, field, value)
        if changes:
            group.updated_by = subject.identity_user_id
            group.version += 1
            self.db_session.flush()
            self._audit.record_event(
                **_make_audit_data(
                    subject,
                    "tag_group.update",
                    "material_tag_group",
                    group.id,
                ),
            )
        tags = self.list_tags(tenant_id, group_id=group.id)
        return self._to_tag_group_response(group, tags=tags)

    def delete_tag_group(self, tenant_id: str, group_id: str, subject) -> None:
        group = self._get_tag_group_or_raise(group_id, tenant_id)
        tag_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialTag)
            .where(
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.group_id == group_id,
                MaterialTag.deleted_at.is_(None),
            )
        )
        if tag_count:
            raise MaterialInUseError("tag group", group_id, "tags belong to it")
        group.deleted_at = datetime.now(UTC)
        group.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "tag_group.delete", "material_tag_group", group.id),
        )

    def list_tags(
        self,
        tenant_id: str,
        group_id: str | None = None,
        status: str | None = None,
    ) -> list[TagResponse]:
        stmt = select(MaterialTag).where(
            MaterialTag.tenant_id == tenant_id,
            MaterialTag.deleted_at.is_(None),
        )
        if group_id is not None:
            stmt = stmt.where(MaterialTag.group_id == group_id)
        if status is not None:
            stmt = stmt.where(MaterialTag.status == status)
        tags = self.db_session.scalars(
            stmt.order_by(MaterialTag.sort_order, MaterialTag.name)
        ).all()
        return [self._to_tag_response(tag) for tag in tags]

    def create_tag(self, tenant_id: str, data: TagCreate, subject) -> TagResponse:
        self._get_tag_group_or_raise(data.group_id, tenant_id)
        tag = MaterialTag(
            id=str(uuid4()),
            tenant_id=tenant_id,
            group_id=data.group_id,
            code=self._generate_internal_code(MaterialTag, tenant_id, "tag"),
            name=data.name,
            description=data.description,
            sort_order=data.sort_order,
            status="active",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(tag)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "tag.create", "material_tag", tag.id),
        )
        return self._to_tag_response(tag)

    def update_tag(self, tenant_id: str, tag_id: str, data: TagUpdate, subject) -> TagResponse:
        tag = self._get_tag_or_raise(tag_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if "group_id" in changes:
            self._get_tag_group_or_raise(changes["group_id"], tenant_id)
        for field, value in changes.items():
            setattr(tag, field, value)
        if changes:
            tag.updated_by = subject.identity_user_id
            tag.version += 1
            self.db_session.flush()
            self._audit.record_event(
                **_make_audit_data(subject, "tag.update", "material_tag", tag.id),
            )
        return self._to_tag_response(tag)

    def delete_tag(self, tenant_id: str, tag_id: str, subject) -> None:
        tag = self._get_tag_or_raise(tag_id, tenant_id)
        product_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialProductTag)
            .where(
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.tag_id == tag_id,
                MaterialProductTag.deleted_at.is_(None),
            )
        )
        if product_count:
            raise MaterialInUseError("tag", tag_id, "products reference it")
        tag.deleted_at = datetime.now(UTC)
        tag.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "tag.delete", "material_tag", tag.id),
        )

    def _get_tag_group_or_raise(self, group_id: str, tenant_id: str) -> MaterialTagGroup:
        group = self.db_session.scalar(
            select(MaterialTagGroup).where(
                MaterialTagGroup.id == group_id,
                MaterialTagGroup.tenant_id == tenant_id,
                MaterialTagGroup.deleted_at.is_(None),
            )
        )
        if group is None:
            raise TagGroupNotFoundError(group_id)
        return group

    def _get_tag_or_raise(self, tag_id: str, tenant_id: str) -> MaterialTag:
        tag = self.db_session.scalar(
            select(MaterialTag).where(
                MaterialTag.id == tag_id,
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.deleted_at.is_(None),
            )
        )
        if tag is None:
            raise TagNotFoundError(tag_id)
        return tag

    def _to_tag_response(self, tag: MaterialTag) -> TagResponse:
        return TagResponse.model_validate(tag)

    def _to_tag_group_response(
        self,
        group: MaterialTagGroup,
        tags: list[TagResponse] | None = None,
    ) -> TagGroupResponse:
        return TagGroupResponse(
            id=group.id,
            code=group.code,
            name=group.name,
            description=group.description,
            sort_order=group.sort_order or 0,
            status=group.status,
            tags=tags or [],
            created_at=group.created_at,
            updated_at=group.updated_at,
        )

    # ------------------------------------------------------------------
    # Brand
    # ------------------------------------------------------------------
    def list_brands(
        self,
        tenant_id: str,
        brand_party_id: str | None = None,
    ) -> list[BrandResponse]:
        brand_stmt = select(MaterialBrand).where(
            MaterialBrand.tenant_id == tenant_id,
            MaterialBrand.deleted_at.is_(None),
        )
        party_id = self._catalog_party_id(brand_party_id)
        if party_id:
            brand_stmt = brand_stmt.where(MaterialBrand.brand_party_id == party_id)
        brands = self.db_session.scalars(brand_stmt.order_by(MaterialBrand.name)).all()
        return [self._to_brand_response(b) for b in brands]

    def create_brand(self, tenant_id: str, data: BrandCreate, subject) -> BrandResponse:
        brand = MaterialBrand(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_internal_code(
                MaterialBrand,
                tenant_id,
                "brand",
                random_length=10,
                uppercase=True,
            ),
            name=data.name,
            country=data.country,
            description=data.description,
            status="active",
            brand_party_id=self.owner_party_id,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(brand)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "brand.create", "material_brand", brand.id),
        )
        return self._to_brand_response(brand)

    def update_brand(
        self, tenant_id: str, brand_id: str, data: BrandUpdate, subject
    ) -> BrandResponse:
        brand = self._get_brand_or_raise(brand_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self._to_brand_response(brand)
        for field, value in changes.items():
            setattr(brand, field, value)
        brand.updated_by = subject.identity_user_id
        brand.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "brand.update", "material_brand", brand.id),
        )
        return self._to_brand_response(brand)

    def delete_brand(self, tenant_id: str, brand_id: str, subject) -> None:
        brand = self._get_brand_or_raise(brand_id, tenant_id)
        # Check no products referencing this brand
        product_count = self.db_session.scalar(
            select(func.count())
            .select_from(MaterialProduct)
            .where(
                MaterialProduct.brand_id == brand_id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product_count:
            raise MaterialInUseError("brand", brand_id, "products reference it")
        brand.deleted_at = datetime.now(UTC)
        brand.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "brand.delete", "material_brand", brand.id),
        )

    def _catalog_party_id(self, requested_party_id: str | None) -> str | None:
        # 供应商账号始终只看自己的目录，不能靠查询参数改看其他供应商。
        return self.owner_party_id or requested_party_id

    def _get_brand_or_raise(self, brand_id: str, tenant_id: str) -> MaterialBrand:
        brand = self.db_session.scalar(
            select(MaterialBrand).where(
                MaterialBrand.id == brand_id,
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.deleted_at.is_(None),
            )
        )
        if brand is None:
            raise BrandNotFoundError(brand_id)
        owner_party_id = self.owner_party_id
        if owner_party_id and brand.brand_party_id != owner_party_id:
            raise BrandNotFoundError(brand_id)
        return brand

    def _to_brand_response(self, brand: MaterialBrand) -> BrandResponse:
        return BrandResponse(
            id=brand.id,
            code=brand.code,
            name=brand.name,
            country=brand.country,
            description=brand.description,
            status=brand.status,
            created_at=brand.created_at,
            updated_at=brand.updated_at,
        )

    # ------------------------------------------------------------------
    # Product
    # ------------------------------------------------------------------
    def list_products(
        self,
        tenant_id: str,
        category_id: str | None = None,
        brand_id: str | None = None,
        status: str | None = None,
        keyword: str | None = None,
        tag_id: str | None = None,
        brand_party_id: str | None = None,
        approval_status: str | None = None,
        import_batch_id: str | None = None,
    ) -> list[ProductResponse]:
        stmt = select(MaterialProduct).where(
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.deleted_at.is_(None),
        )
        if approval_status is not None:
            stmt = stmt.where(MaterialProduct.approval_status == approval_status)
        if import_batch_id is not None:
            stmt = stmt.where(MaterialProduct.import_batch_id == import_batch_id)
        if tag_id is not None:
            stmt = stmt.join(
                MaterialProductTag,
                MaterialProductTag.product_id == MaterialProduct.id,
            ).where(
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.tag_id == tag_id,
                MaterialProductTag.deleted_at.is_(None),
            )
        if category_id is not None:
            stmt = stmt.where(MaterialProduct.category_id == category_id)
        if brand_id is not None:
            stmt = stmt.where(MaterialProduct.brand_id == brand_id)
        if status is not None:
            if status == "expired":
                stmt = stmt.where(
                    MaterialProduct.valid_until.is_not(None),
                    MaterialProduct.valid_until < current_business_date(),
                )
            else:
                stmt = stmt.where(MaterialProduct.status == status)
        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    MaterialProduct.code.ilike(pattern),
                    MaterialProduct.name.ilike(pattern),
                    MaterialProduct.model.ilike(pattern),
                )
            )
        party_id = self._catalog_party_id(brand_party_id)
        if party_id:
            stmt = stmt.join(
                MaterialBrand,
                MaterialProduct.brand_id == MaterialBrand.id,
            ).where(
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.brand_party_id == party_id,
                MaterialBrand.deleted_at.is_(None),
            )
        stmt = stmt.order_by(MaterialProduct.created_at.desc(), MaterialProduct.id)
        products = self.db_session.scalars(stmt).all()
        product_ids = [product.id for product in products]
        prices = self._get_current_product_prices(tenant_id, product_ids)
        specs = self._get_product_specs(tenant_id, product_ids)
        return [
            self._to_product_response(
                product,
                prices.get(product.id),
                specs=specs.get(product.id),
                specs_loaded=True,
            )
            for product in products
        ]

    def create_product(self, tenant_id: str, data: ProductCreate, subject) -> ProductResponse:
        return self._to_product_response(
            self._create_product_record(tenant_id, data, subject)
        )

    def _create_product_record(
        self,
        tenant_id: str,
        data: ProductCreate,
        subject,
    ) -> MaterialProduct:
        """插入产品 + 初始 SKU 记录,返回 ORM 对象。"""
        cat = self._require_second_level_category(data.category_id, tenant_id)
        if self.owner_party_id:
            if data.brand_id is None:
                raise BrandRequiredError()
            if data.price is None:
                raise PriceRequiredError()
            if data.valid_until is None:
                raise ValidityRequiredError()
        if data.valid_until is not None and data.valid_until < current_business_date():
            raise InvalidValidityError()
        brand = (
            self._get_brand_or_raise(data.brand_id, tenant_id)
            if data.brand_id is not None
            else None
        )
        self._validate_tag_ids(tenant_id, data.tag_ids)
        product = MaterialProduct(
            # 新产品一律先存草稿，按批次提交审核通过后才上架
            approval_status="draft",
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_internal_code(
                MaterialProduct,
                tenant_id,
                "prod",
                random_length=10,
                uppercase=True,
            ),
            name=data.name,
            model=(data.model or "").strip() or None,
            category_id=cat.id,
            brand_id=brand.id if brand is not None else None,
            description=data.description,
            is_delivery_standard=data.is_delivery_standard,
            is_centralized=data.is_centralized,
            remark=data.remark,
            valid_until=data.valid_until,
            status="discontinued",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(product)
        self.db_session.flush()
        # 新产品必然没有既有标签关联,tag_ids 为空时无需先删再插
        if data.tag_ids:
            self._set_product_tags(
                tenant_id, product.id, data.tag_ids, subject.identity_user_id
            )
        initial_sku = self._insert_sku(
            tenant_id,
            SkuCreate(
                name=data.initial_sku.name or data.name,
                product_id=product.id,
                spec=data.initial_sku.spec,
                unit=data.initial_sku.unit,
            ),
            subject,
        )
        if data.price is not None:
            self._create_initial_price_list(
                tenant_id=tenant_id,
                product_name=data.name,
                sku_id=initial_sku.id,
                unit_price=data.price,
                effective_to=data.valid_until,
                subject=subject,
            )
        self._audit.record_event(
            **_make_audit_data(subject, "product.create", "material_product", product.id),
        )
        return product

    # ------------------------------------------------------------------
    # Product import (p1-ext-01)
    # ------------------------------------------------------------------
    def import_products(
        self,
        tenant_id: str,
        items: list[ProductImportItem],
        subject,
        *,
        source_filename: str | None = None,
    ) -> ProductImportResponse:
        """逐行创建产品,行级失败互不影响并回执原始 Excel 行号。"""
        results: list[ProductImportRowResult] = []
        created = 0
        created_products: list[MaterialProduct] = []
        # 批量导入内的租户级品牌缓存:相同品牌名只按名查询/创建一次。
        # 新建品牌的 id 需等该行 savepoint 提交成功后再写入缓存,
        # 避免行回滚后缓存指向未落库的品牌。
        brand_cache: dict[str, str] = {}
        for item in items:
            new_brands: dict[str, str] = {}
            try:
                with self.db_session.begin_nested():
                    product = self._create_imported_product(
                        tenant_id,
                        item,
                        subject,
                        brand_cache=brand_cache,
                        new_brands=new_brands,
                    )
                brand_cache.update(new_brands)
                created_products.append(product)
                results.append(
                    ProductImportRowResult(
                        row_no=item.row_no,
                        status="created",
                        product_id=product.id,
                        code=product.code,
                    )
                )
                created += 1
            except (
                CategoryHierarchyError,
                CategoryNotFoundError,
                BrandNotFoundError,
                ProductImportRowError,
                TagNotFoundError,
            ) as error:
                results.append(
                    ProductImportRowResult(
                        row_no=item.row_no,
                        status="failed",
                        error=str(error),
                    )
                )
            except Exception as error:
                # 行级隔离:单行异常(如并发唯一约束冲突)不拖垮整批导入
                logger.exception(
                    "产品导入行失败 row_no=%s tenant=%s", item.row_no, tenant_id
                )
                results.append(
                    ProductImportRowResult(
                        row_no=item.row_no,
                        status="failed",
                        error=f"导入失败:{str(error)[:180]}",
                    )
                )
        import_batch = None
        if created_products:
            # 至少 1 行成功才建只读导入来源批次，0 行成功不留空批次
            from app.domains.material.approval import MaterialApprovalService

            import_batch = MaterialApprovalService(
                self.db_session, self.owner_party_id
            ).create_import_batch(
                tenant_id,
                source_filename=source_filename,
                imported_count=len(created_products),
                actor_id=subject.identity_user_id,
            )
            for product in created_products:
                product.import_batch_id = import_batch.id
            self.db_session.flush()
        return ProductImportResponse(
            total=len(items),
            created=created,
            failed=len(items) - created,
            results=results,
            import_batch_id=import_batch.id if import_batch else None,
            import_batch_no=import_batch.batch_no if import_batch else None,
        )

    def _create_imported_product(
        self,
        tenant_id: str,
        item: ProductImportItem,
        subject,
        *,
        brand_cache: dict[str, str],
        new_brands: dict[str, str],
    ) -> MaterialProduct:
        # 行级字段校验:任何一行字段非法只影响该行,不导致整单 422
        name = item.name.strip()
        if not name:
            raise ProductImportRowError("缺少产品名称")
        if len(name) > 128:
            raise ProductImportRowError("产品名称超过 128 字符")
        model = (item.model or "").strip() or None
        if model is not None and len(model) > 128:
            raise ProductImportRowError("型号超过 128 字符")
        sku_name = (item.sku_name or "").strip() or name
        if len(sku_name) > 128:
            raise ProductImportRowError("SKU 名称超过 128 字符")
        brand_name = (item.brand_name or "").strip()
        if len(brand_name) > 128:
            raise ProductImportRowError("品牌名称超过 128 字符")
        spec = (item.spec or "").strip() or None
        if spec is not None and len(spec) > 128:
            raise ProductImportRowError("型号规格超过 128 字符")
        unit = item.unit.strip()
        if not unit:
            raise ProductImportRowError("缺少单位")
        if len(unit) > 16:
            raise ProductImportRowError("单位超过 16 字符")
        if item.usage and len(item.usage.strip()) > 256:
            raise ProductImportRowError("使用部位超过 256 字符")
        remark = (item.remark or "").strip() or None
        if remark is not None and len(remark) > 500:
            raise ProductImportRowError("备注超过 500 字符")
        parsed_price, price_error = parse_price_text(item.price)
        if price_error:
            raise ProductImportRowError(price_error)
        parsed_valid_until, validity_error = parse_valid_until_text(item.valid_until)
        if validity_error:
            raise ProductImportRowError(validity_error)
        if parsed_valid_until is not None and parsed_valid_until < current_business_date():
            raise ProductImportRowError("有效期不能早于今天")
        owner_party_id = self.owner_party_id
        if owner_party_id and not brand_name:
            raise ProductImportRowError("缺少品牌")
        if owner_party_id and parsed_price is None:
            raise ProductImportRowError("缺少价格")
        if owner_party_id and parsed_valid_until is None:
            raise ProductImportRowError("缺少有效期")
        brand_id = None
        if brand_name:
            brand_key = brand_name.lower()
            brand_id = brand_cache.get(brand_key)
            if brand_id is None:
                brand_lookup = select(MaterialBrand.id).where(
                    MaterialBrand.tenant_id == tenant_id,
                    MaterialBrand.deleted_at.is_(None),
                    func.lower(MaterialBrand.name) == brand_key,
                )
                if owner_party_id:
                    brand_lookup = brand_lookup.where(
                        MaterialBrand.brand_party_id == owner_party_id
                    )
                brand_id = self.db_session.scalar(brand_lookup)
                if brand_id is not None:
                    brand_cache[brand_key] = brand_id
                else:
                    brand_id = self.create_brand(
                        tenant_id, BrandCreate(name=brand_name), subject
                    ).id
                    new_brands[brand_key] = brand_id
        # 导入的产品类目保持为空,后续在产品列表中批量维护;
        # 直接插库而不走 _create_product_record,避免强制的二级类目校验。
        product = MaterialProduct(
            # 导入产品先存草稿，归入导入来源批次后按批次提交审核
            approval_status="draft",
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_internal_code(
                MaterialProduct,
                tenant_id,
                "prod",
                random_length=10,
                uppercase=True,
            ),
            name=name,
            model=model,
            category_id=None,
            brand_id=brand_id,
            description=self._compose_import_description(item),
            is_delivery_standard=item.is_delivery_standard,
            is_centralized=item.is_centralized,
            remark=remark,
            valid_until=parsed_valid_until,
            status="discontinued",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(product)
        self.db_session.flush()
        sku = self._insert_sku(
            tenant_id,
            SkuCreate(
                name=sku_name,
                product_id=product.id,
                spec=spec,
                unit=unit,
            ),
            subject,
        )
        if parsed_price is not None:
            self._create_initial_price_list(
                tenant_id=tenant_id,
                product_name=name,
                sku_id=sku.id,
                unit_price=parsed_price,
                effective_to=parsed_valid_until,
                subject=subject,
            )
        if item.temp_image_key:
            try:
                final_key = self._product_images.commit_temp_image(
                    tenant_id, product.id, item.temp_image_key
                )
                product.primary_image_key = final_key
                self.db_session.flush()
            except Exception as error:
                logger.warning(
                    "导入产品图片关联失败 product_id=%s temp_key=%s: %s",
                    product.id,
                    item.temp_image_key,
                    error,
                )
        self._audit.record_event(
            **_make_audit_data(subject, "product.create", "material_product", product.id),
        )
        return product

    @staticmethod
    def _compose_import_description(item: ProductImportItem) -> str | None:
        # 交付标准/集采/备注已升级为结构化列,描述只保留使用部位
        usage = (item.usage or "").strip()
        return f"使用部位:{usage}" if usage else None

    def _create_initial_price_list(
        self,
        *,
        tenant_id: str,
        product_name: str,
        sku_id: str,
        unit_price: Decimal,
        effective_to: date | None = None,
        subject,
    ) -> None:
        price_list = MaterialPriceList(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_internal_code(
                MaterialPriceList,
                tenant_id,
                "price",
                random_length=10,
                uppercase=True,
            ),
            name=f"{product_name[:116]}初始价格",
            effective_from=current_business_date(),
            effective_to=effective_to,
            status="published",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(price_list)
        self.db_session.flush()
        self.db_session.add(
            MaterialPriceListItem(
                id=str(uuid4()),
                tenant_id=tenant_id,
                price_list_id=price_list.id,
                sku_id=sku_id,
                unit_price=unit_price,
                currency="CNY",
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
        )
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "price_list.create", "material_price_list", price_list.id),
        )
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_list_item.create",
                "material_price_list_item",
                sku_id,
            ),
        )

    def _sync_initial_price_list_validity(
        self,
        tenant_id: str,
        product_id: str,
        valid_until: date | None,
        actor_id: str | None,
    ) -> None:
        """产品有效期调整时，同步更新该产品自动生成的初始价目表截止日期。"""
        price_lists = self.db_session.scalars(
            select(MaterialPriceList)
            .join(
                MaterialPriceListItem,
                MaterialPriceListItem.price_list_id == MaterialPriceList.id,
            )
            .join(MaterialSku, MaterialPriceListItem.sku_id == MaterialSku.id)
            .where(
                MaterialSku.product_id == product_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialPriceListItem.tenant_id == tenant_id,
                MaterialPriceListItem.deleted_at.is_(None),
                MaterialPriceList.tenant_id == tenant_id,
                MaterialPriceList.deleted_at.is_(None),
                MaterialPriceList.name.like("%初始价格"),
            )
            .distinct()
        ).all()
        for price_list in price_lists:
            price_list.effective_to = valid_until
            if actor_id:
                price_list.updated_by = actor_id
        if price_lists:
            self.db_session.flush()

    def _upsert_initial_product_price(
        self,
        tenant_id: str,
        product: MaterialProduct,
        new_price: Decimal | None,
        subject,
    ) -> None:
        """更新、补充或清空该产品自动生成的初始价目表价格。"""
        actor_id = subject.identity_user_id
        rows = self.db_session.execute(
            select(MaterialPriceList, MaterialPriceListItem)
            .join(
                MaterialPriceListItem,
                MaterialPriceListItem.price_list_id == MaterialPriceList.id,
            )
            .join(MaterialSku, MaterialPriceListItem.sku_id == MaterialSku.id)
            .where(
                MaterialSku.product_id == product.id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialPriceListItem.tenant_id == tenant_id,
                MaterialPriceListItem.deleted_at.is_(None),
                MaterialPriceList.tenant_id == tenant_id,
                MaterialPriceList.deleted_at.is_(None),
                MaterialPriceList.name.like("%初始价格"),
            )
            .order_by(desc(MaterialPriceList.effective_from), desc(MaterialPriceList.created_at))
        ).all()

        if new_price is None:
            now = datetime.now(UTC)
            seen_lists: set[str] = set()
            for price_list, item in rows:
                item.deleted_at = now
                item.updated_by = actor_id
                if price_list.id not in seen_lists:
                    seen_lists.add(price_list.id)
                    price_list.deleted_at = now
                    price_list.updated_by = actor_id
            if rows:
                self.db_session.flush()
            return

        if rows:
            today = current_business_date()
            price_list, item = rows[0]
            item.unit_price = new_price
            item.updated_by = actor_id
            price_list.status = "published"
            if price_list.effective_from > today:
                price_list.effective_from = today
            price_list.effective_to = product.valid_until
            price_list.updated_by = actor_id
            self.db_session.flush()
            return

        first_sku = self.db_session.scalar(
            select(MaterialSku)
            .where(
                MaterialSku.product_id == product.id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialSku.status == "active",
            )
            .order_by(MaterialSku.created_at, MaterialSku.id)
        )
        if first_sku is not None:
            self._create_initial_price_list(
                tenant_id=tenant_id,
                product_name=product.name,
                sku_id=first_sku.id,
                unit_price=new_price,
                effective_to=product.valid_until,
                subject=subject,
            )

    def update_product(
        self, tenant_id: str, product_id: str, data: ProductUpdate, subject
    ) -> ProductResponse:
        product = self.get_writable_product(product_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self._to_product_response(product)
        if changes.get("status") == "active":
            if product.approval_status != "approved":
                raise ProductStateError(
                    "PRODUCT_NOT_APPROVED", "产品尚未审核通过，请按批次提交审核后再上架"
                )
            if is_product_expired(changes.get("valid_until", product.valid_until)):
                raise ProductStateError(
                    "PRODUCT_EXPIRED_CANNOT_LIST", "产品已过有效期，请先更新有效期再上架"
                )
        elif "status" in changes and changes["status"] is None:
            changes.pop("status")
        tag_ids = changes.pop("tag_ids", None)
        has_price = "price" in changes
        new_price = changes.pop("price", None)
        if has_price and new_price is None and self.owner_party_id:
            raise PriceRequiredError()
        # Validate cross-references
        if "category_id" in changes and changes["category_id"] is not None:
            self._require_second_level_category(changes["category_id"], tenant_id)
        if "brand_id" in changes and changes["brand_id"] is None and self.owner_party_id:
            raise BrandRequiredError()
        if "brand_id" in changes and changes["brand_id"] is not None:
            self._get_brand_or_raise(changes["brand_id"], tenant_id)
        if tag_ids is not None:
            self._validate_tag_ids(tenant_id, tag_ids)
        if "model" in changes:
            changes["model"] = (changes["model"] or "").strip() or None
        validity_changed = False
        if "valid_until" in changes:
            new_valid_until = changes["valid_until"]
            if self.owner_party_id and new_valid_until is None:
                raise ValidityRequiredError()
            if (
                new_valid_until is not None
                and new_valid_until != product.valid_until
                and new_valid_until < current_business_date()
            ):
                raise InvalidValidityError()
            validity_changed = new_valid_until != product.valid_until
        for field, value in changes.items():
            setattr(product, field, value)
        if tag_ids is not None:
            self._set_product_tags(tenant_id, product.id, tag_ids, subject.identity_user_id)
        if validity_changed:
            self._sync_initial_price_list_validity(
                tenant_id, product.id, product.valid_until, subject.identity_user_id
            )
        if has_price:
            self._upsert_initial_product_price(tenant_id, product, new_price, subject)
        product.updated_by = subject.identity_user_id
        product.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "product.update", "material_product", product.id),
        )
        return self._to_product_response(product)

    def batch_update_product_category(
        self,
        tenant_id: str,
        data: ProductBatchCategoryUpdate,
        subject,
    ) -> ProductBatchCategoryResponse:
        """批量维护产品类目;类目整体校验一次,产品逐行隔离失败。"""
        category = self._require_second_level_category(data.category_id, tenant_id)
        product_ids = list(dict.fromkeys(data.product_ids))
        # 一次查询取回全部候选产品,避免逐行 SELECT;缺失的 id 记为行级失败
        products_by_id = {
            product.id: product
            for product in self.db_session.scalars(
                select(MaterialProduct).where(
                    MaterialProduct.id.in_(product_ids),
                    MaterialProduct.tenant_id == tenant_id,
                    MaterialProduct.deleted_at.is_(None),
                )
            ).all()
        }
        results: list[ProductBatchCategoryRowResult] = []
        updated = 0
        for product_id in product_ids:
            product = products_by_id.get(product_id)
            if product is None or not self._product_visible(product):
                results.append(
                    ProductBatchCategoryRowResult(
                        product_id=product_id,
                        status="failed",
                        error=str(ProductNotFoundError(product_id)),
                    )
                )
                continue
            try:
                self._assert_product_writable(product)
            except ProductStateError as error:
                results.append(
                    ProductBatchCategoryRowResult(
                        product_id=product_id,
                        status="failed",
                        error=str(error),
                        error_code=error.code,
                    )
                )
                continue
            try:
                with self.db_session.begin_nested():
                    product.category_id = category.id
                    product.updated_by = subject.identity_user_id
                    product.version += 1
                    self.db_session.flush()
                    self._audit.record_event(
                        **_make_audit_data(
                            subject, "product.update", "material_product", product.id
                        ),
                    )
                results.append(
                    ProductBatchCategoryRowResult(
                        product_id=product.id,
                        status="updated",
                    )
                )
                updated += 1
            except Exception as error:
                logger.exception(
                    "批量设置类目行失败 product_id=%s tenant=%s",
                    product_id,
                    tenant_id,
                )
                results.append(
                    ProductBatchCategoryRowResult(
                        product_id=product_id,
                        status="failed",
                        error=f"更新失败:{str(error)[:180]}",
                    )
                )
        return ProductBatchCategoryResponse(
            total=len(product_ids),
            updated=updated,
            failed=len(product_ids) - updated,
            results=results,
        )

    def batch_upload_product_images(
        self,
        tenant_id: str,
        images: list[tuple[str, bytes]],
        subject,
    ) -> ProductBatchImagesResponse:
        """根据图片文件名批量匹配产品并更新主图。

        匹配优先级：
        1. 产品名称（忽略大小写及标点空格）
        2. 产品型号（忽略大小写及标点空格）
        3. 产品系统编号（忽略大小写及标点空格）
        """
        products = list(
            self.db_session.scalars(
                select(MaterialProduct).where(
                    MaterialProduct.tenant_id == tenant_id,
                    MaterialProduct.deleted_at.is_(None),
                )
            )
        )
        if self.owner_party_id:
            products = [p for p in products if self._product_visible(p)]

        by_name: dict[str, list[MaterialProduct]] = {}
        by_model: dict[str, list[MaterialProduct]] = {}
        by_code: dict[str, list[MaterialProduct]] = {}

        for p in products:
            if p.name:
                norm_name = re.sub(r"[\s\.\-_/]", "", p.name).lower()
                if norm_name:
                    by_name.setdefault(norm_name, []).append(p)
            if p.model:
                norm_model = re.sub(r"[\s\.\-_/]", "", p.model).lower()
                if norm_model:
                    by_model.setdefault(norm_model, []).append(p)
            if p.code:
                norm_code = re.sub(r"[\s\.\-_/]", "", p.code).lower()
                if norm_code:
                    by_code.setdefault(norm_code, []).append(p)

        matched_items: list[ProductBatchImageItem] = []
        unmatched_items: list[ProductBatchImagesUnmatched] = []

        for filename, data in images:
            stem = PurePosixPath(filename).stem.strip()
            norm_stem = re.sub(r"[\s\.\-_/]", "", stem).lower()
            if not norm_stem:
                unmatched_items.append(
                    ProductBatchImagesUnmatched(filename=filename, reason="图片文件名无效")
                )
                continue

            targets: list[MaterialProduct] = (
                by_name.get(norm_stem)
                or by_model.get(norm_stem)
                or by_code.get(norm_stem)
                or []
            )

            if not targets:
                unmatched_items.append(
                    ProductBatchImagesUnmatched(
                        filename=filename,
                        reason="未找到匹配的产品（支持按产品名称、型号或产品编号命名）",
                    )
                )
                continue

            for target_product in targets:
                try:
                    self._assert_product_writable(target_product)
                except ProductStateError as error:
                    matched_items.append(
                        ProductBatchImageItem(
                            filename=filename,
                            product_id=target_product.id,
                            product_name=target_product.name,
                            product_code=target_product.code,
                            status="failed",
                            error=str(error),
                            error_code=error.code,
                        )
                    )
                    continue
                try:
                    mime = guess_image_mime(filename)
                    png_bytes, _, _ = normalize_product_image(data, mime)
                    key, _ = self._product_images.save(
                        tenant_id, target_product.id, png_bytes
                    )
                    target_product.primary_image_key = key
                    target_product.updated_by = subject.identity_user_id
                    target_product.version += 1
                    self.db_session.flush()
                    self._audit.record_event(
                        **_make_audit_data(
                            subject,
                            "product.update_image",
                            "material_product",
                            target_product.id,
                        ),
                    )
                    matched_items.append(
                        ProductBatchImageItem(
                            filename=filename,
                            product_id=target_product.id,
                            product_name=target_product.name,
                            product_code=target_product.code,
                            status="updated",
                        )
                    )
                except Exception as error:
                    matched_items.append(
                        ProductBatchImageItem(
                            filename=filename,
                            product_id=target_product.id,
                            product_name=target_product.name,
                            product_code=target_product.code,
                            status="failed",
                            error=str(error),
                        )
                    )

        updated_count = len([m for m in matched_items if m.status == "updated"])
        return ProductBatchImagesResponse(
            total_images=len(images),
            matched_count=updated_count,
            unmatched_count=len(unmatched_items),
            matched=matched_items,
            unmatched=unmatched_items,
        )

    def delete_product(self, tenant_id: str, product_id: str, subject) -> None:
        product = self.get_writable_product(product_id, tenant_id)
        # A product is created together with an initial SKU, and the admin UI
        # does not expose a separate SKU deletion flow.  Keep the deletion
        # soft and cascade it to every live SKU so the product can be removed
        # without breaking historical price/quantity references.
        live_skus = self.db_session.scalars(
            select(MaterialSku).where(
                MaterialSku.product_id == product_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
            )
        ).all()
        deleted_at = datetime.now(UTC)
        for sku in live_skus:
            sku.deleted_at = deleted_at
            sku.updated_by = subject.identity_user_id
            self._audit.record_event(
                **_make_audit_data(subject, "sku.delete", "material_sku", sku.id),
            )
        self.db_session.execute(
            delete(MaterialProductTag).where(
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.product_id == product_id,
            )
        )
        product.deleted_at = deleted_at
        product.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "product.delete", "material_product", product.id),
        )

    def set_product_image(
        self, tenant_id: str, product_id: str, content: bytes,
        content_type: str | None, subject,
    ) -> ProductResponse:
        product = self.get_writable_product(product_id, tenant_id)
        png, _width, _height = normalize_product_image(content, content_type)
        key, image_url = self._product_images.save(tenant_id, product.id, png)
        product.primary_image_key = key
        product.updated_by = subject.identity_user_id
        product.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "product.update_image", "material_product", product.id),
        )
        return self._to_product_response(product, image_url=image_url)

    def _get_product_or_raise(self, product_id: str, tenant_id: str) -> MaterialProduct:
        product = self.db_session.scalar(
            select(MaterialProduct).where(
                MaterialProduct.id == product_id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product is None or not self._product_visible(product):
            raise ProductNotFoundError(product_id)
        return product

    def get_writable_product(self, product_id: str, tenant_id: str) -> MaterialProduct:
        """读取并校验产品当前审核状态允许本主体写入（编辑、改图、改 SKU、删除）。"""
        product = self._get_product_or_raise(product_id, tenant_id)
        self._assert_product_writable(product)
        return product

    def _assert_product_writable(self, product: MaterialProduct) -> None:
        if product.approval_status == "pending":
            raise ProductStateError(
                "PRODUCT_UNDER_REVIEW", "产品正在审核中，撤回或审核结束前不能修改或删除"
            )
        if product.approval_status == "approved" and self.owner_party_id:
            raise ProductStateError(
                "PRODUCT_APPROVED_SUPPLIER_READONLY",
                "已审核通过的产品供应商不能修改或删除，请联系运营方维护",
            )

    def _product_visible(self, product: MaterialProduct) -> bool:
        owner_party_id = self.owner_party_id
        if not owner_party_id:
            return True
        if not product.brand_id:
            return False
        brand = self.db_session.get(MaterialBrand, product.brand_id)
        return (
            brand is not None
            and brand.deleted_at is None
            and brand.tenant_id == product.tenant_id
            and brand.brand_party_id == owner_party_id
        )

    def _to_product_response(
        self,
        product: MaterialProduct,
        price: str | None = None,
        *,
        image_url: str | None = None,
        specs: str | None = None,
        specs_loaded: bool = False,
    ) -> ProductResponse:
        resolved_specs = (
            specs
            if specs_loaded
            else self._get_product_specs(product.tenant_id, [product.id]).get(product.id)
        )
        return ProductResponse(
            id=product.id,
            code=product.code,
            name=product.name,
            model=product.model,
            category_id=product.category_id,
            brand_id=product.brand_id,
            description=product.description,
            is_delivery_standard=product.is_delivery_standard,
            is_centralized=product.is_centralized,
            remark=product.remark,
            image_url=image_url or self._product_images.url(
                product.tenant_id, product.id, product.primary_image_key,
            ),
            status=product.status,
            tags=self._get_product_tags(product.tenant_id, product.id),
            price=price if price is not None else self._get_current_product_prices(
                product.tenant_id,
                [product.id],
            ).get(product.id),
            specs=resolved_specs,
            valid_until=product.valid_until,
            is_expired=is_product_expired(product.valid_until),
            approval_status=product.approval_status,
            import_batch_id=product.import_batch_id,
            latest_approval_batch_id=product.latest_approval_batch_id,
            latest_reject_reason=product.latest_reject_reason,
            created_at=product.created_at,
            updated_at=product.updated_at,
        )

    def _get_product_specs(
        self,
        tenant_id: str,
        product_ids: list[str],
    ) -> dict[str, str | None]:
        if not product_ids:
            return {}
        rows = self.db_session.execute(
            select(MaterialSku.product_id, MaterialSku.spec)
            .where(
                MaterialSku.product_id.in_(product_ids),
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
            )
            .order_by(MaterialSku.product_id, MaterialSku.name, MaterialSku.id)
        ).all()
        specs_by_product: dict[str, list[str]] = {}
        for product_id, raw_spec in rows:
            spec = (raw_spec or "").strip()
            if not spec:
                continue
            bucket = specs_by_product.setdefault(product_id, [])
            if spec not in bucket:
                bucket.append(spec)
        return {
            product_id: "；".join(specs_by_product[product_id])
            if product_id in specs_by_product
            else None
            for product_id in product_ids
        }

    def _get_current_product_prices(
        self,
        tenant_id: str,
        product_ids: list[str],
    ) -> dict[str, str | None]:
        if not product_ids:
            return {}

        today = current_business_date()
        rows = self.db_session.execute(
            select(
                MaterialSku.product_id,
                MaterialSku.id.label("sku_id"),
                MaterialPriceListItem.unit_price,
                MaterialPriceListItem.currency,
                MaterialPriceList.effective_from,
                MaterialPriceList.created_at.label("price_list_created_at"),
            )
            .select_from(MaterialPriceListItem)
            .join(
                MaterialPriceList,
                MaterialPriceListItem.price_list_id == MaterialPriceList.id,
            )
            .join(MaterialSku, MaterialPriceListItem.sku_id == MaterialSku.id)
            .where(
                MaterialSku.product_id.in_(product_ids),
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialSku.status == "active",
                MaterialPriceListItem.tenant_id == tenant_id,
                MaterialPriceListItem.deleted_at.is_(None),
                MaterialPriceList.tenant_id == tenant_id,
                MaterialPriceList.status == "published",
                MaterialPriceList.effective_from <= today,
                MaterialPriceList.deleted_at.is_(None),
                or_(
                    MaterialPriceList.effective_to.is_(None),
                    MaterialPriceList.effective_to >= today,
                ),
            )
            .order_by(
                MaterialSku.product_id,
                MaterialSku.id,
                desc(MaterialPriceList.effective_from),
                desc(MaterialPriceList.created_at),
            )
        ).all()

        # Keep only the latest effective price for each SKU, then summarize all
        # current SKU prices at the product level for the product list.
        latest_by_sku: dict[str, tuple[str, Decimal]] = {}
        for row in rows:
            if row.sku_id not in latest_by_sku:
                latest_by_sku[row.sku_id] = (row.currency, row.unit_price)

        prices_by_product: dict[str, list[tuple[str, Decimal]]] = {}
        for row in rows:
            current = latest_by_sku.get(row.sku_id)
            if current is None:
                continue
            product_prices = prices_by_product.setdefault(row.product_id, [])
            if current not in product_prices:
                product_prices.append(current)

        return {
            product_id: self._format_product_prices(prices_by_product.get(product_id, []))
            for product_id in product_ids
        }

    @staticmethod
    def _format_product_prices(prices: list[tuple[str, Decimal]]) -> str | None:
        if not prices:
            return None

        by_currency: dict[str, list[Decimal]] = {}
        for currency, amount in prices:
            by_currency.setdefault(currency, []).append(amount)

        formatted: list[str] = []
        for currency, amounts in sorted(by_currency.items()):
            values = sorted(set(amounts))
            symbol = "¥" if currency in {"CNY", "RMB"} else f"{currency} "
            if len(values) == 1:
                formatted.append(f"{symbol}{values[0]:.2f}")
            else:
                formatted.append(f"{symbol}{values[0]:.2f} ~ {symbol}{values[-1]:.2f}")
        return " / ".join(formatted)

    def _validate_tag_ids(self, tenant_id: str, tag_ids: list[str]) -> list[str]:
        unique_tag_ids = list(dict.fromkeys(tag_ids))
        if not unique_tag_ids:
            return []
        tags = self.db_session.scalars(
            select(MaterialTag).where(
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.id.in_(unique_tag_ids),
                MaterialTag.deleted_at.is_(None),
                MaterialTag.status == "active",
            )
        ).all()
        found_ids = {tag.id for tag in tags}
        missing_ids = [tag_id for tag_id in unique_tag_ids if tag_id not in found_ids]
        if missing_ids:
            raise TagNotFoundError(missing_ids[0])
        return unique_tag_ids

    def _set_product_tags(
        self,
        tenant_id: str,
        product_id: str,
        tag_ids: list[str],
        actor_id: str,
    ) -> None:
        unique_tag_ids = self._validate_tag_ids(tenant_id, tag_ids)
        self.db_session.execute(
            delete(MaterialProductTag).where(
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.product_id == product_id,
            )
        )
        for tag_id in unique_tag_ids:
            self.db_session.add(
                MaterialProductTag(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    product_id=product_id,
                    tag_id=tag_id,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )
        self.db_session.flush()

    def _get_product_tags(self, tenant_id: str, product_id: str) -> list[TagResponse]:
        tags = self.db_session.scalars(
            select(MaterialTag)
            .join(
                MaterialProductTag,
                MaterialProductTag.tag_id == MaterialTag.id,
            )
            .where(
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.deleted_at.is_(None),
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.product_id == product_id,
                MaterialProductTag.deleted_at.is_(None),
            )
            .order_by(MaterialTag.sort_order, MaterialTag.name)
        ).all()
        return [self._to_tag_response(tag) for tag in tags]

    # ------------------------------------------------------------------
    # SKU
    # ------------------------------------------------------------------
    def list_skus(
        self,
        tenant_id: str,
        product_id: str | None = None,
        status: str | None = None,
    ) -> list[SkuResponse]:
        stmt = select(MaterialSku).where(
            MaterialSku.tenant_id == tenant_id,
            MaterialSku.deleted_at.is_(None),
        )
        owner_party_id = self.owner_party_id
        if product_id is not None:
            if owner_party_id:
                self._get_product_or_raise(product_id, tenant_id)
            stmt = stmt.where(MaterialSku.product_id == product_id)
        elif owner_party_id:
            stmt = (
                stmt.join(MaterialProduct, MaterialSku.product_id == MaterialProduct.id)
                .join(MaterialBrand, MaterialProduct.brand_id == MaterialBrand.id)
                .where(
                    MaterialBrand.tenant_id == tenant_id,
                    MaterialBrand.brand_party_id == owner_party_id,
                    MaterialBrand.deleted_at.is_(None),
                )
            )
        if status is not None:
            stmt = stmt.where(MaterialSku.status == status)
        stmt = stmt.order_by(MaterialSku.name)
        skus = self.db_session.scalars(stmt).all()
        return [self._to_sku_response(s) for s in skus]

    def create_sku(self, tenant_id: str, data: SkuCreate, subject) -> SkuResponse:
        self.get_writable_product(data.product_id, tenant_id)
        return self._to_sku_response(self._insert_sku(tenant_id, data, subject))

    def _insert_sku(self, tenant_id: str, data: SkuCreate, subject) -> MaterialSku:
        """插入 SKU 记录;调用方需保证 product_id 有效(导入路径刚建好的产品)。"""
        sku = MaterialSku(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_internal_code(
                MaterialSku,
                tenant_id,
                "sku",
                random_length=10,
                uppercase=True,
            ),
            name=data.name,
            product_id=data.product_id,
            spec=data.spec,
            unit=data.unit or "piece",
            status="active",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(sku)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "sku.create", "material_sku", sku.id),
        )
        return sku

    def update_sku(self, tenant_id: str, sku_id: str, data: SkuUpdate, subject) -> SkuResponse:
        sku = self._get_sku_or_raise(sku_id, tenant_id)
        self.get_writable_product(sku.product_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self._to_sku_response(sku)
        for field, value in changes.items():
            setattr(sku, field, value)
        sku.updated_by = subject.identity_user_id
        sku.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "sku.update", "material_sku", sku.id),
        )
        return self._to_sku_response(sku)

    def delete_sku(self, tenant_id: str, sku_id: str, subject) -> None:
        sku = self._get_sku_or_raise(sku_id, tenant_id)
        self.get_writable_product(sku.product_id, tenant_id)
        sku.deleted_at = datetime.now(UTC)
        sku.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "sku.delete", "material_sku", sku.id),
        )

    def _get_sku_or_raise(self, sku_id: str, tenant_id: str) -> MaterialSku:
        sku = self.db_session.scalar(
            select(MaterialSku).where(
                MaterialSku.id == sku_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
            )
        )
        if sku is None:
            raise SkuNotFoundError(sku_id)
        try:
            self._get_product_or_raise(sku.product_id, tenant_id)
        except ProductNotFoundError as error:
            raise SkuNotFoundError(sku_id) from error
        return sku

    def _to_sku_response(self, sku: MaterialSku) -> SkuResponse:
        return SkuResponse(
            id=sku.id,
            code=sku.code,
            name=sku.name,
            product_id=sku.product_id,
            spec=sku.spec,
            unit=sku.unit,
            status=sku.status,
            created_at=sku.created_at,
            updated_at=sku.updated_at,
        )

    def search_materials(
        self,
        tenant_id: str,
        keyword: str | None = None,
        category_id: str | None = None,
        brand_id: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
        *,
        exclude_expired: bool = True,
    ) -> MaterialSearchResponse:
        # Base query: join sku -> product -> brand -> category
        stmt = (
            select(
                MaterialSku.id.label("sku_id"),
                MaterialSku.code.label("sku_code"),
                MaterialSku.name.label("sku_name"),
                MaterialSku.spec,
                MaterialSku.unit,
                MaterialSku.status.label("sku_status"),
                MaterialProduct.id.label("product_id"),
                MaterialProduct.code.label("product_code"),
                MaterialProduct.name.label("product_name"),
                MaterialProduct.model.label("product_model"),
                MaterialProduct.status.label("product_status"),
                MaterialProduct.primary_image_key,
                MaterialBrand.id.label("brand_id"),
                MaterialBrand.name.label("brand_name"),
                MaterialCategory.id.label("category_id"),
                MaterialCategory.name.label("category_name"),
            )
            .select_from(MaterialSku)
            .join(MaterialProduct, MaterialSku.product_id == MaterialProduct.id)
            .outerjoin(
                MaterialBrand,
                and_(
                    MaterialProduct.brand_id == MaterialBrand.id,
                    MaterialBrand.tenant_id == tenant_id,
                    MaterialBrand.deleted_at.is_(None),
                ),
            )
            # 类目允许为空(导入产品暂未维护类目),用 outerjoin 避免漏行;
            # 租户/删除条件必须放进 ON 子句,否则 outerjoin 形同 inner join
            .outerjoin(
                MaterialCategory,
                and_(
                    MaterialProduct.category_id == MaterialCategory.id,
                    MaterialCategory.tenant_id == tenant_id,
                    MaterialCategory.deleted_at.is_(None),
                ),
            )
            .where(
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
                # 选品与 SU 检索只暴露已审核产品，草稿/待审/驳回一律不可见
                MaterialProduct.approval_status == "approved",
            )
        )

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    MaterialSku.code.ilike(pattern),
                    MaterialSku.name.ilike(pattern),
                    MaterialProduct.code.ilike(pattern),
                    MaterialProduct.name.ilike(pattern),
                    MaterialProduct.model.ilike(pattern),
                    MaterialBrand.name.ilike(pattern),
                )
            )
        if category_id is not None:
            stmt = stmt.where(MaterialProduct.category_id == category_id)
        if brand_id is not None:
            stmt = stmt.where(MaterialProduct.brand_id == brand_id)
        if status is not None:
            stmt = stmt.where(MaterialSku.status == status)
            if status == "active":
                stmt = stmt.where(MaterialProduct.status == "active")
        if exclude_expired:
            stmt = stmt.where(product_not_expired_clause())
        owner_party_id = self.owner_party_id
        if owner_party_id:
            stmt = stmt.where(MaterialBrand.brand_party_id == owner_party_id)

        # Count total
        count_stmt = stmt.with_only_columns(
            func.count(),
        ).order_by(None)
        total = self.db_session.scalar(count_stmt) or 0

        # Paginate
        stmt = stmt.order_by(MaterialSku.name)
        offset = (page - 1) * page_size
        rows = self.db_session.execute(stmt.offset(offset).limit(page_size)).all()

        # Build category lookup for computing category_path per result
        cat_map: dict[str, MaterialCategory] = {}
        if rows:
            all_cats = self.db_session.scalars(
                select(MaterialCategory).where(
                    MaterialCategory.tenant_id == tenant_id,
                    MaterialCategory.deleted_at.is_(None),
                )
            ).all()
            cat_map = {c.id: c for c in all_cats}

        def _build_cat_path(cat_id: str | None) -> list[SearchCategoryPathItem]:
            path: list[SearchCategoryPathItem] = []
            current_id: str | None = cat_id
            while current_id is not None:
                cat = cat_map.get(current_id)
                if cat is None:
                    break
                path.append(SearchCategoryPathItem(id=cat.id, name=cat.name))
                current_id = cat.parent_id
            path.reverse()
            return path

        items: list[MaterialSearchItem] = []
        for row in rows:
            items.append(
                MaterialSearchItem(
                    sku_id=row.sku_id,
                    code=row.sku_code,
                    name=row.sku_name,
                    product=SearchProductInfo(
                        id=row.product_id,
                        name=row.product_name,
                        code=row.product_code,
                        model=row.product_model,
                    ),
                    brand=(
                        SearchBrandInfo(
                            id=row.brand_id,
                            name=row.brand_name,
                        )
                        if row.brand_id is not None
                        else None
                    ),
                    category_path=_build_cat_path(row.category_id),
                    spec=row.spec,
                    unit=row.unit,
                    primary_image_url=self._product_images.url(
                        tenant_id, row.product_id, row.primary_image_key,
                    ),
                    status=row.sku_status,
                )
            )

        return MaterialSearchResponse(
            total=total,
            page=page,
            page_size=page_size,
            items=items,
        )

    def get_material_detail(self, tenant_id: str, sku_id: str) -> MaterialDetailResponse:
        sku = self._get_sku_or_raise(sku_id, tenant_id)
        product = self._get_product_or_raise(sku.product_id, tenant_id)
        if product.approval_status != "approved":
            raise SkuNotFoundError(sku_id)
        brand = (
            self._get_brand_or_raise(product.brand_id, tenant_id)
            if product.brand_id is not None
            else None
        )
        # 类目允许为空(导入产品暂未维护类目)
        category = (
            self._get_category_or_raise(product.category_id, tenant_id)
            if product.category_id is not None
            else None
        )
        category_path = (
            self._build_category_path(category, tenant_id)
            if category is not None
            else []
        )

        return MaterialDetailResponse(
            sku_id=sku.id,
            code=sku.code,
            name=sku.name,
            spec=sku.spec,
            unit=sku.unit,
            status=sku.status,
            product=DetailProductInfo(
                id=product.id,
                code=product.code,
                name=product.name,
                status=product.status,
                valid_until=product.valid_until,
                is_expired=is_product_expired(product.valid_until),
            ),
            brand=(
                DetailBrandInfo(
                    id=brand.id,
                    name=brand.name,
                    code=brand.code,
                )
                if brand is not None
                else None
            ),
            category_path=category_path,
        )

    def _build_category_path(
        self, category: MaterialCategory, tenant_id: str
    ) -> list[CategoryPathItem]:
        path: list[CategoryPathItem] = []
        current: MaterialCategory | None = category
        while current is not None:
            path.append(
                CategoryPathItem(
                    id=current.id,
                    code=current.code,
                    name=current.name,
                )
            )
            if current.parent_id:
                current = self._get_category_or_raise(current.parent_id, tenant_id)
            else:
                current = None
        path.reverse()
        return path

    def get_current_price(self, sku_id: str, tenant_id: str) -> tuple | None:
        """Return current price tuple or None."""
        today = current_business_date()
        row = self.db_session.execute(
            select(
                MaterialPriceListItem.unit_price,
                MaterialPriceListItem.currency,
                MaterialPriceList.effective_from,
                MaterialPriceList.id.label("price_list_id"),
                MaterialPriceList.name.label("price_list_name"),
                MaterialPriceList.effective_to,
            )
            .select_from(MaterialPriceListItem)
            .join(
                MaterialPriceList,
                MaterialPriceListItem.price_list_id == MaterialPriceList.id,
            )
            .where(
                MaterialPriceListItem.sku_id == sku_id,
                MaterialPriceListItem.tenant_id == tenant_id,
                MaterialPriceList.tenant_id == tenant_id,
                MaterialPriceList.status == "published",
                MaterialPriceList.effective_from <= today,
                MaterialPriceList.deleted_at.is_(None),
                or_(
                    MaterialPriceList.effective_to.is_(None),
                    MaterialPriceList.effective_to >= today,
                ),
            )
            .order_by(
                desc(MaterialPriceList.effective_from),
                desc(MaterialPriceList.created_at),
            )
            .limit(1)
        ).first()
        if row is None:
            return None
        return (
            row.unit_price,
            row.currency,
            row.effective_from,
            row.price_list_id,
            row.price_list_name,
            row.effective_to,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _check_code_unique(
        self,
        model_class,
        tenant_id: str,
        code: str,
        entity_name: str,
    ) -> None:
        existing = self.db_session.scalar(
            select(model_class).where(
                model_class.tenant_id == tenant_id,
                model_class.code == code,
            )
        )
        if existing is not None:
            raise CodeExistsError(entity_name, code)

    def _generate_internal_code(
        self,
        model_class,
        tenant_id: str,
        prefix: str,
        *,
        random_length: int = 16,
        uppercase: bool = False,
    ) -> str:
        for _ in range(5):
            random_value = uuid4().hex[:random_length]
            if uppercase:
                random_value = random_value.upper()
            code = f"{prefix}_{random_value}"
            existing = self.db_session.scalar(
                select(model_class.id).where(
                    model_class.tenant_id == tenant_id,
                    model_class.code == code,
                )
            )
            if existing is None:
                return code
        raise RuntimeError(f"Unable to generate a unique {prefix} code")
