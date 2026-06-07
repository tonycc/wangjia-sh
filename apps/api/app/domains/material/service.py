from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.material.errors import (
    BrandNotFoundError,
    CategoryNotFoundError,
    CodeExistsError,
    MaterialInUseError,
    MaterialNotFoundError,
    PriceListNotDraftError,
    PriceListNotFoundError,
    ProductNotFoundError,
    SkuNotFoundError,
)
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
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
    MaterialPriceInfo,
    MaterialSearchItem,
    MaterialSearchResponse,
    PriceListCreate,
    PriceListItemResponse,
    PriceListResponse,
    PriceListUpdate,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    SearchBrandInfo,
    SearchCategoryPathItem,
    SearchPriceInfo,
    SearchProductInfo,
    SkuCreate,
    SkuResponse,
    SkuUpdate,
)
from app.domains.outbox.service import OutboxService


def _make_audit_data(
    subject, action: str, target_type: str, target_id: str
) -> dict:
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
        self._audit = IdentityAuditService(db_session)
        self._outbox = OutboxService(db_session)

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

    def create_category(
        self, tenant_id: str, data: CategoryCreate, subject
    ) -> CategoryResponse:
        self._check_code_unique(
            MaterialCategory, tenant_id, data.code, "Category"
        )
        if data.parent_id is not None:
            self._get_category_or_raise(data.parent_id, tenant_id)
        cat = MaterialCategory(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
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
        for field, value in changes.items():
            setattr(cat, field, value)
        cat.updated_by = subject.identity_user_id
        cat.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject, "category.update", "material_category", cat.id
            ),
        )
        return self._to_category_response(cat)

    def delete_category(
        self, tenant_id: str, category_id: str, subject
    ) -> None:
        cat = self._get_category_or_raise(category_id, tenant_id)
        # Check no child categories
        child_count = self.db_session.scalar(
            select(func.count()).select_from(MaterialCategory).where(
                MaterialCategory.parent_id == category_id,
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.deleted_at.is_(None),
            )
        )
        if child_count:
            raise MaterialInUseError(category_id)
        # Check no products referencing this category
        product_count = self.db_session.scalar(
            select(func.count()).select_from(MaterialProduct).where(
                MaterialProduct.category_id == category_id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product_count:
            raise MaterialInUseError(category_id)
        cat.deleted_at = datetime.now(UTC)
        cat.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject, "category.delete", "material_category", cat.id
            ),
        )

    def _get_category_or_raise(
        self, category_id: str, tenant_id: str
    ) -> MaterialCategory:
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
    # Brand
    # ------------------------------------------------------------------
    def list_brands(self, tenant_id: str) -> list[BrandResponse]:
        brands = self.db_session.scalars(
            select(MaterialBrand)
            .where(
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.deleted_at.is_(None),
            )
            .order_by(MaterialBrand.name)
        ).all()
        return [self._to_brand_response(b) for b in brands]

    def create_brand(
        self, tenant_id: str, data: BrandCreate, subject
    ) -> BrandResponse:
        self._check_code_unique(MaterialBrand, tenant_id, data.code, "Brand")
        brand = MaterialBrand(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            country=data.country,
            description=data.description,
            status="active",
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

    def delete_brand(
        self, tenant_id: str, brand_id: str, subject
    ) -> None:
        brand = self._get_brand_or_raise(brand_id, tenant_id)
        # Check no products referencing this brand
        product_count = self.db_session.scalar(
            select(func.count()).select_from(MaterialProduct).where(
                MaterialProduct.brand_id == brand_id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product_count:
            raise MaterialInUseError(brand_id)
        brand.deleted_at = datetime.now(UTC)
        brand.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "brand.delete", "material_brand", brand.id),
        )

    def _get_brand_or_raise(
        self, brand_id: str, tenant_id: str
    ) -> MaterialBrand:
        brand = self.db_session.scalar(
            select(MaterialBrand).where(
                MaterialBrand.id == brand_id,
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.deleted_at.is_(None),
            )
        )
        if brand is None:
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
    ) -> list[ProductResponse]:
        stmt = select(MaterialProduct).where(
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.deleted_at.is_(None),
        )
        if category_id is not None:
            stmt = stmt.where(MaterialProduct.category_id == category_id)
        if brand_id is not None:
            stmt = stmt.where(MaterialProduct.brand_id == brand_id)
        if status is not None:
            stmt = stmt.where(MaterialProduct.status == status)
        stmt = stmt.order_by(MaterialProduct.name)
        products = self.db_session.scalars(stmt).all()
        return [self._to_product_response(p) for p in products]

    def create_product(
        self, tenant_id: str, data: ProductCreate, subject
    ) -> ProductResponse:
        self._check_code_unique(
            MaterialProduct, tenant_id, data.code, "Product"
        )
        # Cross-tenant validation: category and brand must belong to same tenant
        cat = self._get_category_or_raise(data.category_id, tenant_id)
        brand = self._get_brand_or_raise(data.brand_id, tenant_id)
        product = MaterialProduct(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            category_id=cat.id,
            brand_id=brand.id,
            description=data.description,
            status="active",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(product)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject, "product.create", "material_product", product.id
            ),
        )
        return self._to_product_response(product)

    def update_product(
        self, tenant_id: str, product_id: str, data: ProductUpdate, subject
    ) -> ProductResponse:
        product = self._get_product_or_raise(product_id, tenant_id)
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self._to_product_response(product)
        # Validate cross-references
        if "category_id" in changes and changes["category_id"] is not None:
            self._get_category_or_raise(changes["category_id"], tenant_id)
        if "brand_id" in changes and changes["brand_id"] is not None:
            self._get_brand_or_raise(changes["brand_id"], tenant_id)
        for field, value in changes.items():
            setattr(product, field, value)
        product.updated_by = subject.identity_user_id
        product.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject, "product.update", "material_product", product.id
            ),
        )
        return self._to_product_response(product)

    def delete_product(
        self, tenant_id: str, product_id: str, subject
    ) -> None:
        product = self._get_product_or_raise(product_id, tenant_id)
        # Reject if active SKUs exist
        active_sku_count = self.db_session.scalar(
            select(func.count()).select_from(MaterialSku).where(
                MaterialSku.product_id == product_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialSku.status == "active",
            )
        )
        if active_sku_count:
            raise MaterialInUseError(product_id)
        product.deleted_at = datetime.now(UTC)
        product.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject, "product.delete", "material_product", product.id
            ),
        )

    def _get_product_or_raise(
        self, product_id: str, tenant_id: str
    ) -> MaterialProduct:
        product = self.db_session.scalar(
            select(MaterialProduct).where(
                MaterialProduct.id == product_id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        )
        if product is None:
            raise ProductNotFoundError(product_id)
        return product

    def _to_product_response(
        self, product: MaterialProduct
    ) -> ProductResponse:
        return ProductResponse(
            id=product.id,
            code=product.code,
            name=product.name,
            category_id=product.category_id,
            brand_id=product.brand_id,
            description=product.description,
            status=product.status,
            created_at=product.created_at,
            updated_at=product.updated_at,
        )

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
        if product_id is not None:
            stmt = stmt.where(MaterialSku.product_id == product_id)
        if status is not None:
            stmt = stmt.where(MaterialSku.status == status)
        stmt = stmt.order_by(MaterialSku.name)
        skus = self.db_session.scalars(stmt).all()
        return [self._to_sku_response(s) for s in skus]

    def create_sku(
        self, tenant_id: str, data: SkuCreate, subject
    ) -> SkuResponse:
        self._check_code_unique(MaterialSku, tenant_id, data.code, "SKU")
        self._get_product_or_raise(data.product_id, tenant_id)
        sku = MaterialSku(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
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
        return self._to_sku_response(sku)

    def update_sku(
        self, tenant_id: str, sku_id: str, data: SkuUpdate, subject
    ) -> SkuResponse:
        sku = self._get_sku_or_raise(sku_id, tenant_id)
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

    def delete_sku(
        self, tenant_id: str, sku_id: str, subject
    ) -> None:
        sku = self._get_sku_or_raise(sku_id, tenant_id)
        sku.deleted_at = datetime.now(UTC)
        sku.updated_by = subject.identity_user_id
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(subject, "sku.delete", "material_sku", sku.id),
        )

    def _get_sku_or_raise(
        self, sku_id: str, tenant_id: str
    ) -> MaterialSku:
        sku = self.db_session.scalar(
            select(MaterialSku).where(
                MaterialSku.id == sku_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
            )
        )
        if sku is None:
            raise SkuNotFoundError(sku_id)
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

    # ------------------------------------------------------------------
    # Price List
    # ------------------------------------------------------------------
    def list_price_lists(
        self,
        tenant_id: str,
        status: str | None = None,
    ) -> list[PriceListResponse]:
        stmt = select(MaterialPriceList).where(
            MaterialPriceList.tenant_id == tenant_id,
            MaterialPriceList.deleted_at.is_(None),
        )
        if status is not None:
            stmt = stmt.where(MaterialPriceList.status == status)
        stmt = stmt.order_by(desc(MaterialPriceList.effective_from))
        price_lists = self.db_session.scalars(stmt).all()
        return [
            self._to_price_list_response(pl) for pl in price_lists
        ]

    def create_price_list(
        self, tenant_id: str, data: PriceListCreate, subject
    ) -> PriceListResponse:
        self._check_code_unique(
            MaterialPriceList, tenant_id, data.code, "PriceList"
        )
        price_list = MaterialPriceList(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            status="draft",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(price_list)
        self.db_session.flush()
        # Create items
        for item_data in data.items:
            self._add_price_item(price_list.id, tenant_id, item_data)
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_list.create",
                "material_price_list",
                price_list.id,
            ),
        )
        return self._get_price_list_with_items(price_list.id, tenant_id)

    def update_price_list(
        self,
        tenant_id: str,
        price_list_id: str,
        data: PriceListUpdate,
        subject,
    ) -> PriceListResponse:
        pl = self._get_price_list_or_raise(price_list_id, tenant_id)
        if pl.status != "draft":
            raise PriceListNotDraftError(price_list_id, pl.status)
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self._get_price_list_with_items(price_list_id, tenant_id)
        for field, value in changes.items():
            setattr(pl, field, value)
        pl.updated_by = subject.identity_user_id
        pl.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_list.update",
                "material_price_list",
                pl.id,
            ),
        )
        return self._get_price_list_with_items(price_list_id, tenant_id)

    def publish_price_list(
        self, tenant_id: str, price_list_id: str, subject
    ) -> PriceListResponse:
        pl = self._get_price_list_or_raise(price_list_id, tenant_id)
        if pl.status != "draft":
            raise PriceListNotDraftError(price_list_id, pl.status)
        pl.status = "published"
        pl.updated_by = subject.identity_user_id
        pl.version += 1
        self.db_session.flush()
        self._outbox.write_event(
            tenant_id=tenant_id,
            event_type="material.price_list_published",
            aggregate_id=pl.id,
            payload={
                "price_list_id": pl.id,
                "code": pl.code,
                "name": pl.name,
                "effective_from": pl.effective_from.isoformat(),
                "effective_to": pl.effective_to.isoformat()
                if pl.effective_to
                else None,
            },
        )
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_list.publish",
                "material_price_list",
                pl.id,
            ),
        )
        return self._get_price_list_with_items(price_list_id, tenant_id)

    def archive_price_list(
        self, tenant_id: str, price_list_id: str, subject
    ) -> PriceListResponse:
        pl = self._get_price_list_or_raise(price_list_id, tenant_id)
        pl.status = "archived"
        pl.updated_by = subject.identity_user_id
        pl.version += 1
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_list.archive",
                "material_price_list",
                pl.id,
            ),
        )
        return self._get_price_list_with_items(price_list_id, tenant_id)

    def _get_price_list_or_raise(
        self, price_list_id: str, tenant_id: str
    ) -> MaterialPriceList:
        pl = self.db_session.scalar(
            select(MaterialPriceList).where(
                MaterialPriceList.id == price_list_id,
                MaterialPriceList.tenant_id == tenant_id,
                MaterialPriceList.deleted_at.is_(None),
            )
        )
        if pl is None:
            raise PriceListNotFoundError(price_list_id)
        return pl

    def _get_price_list_with_items(
        self, price_list_id: str, tenant_id: str
    ) -> PriceListResponse:
        pl = self._get_price_list_or_raise(price_list_id, tenant_id)
        items = self._list_price_items(price_list_id, tenant_id)
        return PriceListResponse(
            id=pl.id,
            code=pl.code,
            name=pl.name,
            effective_from=pl.effective_from,
            effective_to=pl.effective_to,
            status=pl.status,
            items=items,
            created_at=pl.created_at,
            updated_at=pl.updated_at,
        )

    def _add_price_item(
        self, price_list_id: str, tenant_id: str, data
    ) -> MaterialPriceListItem:
        sku = self._get_sku_or_raise(data.sku_id, tenant_id)
        item = MaterialPriceListItem(
            id=str(uuid4()),
            tenant_id=tenant_id,
            price_list_id=price_list_id,
            sku_id=sku.id,
            unit_price=data.unit_price,
            currency=data.currency or "CNY",
            notes=data.notes,
        )
        self.db_session.add(item)
        return item

    def add_price_item(
        self, tenant_id: str, price_list_id: str, data, subject
    ) -> PriceListItemResponse:
        pl = self._get_price_list_or_raise(price_list_id, tenant_id)
        if pl.status != "draft":
            raise PriceListNotDraftError(price_list_id, pl.status)
        item = self._add_price_item(price_list_id, tenant_id, data)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_item.create",
                "material_price_item",
                item.id,
            ),
        )
        return self._to_price_item_response(item)

    def remove_price_item(
        self, tenant_id: str, price_list_id: str, item_id: str, subject
    ) -> None:
        pl = self._get_price_list_or_raise(price_list_id, tenant_id)
        if pl.status != "draft":
            raise PriceListNotDraftError(price_list_id, pl.status)
        item = self._get_price_item_or_raise(item_id, price_list_id, tenant_id)
        self.db_session.delete(item)
        self.db_session.flush()
        self._audit.record_event(
            **_make_audit_data(
                subject,
                "price_item.delete",
                "material_price_item",
                item.id,
            ),
        )

    def _list_price_items(
        self, price_list_id: str, tenant_id: str
    ) -> list[PriceListItemResponse]:
        items = self.db_session.scalars(
            select(MaterialPriceListItem).where(
                MaterialPriceListItem.price_list_id == price_list_id,
                MaterialPriceListItem.tenant_id == tenant_id,
            )
        ).all()
        return [self._to_price_item_response(i) for i in items]

    def _get_price_item_or_raise(
        self, item_id: str, price_list_id: str, tenant_id: str
    ) -> MaterialPriceListItem:
        item = self.db_session.scalar(
            select(MaterialPriceListItem).where(
                MaterialPriceListItem.id == item_id,
                MaterialPriceListItem.price_list_id == price_list_id,
                MaterialPriceListItem.tenant_id == tenant_id,
            )
        )
        if item is None:
            raise MaterialNotFoundError(item_id)
        return item

    def _to_price_item_response(
        self, item: MaterialPriceListItem
    ) -> PriceListItemResponse:
        return PriceListItemResponse(
            id=item.id,
            price_list_id=item.price_list_id,
            sku_id=item.sku_id,
            unit_price=item.unit_price,
            currency=item.currency,
            notes=item.notes,
            created_at=item.created_at,
        )

    def _to_price_list_response(
        self, pl: MaterialPriceList
    ) -> PriceListResponse:
        items = self._list_price_items(pl.id, pl.tenant_id)
        return PriceListResponse(
            id=pl.id,
            code=pl.code,
            name=pl.name,
            effective_from=pl.effective_from,
            effective_to=pl.effective_to,
            status=pl.status,
            items=items,
            created_at=pl.created_at,
            updated_at=pl.updated_at,
        )

    # ------------------------------------------------------------------
    # Search & Detail
    # ------------------------------------------------------------------
    def search_materials(
        self,
        tenant_id: str,
        keyword: str | None = None,
        category_id: str | None = None,
        brand_id: str | None = None,
        status: str | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        page: int = 1,
        page_size: int = 20,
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
                MaterialProduct.status.label("product_status"),
                MaterialBrand.id.label("brand_id"),
                MaterialBrand.name.label("brand_name"),
                MaterialCategory.id.label("category_id"),
                MaterialCategory.name.label("category_name"),
            )
            .select_from(MaterialSku)
            .join(MaterialProduct, MaterialSku.product_id == MaterialProduct.id)
            .join(MaterialBrand, MaterialProduct.brand_id == MaterialBrand.id)
            .join(
                MaterialCategory,
                MaterialProduct.category_id == MaterialCategory.id,
            )
            .where(
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
            )
        )

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    MaterialSku.code.ilike(pattern),
                    MaterialSku.name.ilike(pattern),
                    MaterialProduct.name.ilike(pattern),
                    MaterialBrand.name.ilike(pattern),
                )
            )
        if category_id is not None:
            stmt = stmt.where(MaterialProduct.category_id == category_id)
        if brand_id is not None:
            stmt = stmt.where(MaterialProduct.brand_id == brand_id)
        if status is not None:
            stmt = stmt.where(MaterialSku.status == status)

        # Price range filter: correlated subquery for current effective price
        if min_price is not None or max_price is not None:
            today = date.today()
            price_subq = (
                select(MaterialPriceListItem.unit_price)
                .select_from(MaterialPriceListItem)
                .join(
                    MaterialPriceList,
                    MaterialPriceListItem.price_list_id
                    == MaterialPriceList.id,
                )
                .where(
                    MaterialPriceListItem.sku_id == MaterialSku.id,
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
                .correlate(MaterialSku)
                .scalar_subquery()
            )
            if min_price is not None:
                stmt = stmt.where(price_subq >= min_price)
            if max_price is not None:
                stmt = stmt.where(price_subq <= max_price)

        # Count total
        count_stmt = stmt.with_only_columns(
            func.count(),
        ).order_by(None)
        total = self.db_session.scalar(count_stmt) or 0

        # Paginate
        stmt = stmt.order_by(MaterialSku.name)
        offset = (page - 1) * page_size
        rows = self.db_session.execute(
            stmt.offset(offset).limit(page_size)
        ).all()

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

        def _build_cat_path(cat_id: str) -> list[SearchCategoryPathItem]:
            path: list[SearchCategoryPathItem] = []
            current_id: str | None = cat_id
            while current_id is not None:
                cat = cat_map.get(current_id)
                if cat is None:
                    break
                path.append(
                    SearchCategoryPathItem(id=cat.id, name=cat.name)
                )
                current_id = cat.parent_id
            path.reverse()
            return path

        items: list[MaterialSearchItem] = []
        for row in rows:
            price_tuple = self.get_current_price(row.sku_id, tenant_id)
            current_price = None
            if price_tuple:
                current_price = SearchPriceInfo(
                    amount=price_tuple[0],
                    currency=price_tuple[1],
                    price_list_id=price_tuple[3],
                )
            items.append(
                MaterialSearchItem(
                    sku_id=row.sku_id,
                    code=row.sku_code,
                    name=row.sku_name,
                    product=SearchProductInfo(
                        id=row.product_id,
                        name=row.product_name,
                        code=row.product_code,
                    ),
                    brand=SearchBrandInfo(
                        id=row.brand_id,
                        name=row.brand_name,
                    ),
                    category_path=_build_cat_path(row.category_id),
                    spec=row.spec,
                    unit=row.unit,
                    current_price=current_price,
                    primary_image_url=None,
                    status=row.sku_status,
                )
            )

        return MaterialSearchResponse(
            total=total,
            page=page,
            page_size=page_size,
            items=items,
        )

    def get_material_detail(
        self, tenant_id: str, sku_id: str
    ) -> MaterialDetailResponse:
        sku = self._get_sku_or_raise(sku_id, tenant_id)
        product = self._get_product_or_raise(sku.product_id, tenant_id)
        brand = self._get_brand_or_raise(product.brand_id, tenant_id)
        category = self._get_category_or_raise(product.category_id, tenant_id)

        # Build category path
        category_path = self._build_category_path(category, tenant_id)

        # Current price
        price_tuple = self.get_current_price(sku_id, tenant_id)
        current_price = None
        if price_tuple:
            current_price = MaterialPriceInfo(
                amount=str(price_tuple[0]),
                currency=price_tuple[1],
                price_list_id=price_tuple[3],
                price_list_name=price_tuple[4],
                effective_from=price_tuple[2],
                effective_to=price_tuple[5],
            )

        # Price history (all published prices for this SKU)
        history_rows = self.db_session.execute(
            select(
                MaterialPriceListItem.unit_price,
                MaterialPriceListItem.currency,
                MaterialPriceList.effective_from,
                MaterialPriceList.id,
                MaterialPriceList.name,
                MaterialPriceList.effective_to,
            )
            .join(
                MaterialPriceList,
                MaterialPriceList.id == MaterialPriceListItem.price_list_id,
            )
            .where(
                MaterialPriceListItem.sku_id == sku_id,
                MaterialPriceList.tenant_id == tenant_id,
                MaterialPriceList.status == "published",
            )
            .order_by(MaterialPriceList.effective_from.desc())
        ).all()
        price_history = [
            MaterialPriceInfo(
                amount=str(r.unit_price),
                currency=r.currency,
                price_list_id=r.id,
                price_list_name=r.name,
                effective_from=r.effective_from,
                effective_to=r.effective_to,
            )
            for r in history_rows
        ]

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
            ),
            brand=DetailBrandInfo(
                id=brand.id,
                name=brand.name,
                code=brand.code,
            ),
            category_path=category_path,
            current_price=current_price,
            price_history=price_history,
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
                current = self._get_category_or_raise(
                    current.parent_id, tenant_id
                )
            else:
                current = None
        path.reverse()
        return path

    def get_current_price(self, sku_id: str, tenant_id: str) -> tuple | None:
        """Return current price tuple or None."""
        today = date.today()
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
                model_class.deleted_at.is_(None),
            )
        )
        if existing is not None:
            raise CodeExistsError(entity_name, code)
