from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_any_permission,
    require_client_id,
    require_module,
    require_subject,
)
from app.domains.identity.org_scope import is_design_supplier_code_in
from app.domains.material.approval import MaterialApprovalService
from app.domains.material.catalog_scope import resolve_catalog_owner
from app.domains.material.errors import (
    ApprovalSubmitError,
    BrandNotFoundError,
    BrandRequiredError,
    CategoryHierarchyError,
    CategoryNotFoundError,
    CodeExistsError,
    ImportBatchNotFoundError,
    InvalidValidityError,
    MaterialInUseError,
    PriceRequiredError,
    ProductNotFoundError,
    ProductStateError,
    SkuNotFoundError,
    TagGroupNotFoundError,
    TagNotFoundError,
    ValidityRequiredError,
)
from app.domains.material.image_normalization import (
    MAX_PRODUCT_IMAGE_BYTES,
    ProductImageValidationError,
    normalize_product_image,
)
from app.domains.material.image_storage import ProductImageStorage, ProductImageStorageError
from app.domains.material.product_import import (
    MAX_IMPORT_FILE_BYTES,
    ImportParseError,
    generate_product_import_template_zip,
    parse_product_import,
    unpack_images_zip,
)
from app.domains.material.schemas import (
    ApprovalBatchListResponse,
    ApprovalBatchResponse,
    ApprovalBatchSourceKind,
    BrandCreate,
    BrandResponse,
    BrandUpdate,
    CategoryCreate,
    CategoryResponse,
    CategoryTreeResponse,
    CategoryUpdate,
    ImportBatchResponse,
    MaterialDetailResponse,
    MaterialSearchResponse,
    ProductApprovalStatus,
    ProductBatchCategoryResponse,
    ProductBatchCategoryUpdate,
    ProductBatchImagesResponse,
    ProductCreate,
    ProductImportPreviewResponse,
    ProductImportRequest,
    ProductImportResponse,
    ProductResponse,
    ProductUpdate,
    SkuCreate,
    SkuResponse,
    SkuUpdate,
    SubmitApprovalBatchRequest,
    TagCreate,
    TagGroupCreate,
    TagGroupResponse,
    TagGroupUpdate,
    TagResponse,
    TagUpdate,
)
from app.domains.material.service import MaterialService
from app.domains.workflow.errors import WorkflowError

router = APIRouter(
    tags=["material"],
    dependencies=[Depends(require_module("material"))],
)

_CATEGORY_READ = require_any_permission(
    "material:category:manage",
    "material:read",
    "material:write",
    "material:product:manage",
)
_CATEGORY_WRITE = require_any_permission("material:category:manage", "material:write")
_TAG_READ = require_any_permission(
    "material:tag:manage",
    "material:read",
    "material:write",
    "material:product:manage",
)
_TAG_WRITE = require_any_permission("material:tag:manage", "material:write")
_BRAND_READ = require_any_permission(
    "material:brand:manage",
    "material:product:manage",
    "material:read",
    "material:write",
    "material:own:write",
)
_BRAND_WRITE = require_any_permission(
    "material:brand:manage",
    "material:write",
    "material:own:write",
)
_PRODUCT_READ = require_any_permission(
    "material:product:manage",
    "material:read",
    "material:write",
    "material:own:write",
)
_PRODUCT_WRITE = require_any_permission(
    "material:product:manage",
    "material:write",
    "material:own:write",
)
_CATALOG_READ = require_any_permission(
    "material:read",
    "material:write",
    "material:own:write",
    "material:product:manage",
    "material:brand:manage",
)


def get_material_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> MaterialService:
    return MaterialService(db_session=db_session)


def _state_http_error(error: ProductStateError) -> HTTPException:
    return HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": str(error)},
    )


