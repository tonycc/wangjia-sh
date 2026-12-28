from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.outbound_url import UnsafeOutboundUrlError
from app.db.session import get_db_session
from app.domains.ai_models.errors import (
    AiModelCapabilityError,
    AiModelDefaultConflictError,
    AiModelNameConflictError,
    AiModelNotFoundError,
    AiModelNotVerifiedError,
    AiModelSecretMissingError,
)
from app.domains.ai_models.presets import get_model_presets
from app.domains.ai_models.schemas import (
    AiModelCreate,
    AiModelDiscoverRequest,
    AiModelDiscoverResponse,
    AiModelPreset,
    AiModelResponse,
    AiModelTestResult,
    AiModelUpdate,
)
from app.domains.ai_models.service import AiModelService
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_module,
    require_permission,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin-ai-models"])
WriteSubject = Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))]
RenderModule = Annotated[CurrentSubject, Depends(require_module("render"))]


def get_ai_model_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> AiModelService:
    return AiModelService(db_session=db_session)


def _raise_http_error(error: Exception) -> None:
    if isinstance(error, AiModelNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    if isinstance(
        error,
        (
            AiModelDefaultConflictError,
            AiModelNameConflictError,
            AiModelNotVerifiedError,
        ),
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT) from error
    if isinstance(
        error,
        (
            UnsafeOutboundUrlError,
            ValueError,
            AiModelSecretMissingError,
            AiModelCapabilityError,
        ),
    ):
        # 透出校验消息(端点解析/能力错配等)——否则管理端只见哑 422 无从排查
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error) or None
        ) from error
    raise error


@router.get("/ai-model-presets", response_model=list[AiModelPreset])
def list_ai_model_presets(
    _subject: WriteSubject,
    _module: RenderModule,
) -> list[AiModelPreset]:
    return list(get_model_presets())


@router.get("/ai-models", response_model=list[AiModelResponse])
def list_ai_models(
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> list[AiModelResponse]:
    return service.list_models(tenant_id=subject.tenant_id)


@router.post(
    "/ai-models",
    response_model=AiModelResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_ai_model(
    body: AiModelCreate,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelResponse:
    try:
        return service.create_model(tenant_id=subject.tenant_id, data=body)
    except Exception as error:
        _raise_http_error(error)


@router.post("/ai-models/discover", response_model=AiModelDiscoverResponse)
def discover_ai_models(
    body: AiModelDiscoverRequest,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelDiscoverResponse:
    try:
        return service.discover_models(tenant_id=subject.tenant_id, data=body)
    except Exception as error:
        _raise_http_error(error)


@router.get("/ai-models/{model_id}", response_model=AiModelResponse)
def get_ai_model(
    model_id: str,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelResponse:
    try:
        return service.get_model(tenant_id=subject.tenant_id, model_id=model_id)
    except Exception as error:
        _raise_http_error(error)


@router.patch("/ai-models/{model_id}", response_model=AiModelResponse)
def update_ai_model(
    model_id: str,
    body: AiModelUpdate,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelResponse:
    try:
        return service.update_model(tenant_id=subject.tenant_id, model_id=model_id, data=body)
    except Exception as error:
        _raise_http_error(error)


@router.delete("/ai-models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ai_model(
    model_id: str,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> Response:
    try:
        service.delete_model(tenant_id=subject.tenant_id, model_id=model_id)
    except Exception as error:
        _raise_http_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/ai-models/{model_id}/test-connection", response_model=AiModelTestResult)
def test_ai_model_connection(
    model_id: str,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelTestResult:
    try:
        return service.test_connection(tenant_id=subject.tenant_id, model_id=model_id)
    except Exception as error:
        _raise_http_error(error)


@router.post("/ai-models/{model_id}/test-generation", response_model=AiModelTestResult)
def test_ai_model_generation(
    model_id: str,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelTestResult:
    try:
        return service.test_generation(tenant_id=subject.tenant_id, model_id=model_id)
    except Exception as error:
        _raise_http_error(error)


@router.post("/ai-models/{model_id}/set-default", response_model=AiModelResponse)
def set_default_ai_model(
    model_id: str,
    subject: WriteSubject,
    _module: RenderModule,
    service: Annotated[AiModelService, Depends(get_ai_model_service)],
) -> AiModelResponse:
    try:
        return service.set_default(tenant_id=subject.tenant_id, model_id=model_id)
    except Exception as error:
        _raise_http_error(error)
