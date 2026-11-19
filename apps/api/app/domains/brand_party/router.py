from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.brand_party.schemas import (
    BrandPartyAccountCreate,
    BrandPartyAccountCreatedResponse,
    BrandPartyAccountResponse,
    BrandPartyCreate,
    BrandPartyCreatedResponse,
    BrandPartyDetailResponse,
    BrandPartyResponse,
    BrandPartyUpdate,
    OwnSupplierResponse,
    PasswordResetResponse,
    SupplierAnalysisResponse,
)
from app.domains.brand_party.service import BrandPartyError, BrandPartyService
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_module,
    require_permission,
)

router = APIRouter(
    tags=["brand-party"],
    dependencies=[Depends(require_module("supplier"))],
)


def get_brand_party_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyService:
    return BrandPartyService(db_session)


@router.get(
    "/api/v1/supply/brand-parties",
    response_model=list[BrandPartyResponse],
)
def list_brand_parties(
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    keyword: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    supplier_category: str | None = None,
) -> list[BrandPartyResponse]:
    return service.list_parties(
        subject.tenant_id or "",
        keyword=keyword,
        status=status_filter,
        supplier_category=supplier_category,
    )


@router.post(
    "/api/v1/supply/brand-parties",
    response_model=BrandPartyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_brand_party(
    data: BrandPartyCreate,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyCreatedResponse:
    try:
        detail, password = service.create_party(subject.tenant_id or "", data, subject)
        db.commit()
    except BrandPartyError as error:
        raise _http_error(error) from error
    return BrandPartyCreatedResponse(**detail.model_dump(), initial_password=password)


@router.get(
    "/api/v1/supply/brand-parties/{party_id}/analysis",
    response_model=SupplierAnalysisResponse,
)
def analyze_brand_party(
    party_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
) -> SupplierAnalysisResponse:
    try:
        return service.analyze_party(subject.tenant_id or "", party_id)
    except BrandPartyError as error:
        raise _http_error(error) from error


@router.get(
    "/api/v1/supply/brand-parties/{party_id}",
    response_model=BrandPartyDetailResponse,
)
def get_brand_party(
    party_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
) -> BrandPartyDetailResponse:
    try:
        return service.get_party(subject.tenant_id or "", party_id)
    except BrandPartyError as error:
        raise _http_error(error) from error


@router.patch(
    "/api/v1/supply/brand-parties/{party_id}",
    response_model=BrandPartyDetailResponse,
)
def update_brand_party(
    party_id: str,
    data: BrandPartyUpdate,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyDetailResponse:
    try:
        result = service.update_party(subject.tenant_id or "", party_id, data, subject)
        db.commit()
        return result
    except BrandPartyError as error:
        raise _http_error(error) from error


@router.post(
    "/api/v1/supply/brand-parties/{party_id}/disable",
    response_model=BrandPartyDetailResponse,
)
def disable_brand_party(
    party_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyDetailResponse:
    return _set_party_status(service, db, subject, party_id, "disabled")


@router.post(
    "/api/v1/supply/brand-parties/{party_id}/enable",
    response_model=BrandPartyDetailResponse,
)
def enable_brand_party(
    party_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyDetailResponse:
    return _set_party_status(service, db, subject, party_id, "active")


@router.post(
    "/api/v1/supply/brand-parties/{party_id}/accounts",
    response_model=BrandPartyAccountCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_brand_party_account(
    party_id: str,
    data: BrandPartyAccountCreate,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyAccountCreatedResponse:
    try:
        account, password = service.add_account(subject.tenant_id or "", party_id, data, subject)
        db.commit()
    except BrandPartyError as error:
        raise _http_error(error) from error
    return BrandPartyAccountCreatedResponse(**account.model_dump(), initial_password=password)


@router.post(
    "/api/v1/supply/brand-parties/{party_id}/accounts/{account_id}/disable",
    response_model=BrandPartyAccountResponse,
)
def disable_brand_party_account(
    party_id: str,
    account_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyAccountResponse:
    return _set_account_status(service, db, subject, party_id, account_id, "disabled")


@router.post(
    "/api/v1/supply/brand-parties/{party_id}/accounts/{account_id}/enable",
    response_model=BrandPartyAccountResponse,
)
def enable_brand_party_account(
    party_id: str,
    account_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyAccountResponse:
    return _set_account_status(service, db, subject, party_id, account_id, "active")


@router.get(
    "/api/v1/supply/my-brand-party",
    response_model=OwnSupplierResponse,
)
def get_own_brand_party(
    subject: Annotated[
        CurrentSubject, Depends(require_permission("brand_party:account:own:manage"))
    ],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
) -> OwnSupplierResponse:
    try:
        return service.list_own_accounts(subject.tenant_id or "", subject.identity_user_id)
    except BrandPartyError as error:
        raise _http_error(error) from error


@router.post(
    "/api/v1/supply/my-brand-party/accounts",
    response_model=BrandPartyAccountCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_own_brand_party_account(
    data: BrandPartyAccountCreate,
    subject: Annotated[
        CurrentSubject, Depends(require_permission("brand_party:account:own:manage"))
    ],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyAccountCreatedResponse:
    try:
        account, password = service.add_own_account(subject.tenant_id or "", data, subject)
        db.commit()
    except BrandPartyError as error:
        raise _http_error(error) from error
    return BrandPartyAccountCreatedResponse(**account.model_dump(), initial_password=password)


@router.post(
    "/api/v1/supply/my-brand-party/accounts/{account_id}/disable",
    response_model=BrandPartyAccountResponse,
)
def disable_own_brand_party_account(
    account_id: str,
    subject: Annotated[
        CurrentSubject, Depends(require_permission("brand_party:account:own:manage"))
    ],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyAccountResponse:
    return _set_own_account_status(service, db, subject, account_id, "disabled")


@router.post(
    "/api/v1/supply/my-brand-party/accounts/{account_id}/enable",
    response_model=BrandPartyAccountResponse,
)
def enable_own_brand_party_account(
    account_id: str,
    subject: Annotated[
        CurrentSubject, Depends(require_permission("brand_party:account:own:manage"))
    ],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BrandPartyAccountResponse:
    return _set_own_account_status(service, db, subject, account_id, "active")


@router.post(
    "/api/v1/supply/my-brand-party/accounts/{account_id}/reset-password",
    response_model=PasswordResetResponse,
)
def reset_own_brand_party_password(
    account_id: str,
    subject: Annotated[
        CurrentSubject, Depends(require_permission("brand_party:account:own:manage"))
    ],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PasswordResetResponse:
    try:
        password = service.reset_own_password(subject.tenant_id or "", account_id, subject)
        db.commit()
    except BrandPartyError as error:
        raise _http_error(error) from error
    return PasswordResetResponse(initial_password=password)


@router.post(
    "/api/v1/supply/brand-parties/{party_id}/accounts/{account_id}/reset-password",
    response_model=PasswordResetResponse,
)
def reset_brand_party_password(
    party_id: str,
    account_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("brand_party:manage"))],
    service: Annotated[BrandPartyService, Depends(get_brand_party_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> PasswordResetResponse:
    try:
        password = service.reset_password(subject.tenant_id or "", party_id, account_id, subject)
        db.commit()
    except BrandPartyError as error:
        raise _http_error(error) from error
    return PasswordResetResponse(initial_password=password)


def _set_party_status(service, db, subject, party_id: str, next_status: str):
    try:
        result = service.set_party_status(subject.tenant_id or "", party_id, next_status, subject)
        db.commit()
        return result
    except BrandPartyError as error:
        raise _http_error(error) from error


def _set_own_account_status(service, db, subject, account_id: str, next_status: str):
    try:
        result = service.set_own_account_status(
            subject.tenant_id or "", account_id, next_status, subject
        )
        db.commit()
        return result
    except BrandPartyError as error:
        raise _http_error(error) from error


def _set_account_status(service, db, subject, party_id: str, account_id: str, next_status: str):
    try:
        result = service.set_account_status(
            subject.tenant_id or "", party_id, account_id, next_status, subject
        )
        db.commit()
        return result
    except BrandPartyError as error:
        raise _http_error(error) from error


def _http_error(error: BrandPartyError) -> HTTPException:
    status_code = status.HTTP_400_BAD_REQUEST
    if error.code in {"BRAND_PARTY_NOT_FOUND", "ACCOUNT_NOT_FOUND"}:
        status_code = status.HTTP_404_NOT_FOUND
    elif error.code in {"ACCOUNT_TAKEN", "BRAND_PARTY_DISABLED", "CANNOT_MANAGE_SELF"}:
        status_code = status.HTTP_409_CONFLICT
    elif error.code in {"OWN_PARTY_UNBOUND", "NOT_SUPPLIER_ADMIN"}:
        status_code = status.HTTP_403_FORBIDDEN
    return HTTPException(
        status_code=status_code,
        detail={"code": error.code, "message": str(error)},
    )
