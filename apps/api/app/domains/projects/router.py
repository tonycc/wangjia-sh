from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_client_id,
    require_module,
    require_permission,
    require_subject,
)
from app.domains.identity.org_scope import resolve_company_scope
from app.domains.material.errors import ProductExpiredError
from app.domains.projects.errors import (
    MaterialProductNotFoundError,
    ProjectCodeExistsError,
    ProjectNotFoundError,
    ProjectProductCodeExistsError,
    ProjectProductExistsError,
    ProjectProductNotFoundError,
)
from app.domains.projects.schemas import (
    DesignSupplierOption,
    ProductCatalogFilterOptionsResponse,
    ProductCatalogItemResponse,
    ProjectCodePreviewResponse,
    ProjectCreate,
    ProjectProductAdd,
    ProjectProductBatchAdd,
    ProjectProductCodeUpdate,
    ProjectProductResponse,
    ProjectResponse,
    ProjectUpdate,
)
from app.domains.projects.service import ProjectService

router = APIRouter(dependencies=[Depends(require_module("project"))])


def get_project_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_subject)],
) -> ProjectService:
    service = ProjectService(db_session)
    service.company_scope = resolve_company_scope(db_session, subject)
    return service


@router.get(
    "/api/v1/supply/projects",
    response_model=list[ProjectResponse],
)
def list_projects(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    keyword: str | None = Query(default=None),
) -> list[ProjectResponse]:
    return service.list_projects(subject.tenant_id, keyword)


@router.get(
    "/api/v1/supply/projects/next-code",
    response_model=ProjectCodePreviewResponse,
)
def preview_project_code(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> ProjectCodePreviewResponse:
    return service.preview_next_code(subject.tenant_id)


@router.get(
    "/api/v1/supply/projects/design-suppliers",
    response_model=list[DesignSupplierOption],
)
def list_project_design_suppliers(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> list[DesignSupplierOption]:
    return service.list_design_suppliers(subject.tenant_id)


@router.post(
    "/api/v1/supply/projects",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_project(
    data: ProjectCreate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:write")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProjectResponse:
    try:
        result = service.create_project(subject.tenant_id, data, subject)
        db.commit()
        return result
    except ProjectCodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_CODE_EXISTS", "message": str(error)},
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PROJECT", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/projects/{project_id}",
    response_model=ProjectResponse,
)
def get_project(
    project_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> ProjectResponse:
    try:
        return service.get_project(subject.tenant_id, project_id)
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/projects/{project_id}",
    response_model=ProjectResponse,
)
def update_project(
    project_id: str,
    data: ProjectUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:write")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProjectResponse:
    try:
        result = service.update_project(subject.tenant_id, project_id, data, subject)
        db.commit()
        return result
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PROJECT", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/projects/{project_id}/products",
    response_model=list[ProjectProductResponse],
)
def list_project_products(
    project_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    keyword: str | None = Query(default=None),
) -> list[ProjectProductResponse]:
    try:
        return service.list_project_products(subject.tenant_id, project_id, keyword)
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/projects/{project_id}/products/filter-options",
    response_model=ProductCatalogFilterOptionsResponse,
)
def list_project_product_filter_options(
    project_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> ProductCatalogFilterOptionsResponse:
    try:
        service.get_project(subject.tenant_id, project_id)
        return service.list_filter_options(subject.tenant_id)
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/projects/{project_id}/products/available",
    response_model=list[ProductCatalogItemResponse],
)
def list_available_project_products(
    project_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    keyword: str | None = Query(default=None),
    category_parent_name: str | None = Query(default=None),
    category_name: str | None = Query(default=None),
    brand_name: str | None = Query(default=None),
    tag_name: str | None = Query(default=None),
) -> list[ProductCatalogItemResponse]:
    try:
        return service.list_available_products(
            subject.tenant_id,
            project_id,
            keyword=keyword,
            category_parent_name=category_parent_name,
            category_name=category_name,
            brand_name=brand_name,
            tag_name=tag_name,
        )
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/projects/{project_id}/products",
    response_model=ProjectProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_project_product(
    project_id: str,
    data: ProjectProductAdd,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:write")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProjectProductResponse:
    try:
        result = service.add_project_product(subject.tenant_id, project_id, data, subject)
        db.commit()
        return result
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error
    except MaterialProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductExpiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PRODUCT_EXPIRED", "message": str(error)},
        ) from error
    except ProjectProductExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_PRODUCT_EXISTS", "message": str(error)},
        ) from error
    except ProjectProductCodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_PRODUCT_CODE_EXISTS", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/projects/{project_id}/products/batch",
    response_model=list[ProjectProductResponse],
    status_code=status.HTTP_201_CREATED,
)
def batch_add_project_products(
    project_id: str,
    data: ProjectProductBatchAdd,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:write")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> list[ProjectProductResponse]:
    try:
        result = service.add_project_products(subject.tenant_id, project_id, data.items, subject)
        db.commit()
        return result
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error
    except MaterialProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except ProductExpiredError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PRODUCT_EXPIRED", "message": str(error)},
        ) from error
    except ProjectProductExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_PRODUCT_EXISTS", "message": str(error)},
        ) from error
    except ProjectProductCodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_PRODUCT_CODE_EXISTS", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/projects/{project_id}/products/{project_product_id}",
    response_model=ProjectProductResponse,
)
def update_project_product_code(
    project_id: str,
    project_product_id: str,
    data: ProjectProductCodeUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:write")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ProjectProductResponse:
    try:
        result = service.update_project_product_code(
            subject.tenant_id,
            project_id,
            project_product_id,
            data.project_product_code,
            subject,
        )
        db.commit()
        return result
    except ProjectProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error
    except ProjectProductCodeExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PROJECT_PRODUCT_CODE_EXISTS", "message": str(error)},
        ) from error


@router.delete(
    "/api/v1/supply/projects/{project_id}/products/{project_product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_project_product(
    project_id: str,
    project_product_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:write")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        service.remove_project_product(
            subject.tenant_id,
            project_id,
            project_product_id,
            subject,
        )
        db.commit()
    except ProjectProductNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_PRODUCT_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# SU plugin dedicated read-only project routes
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/su/projects",
    response_model=list[ProjectResponse],
)
def list_su_projects(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    _client: Annotated[
        CurrentSubject,
        Depends(require_client_id("su-plugin")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    keyword: str | None = Query(default=None),
) -> list[ProjectResponse]:
    return service.list_projects(subject.tenant_id, keyword)


@router.get(
    "/api/v1/su/projects/{project_id}",
    response_model=ProjectResponse,
)
def get_su_project(
    project_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    _client: Annotated[
        CurrentSubject,
        Depends(require_client_id("su-plugin")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> ProjectResponse:
    try:
        return service.get_project(subject.tenant_id, project_id)
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/su/projects/{project_id}/products",
    response_model=list[ProjectProductResponse],
)
def list_su_project_products(
    project_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("project:read")),
    ],
    _client: Annotated[
        CurrentSubject,
        Depends(require_client_id("su-plugin")),
    ],
    service: Annotated[ProjectService, Depends(get_project_service)],
    keyword: str | None = Query(default=None),
) -> list[ProjectProductResponse]:
    try:
        return service.list_project_products(subject.tenant_id, project_id, keyword)
    except ProjectNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PROJECT_NOT_FOUND", "message": str(error)},
        ) from error
