from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_permission,
)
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
from app.domains.material.schemas import (
    BrandCreate,
    BrandResponse,
    BrandUpdate,
    CategoryCreate,
    CategoryResponse,
    CategoryTreeResponse,
    CategoryUpdate,
    MaterialDetailResponse,
    MaterialSearchResponse,
    PriceListCreate,
    PriceListItemCreate,
    PriceListItemResponse,
    PriceListResponse,
    PriceListUpdate,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    SkuCreate,
    SkuResponse,
    SkuUpdate,
)
from app.domains.material.service import MaterialService

router = APIRouter(tags=["material"])


def get_material_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> MaterialService:
    return MaterialService(db_session=db_session)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials",
    response_model=MaterialSearchResponse,
)
def search_materials(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    keyword: str | None = None,
    category_id: str | None = None,
    brand_id: str | None = None,
    status: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> MaterialSearchResponse:
    return service.search_materials(
        tenant_id=subject.tenant_id,
        keyword=keyword,
        category_id=category_id,
        brand_id=brand_id,
        status=status,
        min_price=min_price,
        max_price=max_price,
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# Category  (must be registered BEFORE /api/v1/supply/materials/{sku_id})
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/categories",
    response_model=list[CategoryResponse],
)
def list_categories(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> list[CategoryResponse]:
    return service.list_categories(subject.tenant_id)


@router.get(
    "/api/v1/supply/materials/categories/tree",
    response_model=CategoryTreeResponse,
)
def get_category_tree(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> CategoryTreeResponse:
    return service.get_category_tree(subject.tenant_id)


@router.post(
    "/api/v1/supply/materials/categories",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_category(
    data: CategoryCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> CategoryResponse:
    try:
        result = service.create_category(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CODE_EXISTS", "message": str(error)},
        ) from error
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/materials/categories/{category_id}",
    response_model=CategoryResponse,
)
def get_category(
    category_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> CategoryResponse:
    try:
        return CategoryResponse.model_validate(
            service._get_category_or_raise(category_id, subject.tenant_id)
        )
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/materials/categories/{category_id}",
    response_model=CategoryResponse,
)
def update_category(
    category_id: str,
    data: CategoryUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> CategoryResponse:
    try:
        result = service.update_category(
            subject.tenant_id, category_id, data, subject
        )
        db.commit()
        return result
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/materials/categories/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_category(
    category_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.delete_category(subject.tenant_id, category_id, subject)
        db.commit()
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error
    except MaterialInUseError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MATERIAL_IN_USE", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Brand
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/brands",
    response_model=list[BrandResponse],
)
def list_brands(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> list[BrandResponse]:
    return service.list_brands(subject.tenant_id)


@router.post(
    "/api/v1/supply/materials/brands",
    response_model=BrandResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_brand(
    data: BrandCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandResponse:
    try:
        result = service.create_brand(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CODE_EXISTS", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/materials/brands/{brand_id}",
    response_model=BrandResponse,
)
def get_brand(
    brand_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> BrandResponse:
    try:
        return BrandResponse.model_validate(
            service._get_brand_or_raise(brand_id, subject.tenant_id)
        )
    except BrandNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "BRAND_NOT_FOUND", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/materials/brands/{brand_id}",
    response_model=BrandResponse,
)
def update_brand(
    brand_id: str,
    data: BrandUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandResponse:
    try:
        result = service.update_brand(
            subject.tenant_id, brand_id, data, subject
        )
        db.commit()
        return result
    except BrandNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "BRAND_NOT_FOUND", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/materials/brands/{brand_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_brand(
    brand_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.delete_brand(subject.tenant_id, brand_id, subject)
        db.commit()
    except BrandNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "BRAND_NOT_FOUND", "message": str(error)},
        ) from error
    except MaterialInUseError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MATERIAL_IN_USE", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Product
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/products",
    response_model=list[ProductResponse],
)
def list_products(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    category_id: str | None = None,
    brand_id: str | None = None,
    status: str | None = None,
) -> list[ProductResponse]:
    return service.list_products(
        tenant_id=subject.tenant_id,
        category_id=category_id,
        brand_id=brand_id,
        status=status,
    )


@router.post(
    "/api/v1/supply/materials/products",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_product(
    data: ProductCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductResponse:
    try:
        result = service.create_product(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CODE_EXISTS", "message": str(error)},
        ) from error
    except (CategoryNotFoundError, BrandNotFoundError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "REFERENCE_NOT_FOUND",
                "message": str(error),
            },
        ) from error


@router.get(
    "/api/v1/supply/materials/products/{product_id}",
    response_model=ProductResponse,
)
def get_product(
    product_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> ProductResponse:
    try:
        return ProductResponse.model_validate(
            service._get_product_or_raise(product_id, subject.tenant_id)
        )
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/materials/products/{product_id}",
    response_model=ProductResponse,
)
def update_product(
    product_id: str,
    data: ProductUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductResponse:
    try:
        result = service.update_product(
            subject.tenant_id, product_id, data, subject
        )
        db.commit()
        return result
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except (CategoryNotFoundError, BrandNotFoundError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "REFERENCE_NOT_FOUND",
                "message": str(error),
            },
        ) from error


@router.delete(
    "/api/v1/supply/materials/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_product(
    product_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.delete_product(subject.tenant_id, product_id, subject)
        db.commit()
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except MaterialInUseError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MATERIAL_IN_USE", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# SKU
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/skus",
    response_model=list[SkuResponse],
)
def list_skus(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    product_id: str | None = None,
    status: str | None = None,
) -> list[SkuResponse]:
    return service.list_skus(
        tenant_id=subject.tenant_id,
        product_id=product_id,
        status=status,
    )


@router.post(
    "/api/v1/supply/materials/skus",
    response_model=SkuResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_sku(
    data: SkuCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> SkuResponse:
    try:
        result = service.create_sku(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CODE_EXISTS", "message": str(error)},
        ) from error
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/materials/skus/{sku_id}",
    response_model=SkuResponse,
)
def get_sku(
    sku_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> SkuResponse:
    try:
        return SkuResponse.model_validate(
            service._get_sku_or_raise(sku_id, subject.tenant_id)
        )
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/materials/skus/{sku_id}",
    response_model=SkuResponse,
)
def update_sku(
    sku_id: str,
    data: SkuUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> SkuResponse:
    try:
        result = service.update_sku(
            subject.tenant_id, sku_id, data, subject
        )
        db.commit()
        return result
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/materials/skus/{sku_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_sku(
    sku_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.delete_sku(subject.tenant_id, sku_id, subject)
        db.commit()
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Detail  (MUST be registered AFTER all /api/v1/supply/materials/<literal>
#          paths so that "categories", "brands", "products", "skus" are
#          not captured as {sku_id})
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/{sku_id}",
    response_model=MaterialDetailResponse,
)
def get_material_detail(
    sku_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> MaterialDetailResponse:
    try:
        return service.get_material_detail(subject.tenant_id, sku_id)
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Price List
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/price-lists",
    response_model=list[PriceListResponse],
)
def list_price_lists(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    status_filter: str | None = Query(default=None, alias="status"),
) -> list[PriceListResponse]:
    return service.list_price_lists(
        tenant_id=subject.tenant_id,
        status=status_filter,
    )


@router.post(
    "/api/v1/supply/price-lists",
    response_model=PriceListResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_price_list(
    data: PriceListCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:price:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PriceListResponse:
    try:
        result = service.create_price_list(
            subject.tenant_id, data, subject
        )
        db.commit()
        return result
    except CodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CODE_EXISTS", "message": str(error)},
        ) from error
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/price-lists/{price_list_id}",
    response_model=PriceListResponse,
)
def get_price_list(
    price_list_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:read")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
) -> PriceListResponse:
    try:
        return service._get_price_list_with_items(
            price_list_id, subject.tenant_id
        )
    except PriceListNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_LIST_NOT_FOUND",
                "message": str(error),
            },
        ) from error


@router.patch(
    "/api/v1/supply/price-lists/{price_list_id}",
    response_model=PriceListResponse,
)
def update_price_list(
    price_list_id: str,
    data: PriceListUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:price:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PriceListResponse:
    try:
        result = service.update_price_list(
            subject.tenant_id, price_list_id, data, subject
        )
        db.commit()
        return result
    except PriceListNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_LIST_NOT_FOUND",
                "message": str(error),
            },
        ) from error
    except PriceListNotDraftError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PRICE_LIST_NOT_DRAFT",
                "message": str(error),
            },
        ) from error


@router.post(
    "/api/v1/supply/price-lists/{price_list_id}/publish",
    response_model=PriceListResponse,
)
def publish_price_list(
    price_list_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:price:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PriceListResponse:
    try:
        result = service.publish_price_list(
            subject.tenant_id, price_list_id, subject
        )
        db.commit()
        return result
    except PriceListNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_LIST_NOT_FOUND",
                "message": str(error),
            },
        ) from error
    except PriceListNotDraftError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PRICE_LIST_NOT_DRAFT",
                "message": str(error),
            },
        ) from error


@router.post(
    "/api/v1/supply/price-lists/{price_list_id}/archive",
    response_model=PriceListResponse,
)
def archive_price_list(
    price_list_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:price:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PriceListResponse:
    try:
        result = service.archive_price_list(
            subject.tenant_id, price_list_id, subject
        )
        db.commit()
        return result
    except PriceListNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_LIST_NOT_FOUND",
                "message": str(error),
            },
        ) from error


@router.post(
    "/api/v1/supply/price-lists/{price_list_id}/items",
    response_model=PriceListItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_price_list_item(
    price_list_id: str,
    data: PriceListItemCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:price:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PriceListItemResponse:
    try:
        result = service.add_price_item(
            subject.tenant_id, price_list_id, data, subject
        )
        db.commit()
        return result
    except PriceListNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_LIST_NOT_FOUND",
                "message": str(error),
            },
        ) from error
    except PriceListNotDraftError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PRICE_LIST_NOT_DRAFT",
                "message": str(error),
            },
        ) from error
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/price-lists/{price_list_id}/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_price_list_item(
    price_list_id: str,
    item_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("material:price:write")),
    ],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.remove_price_item(
            subject.tenant_id, price_list_id, item_id, subject
        )
        db.commit()
    except PriceListNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_LIST_NOT_FOUND",
                "message": str(error),
            },
        ) from error
    except PriceListNotDraftError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PRICE_LIST_NOT_DRAFT",
                "message": str(error),
            },
        ) from error
    except MaterialNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRICE_ITEM_NOT_FOUND",
                "message": str(error),
            },
        ) from error