def get_scoped_material_service(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> MaterialService:
    service.owner_party_id = resolve_catalog_owner(db_session, subject)
    return service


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
        Depends(_CATALOG_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    keyword: str | None = None,
    category_id: str | None = None,
    brand_id: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> MaterialSearchResponse:
    return service.search_materials(
        tenant_id=subject.tenant_id,
        keyword=keyword,
        category_id=category_id,
        brand_id=brand_id,
        status=status,
        page=page,
        page_size=page_size,
    )


def get_su_material_service(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    service: Annotated[MaterialService, Depends(get_material_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> MaterialService:
    # 先校验供应商账号与主体仍处于启用状态；设计供应商通过校验后可浏览租户全库物料。
    owner_party_id = resolve_catalog_owner(db_session, subject)
    service.owner_party_id = (
        None if is_design_supplier_code_in(subject.roles) else owner_party_id
    )
    return service


@router.get(
    "/api/v1/su/materials",
    response_model=MaterialSearchResponse,
)
def search_su_materials(
    subject: Annotated[
        CurrentSubject,
        Depends(_CATALOG_READ),
    ],
    _client: Annotated[
        CurrentSubject,
        Depends(require_client_id("su-plugin")),
    ],
    service: Annotated[MaterialService, Depends(get_su_material_service)],
    keyword: str | None = None,
    category_id: str | None = None,
    brand_id: str | None = None,
    status: str | None = "active",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> MaterialSearchResponse:
    return service.search_materials(
        tenant_id=subject.tenant_id,
        keyword=keyword,
        category_id=category_id,
        brand_id=brand_id,
        status=status,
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
        Depends(_CATEGORY_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
) -> list[CategoryResponse]:
    return service.list_categories(subject.tenant_id)


@router.get(
    "/api/v1/supply/materials/categories/tree",
    response_model=CategoryTreeResponse,
)
def get_category_tree(
    subject: Annotated[
        CurrentSubject,
        Depends(_CATEGORY_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
        Depends(_CATEGORY_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> CategoryResponse:
    try:
        result = service.create_category(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error
    except CategoryHierarchyError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_CATEGORY_HIERARCHY",
                "message": str(error),
            },
        ) from error


@router.get(
    "/api/v1/supply/materials/categories/{category_id}",
    response_model=CategoryResponse,
)
def get_category(
    category_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_CATEGORY_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
        Depends(_CATEGORY_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> CategoryResponse:
    try:
        result = service.update_category(subject.tenant_id, category_id, data, subject)
        db.commit()
        return result
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error
    except CategoryHierarchyError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_CATEGORY_HIERARCHY",
                "message": str(error),
            },
        ) from error


@router.delete(
    "/api/v1/supply/materials/categories/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_category(
    category_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_CATEGORY_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
# Custom tag groups and tags
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/tag-groups",
    response_model=list[TagGroupResponse],
)
def list_tag_groups(
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
) -> list[TagGroupResponse]:
    return service.list_tag_groups(subject.tenant_id)


@router.post(
    "/api/v1/supply/materials/tag-groups",
    response_model=TagGroupResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_tag_group(
    data: TagGroupCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> TagGroupResponse:
    try:
        result = service.create_tag_group(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CODE_EXISTS", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/materials/tag-groups/{group_id}",
    response_model=TagGroupResponse,
)
def update_tag_group(
    group_id: str,
    data: TagGroupUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> TagGroupResponse:
    try:
        result = service.update_tag_group(subject.tenant_id, group_id, data, subject)
        db.commit()
        return result
    except TagGroupNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_GROUP_NOT_FOUND", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/materials/tag-groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_tag_group(
    group_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.delete_tag_group(subject.tenant_id, group_id, subject)
        db.commit()
    except TagGroupNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_GROUP_NOT_FOUND", "message": str(error)},
        ) from error
    except MaterialInUseError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MATERIAL_IN_USE", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/materials/tags",
    response_model=list[TagResponse],
)
def list_tags(
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    group_id: str | None = None,
    status: str | None = None,
) -> list[TagResponse]:
    return service.list_tags(subject.tenant_id, group_id=group_id, status=status)


@router.post(
    "/api/v1/supply/materials/tags",
    response_model=TagResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_tag(
    data: TagCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> TagResponse:
    try:
        result = service.create_tag(subject.tenant_id, data, subject)
        db.commit()
        return result
    except TagGroupNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_GROUP_NOT_FOUND", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/materials/tags/{tag_id}",
    response_model=TagResponse,
)
def update_tag(
    tag_id: str,
    data: TagUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> TagResponse:
    try:
        result = service.update_tag(subject.tenant_id, tag_id, data, subject)
        db.commit()
        return result
    except TagNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_NOT_FOUND", "message": str(error)},
        ) from error
    except TagGroupNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_GROUP_NOT_FOUND", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/materials/tags/{tag_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_tag(
    tag_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_TAG_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.delete_tag(subject.tenant_id, tag_id, subject)
        db.commit()
    except TagNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_NOT_FOUND", "message": str(error)},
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
        Depends(_BRAND_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    brand_party_id: str | None = None,
) -> list[BrandResponse]:
    return service.list_brands(subject.tenant_id, brand_party_id=brand_party_id)


@router.post(
    "/api/v1/supply/materials/brands",
    response_model=BrandResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_brand(
    data: BrandCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(_BRAND_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandResponse:
    result = service.create_brand(subject.tenant_id, data, subject)
    db.commit()
    return result


@router.get(
    "/api/v1/supply/materials/brands/{brand_id}",
    response_model=BrandResponse,
)
def get_brand(
    brand_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_BRAND_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
        Depends(_BRAND_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandResponse:
    try:
        result = service.update_brand(subject.tenant_id, brand_id, data, subject)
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
        Depends(_BRAND_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
        Depends(_PRODUCT_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    category_id: str | None = None,
    brand_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    tag_id: str | None = None,
    brand_party_id: str | None = None,
    approval_status: ProductApprovalStatus | None = None,
    import_batch_id: str | None = None,
) -> list[ProductResponse]:
    return service.list_products(
        tenant_id=subject.tenant_id,
        category_id=category_id,
        brand_id=brand_id,
        status=status,
        keyword=keyword,
        tag_id=tag_id,
        brand_party_id=brand_party_id,
        approval_status=approval_status,
        import_batch_id=import_batch_id,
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
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductResponse:
    try:
        result = service.create_product(subject.tenant_id, data, subject)
        db.commit()
        return result
    except (CategoryNotFoundError, BrandNotFoundError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "REFERENCE_NOT_FOUND",
                "message": str(error),
            },
        ) from error
    except TagNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_NOT_FOUND", "message": str(error)},
        ) from error
    except CategoryHierarchyError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_CATEGORY_HIERARCHY",
                "message": str(error),
            },
        ) from error
    except BrandRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "BRAND_REQUIRED", "message": str(error)},
        ) from error
    except PriceRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PRICE_REQUIRED", "message": str(error)},
        ) from error
    except ValidityRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "VALIDITY_REQUIRED", "message": str(error)},
        ) from error
    except InvalidValidityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_VALIDITY", "message": str(error)},
        ) from error


def _guess_image_mime(filename: str) -> str | None:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == "png":
        return "image/png"
    if ext in ("jpg", "jpeg"):
        return "image/jpeg"
    if ext == "webp":
        return "image/webp"
    return None


# ---------------------------------------------------------------------------
# Product import (p1-ext-01).  The literal paths must be registered BEFORE
# /api/v1/supply/materials/products/{product_id} so they are not captured as
# a product id.
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/materials/products/import/template",
    summary="下载产品导入模版",
    response_class=Response,
)
def download_product_import_template(
    subject: Annotated[CurrentSubject, Depends(_PRODUCT_READ)],
    _module: Annotated[None, Depends(require_module("material"))],
) -> Response:
    content = generate_product_import_template_zip()
    quoted_filename = quote("产品导入模版.zip")
    disposition = (
        f'attachment; filename="template.zip"; filename*=UTF-8\'\'{quoted_filename}'
    )
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": disposition,
            "Cache-Control": "no-cache",
        },
    )


@router.post(
    "/api/v1/supply/materials/products/import/preview",
    response_model=ProductImportPreviewResponse,
)
async def preview_product_import(
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    file: Annotated[UploadFile, File()],
) -> ProductImportPreviewResponse:
    # 分块读取并按上限截断:避免超大上传先把完整内容读入内存
    content = bytearray()
    remaining = MAX_IMPORT_FILE_BYTES + 1
    while remaining > 0:
        chunk = await file.read(min(65536, remaining))
        if not chunk:
            break
        content.extend(chunk)
        remaining -= len(chunk)
    try:
        parsed = parse_product_import(
            file.filename or "",
            bytes(content),
            require_price_and_validity=bool(service.owner_party_id),
        )
    except ImportParseError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "IMPORT_PARSE_FAILED", "message": str(error)},
        ) from error

    image_storage = ProductImageStorage()
    batch_id = str(uuid4())
    for row in parsed["rows"]:
        raw_bytes = row.pop("_raw_image_bytes", None)
        if raw_bytes:
            filename = row.get("image_filename") or "image.png"
            mime = _guess_image_mime(filename)
            try:
                png_bytes, _, _ = normalize_product_image(raw_bytes, mime)
                temp_key, preview_url = image_storage.save_temp_image(
                    subject.tenant_id, batch_id, png_bytes
                )
                row["temp_image_key"] = temp_key
                row["image_preview_url"] = preview_url
            except Exception as error:
                msg = f"图片处理失败：{error}"
                row["error"] = f"{row['error']}；{msg}" if row.get("error") else msg

    return ProductImportPreviewResponse(**parsed)


@router.post(
    "/api/v1/supply/materials/products/import",
    response_model=ProductImportResponse,
)
def import_products(
    data: ProductImportRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductImportResponse:
    result = service.import_products(
        subject.tenant_id, data.items, subject, source_filename=data.source_filename
    )
    db.commit()
    return result


# ---------------------------------------------------------------------------
# 导入来源批次与提审批次（须注册在 /api/v1/supply/materials/{sku_id} 之前）
# ---------------------------------------------------------------------------
def get_approval_service(
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> MaterialApprovalService:
    return MaterialApprovalService(db_session, service.owner_party_id)


@router.get(
    "/api/v1/supply/materials/import-batches",
    response_model=list[ImportBatchResponse],
)
def list_import_batches(
    subject: Annotated[CurrentSubject, Depends(_PRODUCT_WRITE)],
    service: Annotated[MaterialApprovalService, Depends(get_approval_service)],
    has_drafts: bool | None = None,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[ImportBatchResponse]:
    return service.list_import_batches(subject.tenant_id, has_drafts=has_drafts, limit=limit)


@router.get(
    "/api/v1/supply/materials/approval-batches",
    response_model=ApprovalBatchListResponse,
)
def list_approval_batches(
    subject: Annotated[CurrentSubject, Depends(_PRODUCT_WRITE)],
    service: Annotated[MaterialApprovalService, Depends(get_approval_service)],
    status_filter: Annotated[
        Literal["pending", "rejected", "approved", "partially_approved", "withdrawn"] | None,
        Query(alias="status"),
    ] = None,
    source_kind: ApprovalBatchSourceKind | None = None,
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> ApprovalBatchListResponse:
    return service.list_approval_batches(
        subject.tenant_id,
        subject,
        status=status_filter,
        source_kind=source_kind,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/api/v1/supply/materials/approval-batches/submit",
    response_model=ApprovalBatchResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_approval_batch(
    data: SubmitApprovalBatchRequest,
    subject: Annotated[CurrentSubject, Depends(_PRODUCT_WRITE)],
    service: Annotated[MaterialApprovalService, Depends(get_approval_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ApprovalBatchResponse:
    try:
        result = service.submit(subject.tenant_id, data, subject)
        db.commit()
        return result
    except ImportBatchNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "IMPORT_BATCH_NOT_FOUND", "message": str(error)},
        ) from error
    except ApprovalSubmitError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": str(error), "products": error.products},
        ) from error
    except WorkflowError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/materials/products/batch-category",
    response_model=ProductBatchCategoryResponse,
)
def batch_update_product_category(
    data: ProductBatchCategoryUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductBatchCategoryResponse:
    try:
        result = service.batch_update_product_category(subject.tenant_id, data, subject)
        db.commit()
        return result
    except CategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CATEGORY_NOT_FOUND", "message": str(error)},
        ) from error
    except CategoryHierarchyError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_CATEGORY_HIERARCHY",
                "message": str(error),
            },
        ) from error


@router.post(
    "/api/v1/supply/materials/products/batch-images",
    response_model=ProductBatchImagesResponse,
)
async def batch_upload_product_images(
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    file: Annotated[UploadFile, File()],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductBatchImagesResponse:
    content = bytearray()
    remaining = MAX_IMPORT_FILE_BYTES + 1
    while remaining > 0:
        chunk = await file.read(min(65536, remaining))
        if not chunk:
            break
        content.extend(chunk)
        remaining -= len(chunk)
    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={"code": "FILE_TOO_LARGE", "message": "上传文件不能超过 80 MiB"},
        )
    try:
        images = unpack_images_zip(bytes(content))
    except ImportParseError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "IMPORT_PARSE_FAILED", "message": str(error)},
        ) from error

    result = service.batch_upload_product_images(subject.tenant_id, images, subject)
    db.commit()
    return result


@router.get(
    "/api/v1/supply/materials/products/{product_id}",
    response_model=ProductResponse,
)
def get_product(
    product_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
) -> ProductResponse:
    try:
        return service._to_product_response(
            service._get_product_or_raise(product_id, subject.tenant_id)
        )
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/materials/products/{product_id}/image",
    response_model=ProductResponse,
)
def upload_product_image(
    product_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
    file: Annotated[UploadFile, File()],
) -> ProductResponse:
    try:
        # 权限和产品归属校验先于读取图片、创建存储客户端或写入对象。
        service.get_writable_product(product_id, subject.tenant_id)
        content = bytearray()
        remaining = MAX_PRODUCT_IMAGE_BYTES + 1
        while remaining > 0:
            chunk = file.file.read(min(65536, remaining))
            if not chunk:
                break
            content.extend(chunk)
            remaining -= len(chunk)
        if len(content) > MAX_PRODUCT_IMAGE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail={"code": "IMAGE_TOO_LARGE", "message": "产品图片不能超过 10 MiB"},
            )
        result = service.set_product_image(
            subject.tenant_id, product_id, bytes(content), file.content_type, subject,
        )
        db.commit()
        return result
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductStateError as error:
        raise _state_http_error(error) from error
    except ProductImageValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PRODUCT_IMAGE", "message": str(error)},
        ) from error
    except ProductImageStorageError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "IMAGE_STORAGE_FAILED", "message": str(error)},
        ) from error
    finally:
        file.file.close()


@router.patch(
    "/api/v1/supply/materials/products/{product_id}",
    response_model=ProductResponse,
)
def update_product(
    product_id: str,
    data: ProductUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProductResponse:
    try:
        result = service.update_product(subject.tenant_id, product_id, data, subject)
        db.commit()
        return result
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductStateError as error:
        raise _state_http_error(error) from error
    except (CategoryNotFoundError, BrandNotFoundError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "REFERENCE_NOT_FOUND",
                "message": str(error),
            },
        ) from error
    except TagNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TAG_NOT_FOUND", "message": str(error)},
        ) from error
    except CategoryHierarchyError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_CATEGORY_HIERARCHY",
                "message": str(error),
            },
        ) from error
    except BrandRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "BRAND_REQUIRED", "message": str(error)},
        ) from error
    except PriceRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PRICE_REQUIRED", "message": str(error)},
        ) from error
    except ValidityRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "VALIDITY_REQUIRED", "message": str(error)},
        ) from error
    except InvalidValidityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_VALIDITY", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/materials/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_product(
    product_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
    except ProductStateError as error:
        raise _state_http_error(error) from error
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
        Depends(_PRODUCT_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    product_id: str | None = None,
    status: str | None = None,
) -> list[SkuResponse]:
    try:
        return service.list_skus(
            tenant_id=subject.tenant_id,
            product_id=product_id,
            status=status,
        )
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/materials/skus",
    response_model=SkuResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_sku(
    data: SkuCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> SkuResponse:
    try:
        result = service.create_sku(subject.tenant_id, data, subject)
        db.commit()
        return result
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductStateError as error:
        raise _state_http_error(error) from error


@router.get(
    "/api/v1/supply/materials/skus/{sku_id}",
    response_model=SkuResponse,
)
def get_sku(
    sku_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
) -> SkuResponse:
    try:
        return SkuResponse.model_validate(service._get_sku_or_raise(sku_id, subject.tenant_id))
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
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> SkuResponse:
    try:
        result = service.update_sku(subject.tenant_id, sku_id, data, subject)
        db.commit()
        return result
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductStateError as error:
        raise _state_http_error(error) from error


@router.delete(
    "/api/v1/supply/materials/skus/{sku_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_sku(
    sku_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(_PRODUCT_WRITE),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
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
    except ProductStateError as error:
        raise _state_http_error(error) from error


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
        Depends(_CATALOG_READ),
    ],
    service: Annotated[MaterialService, Depends(get_scoped_material_service)],
) -> MaterialDetailResponse:
    try:
        return service.get_material_detail(subject.tenant_id, sku_id)
    except SkuNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SKU_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
