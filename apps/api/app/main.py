from contextlib import asynccontextmanager
from time import perf_counter

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from app.core.config import get_settings
from app.core.logging import bind_trace_id, log_event, new_trace_id, reset_trace_id
from app.core.metrics import get_metrics_snapshot, record_http_request
from app.core.readiness import check_readiness
from app.core.storage import (
    StorageBackendError,
    StorageObjectNotFoundError,
    StoragePathError,
    build_storage,
    normalize_storage_path,
)
from app.core.storage_signing import verify_storage_signature
from app.core.tenancy import (
    TenantResolutionError,
    resolve_miniapp_tenant_context,
    resolve_plan_web_tenant_context,
)
from app.db.schema_guard import require_current_structure_schema
from app.db.session import SessionLocal
from app.db.startup_lock import startup_seed_lock
from app.domains.admin.router import router as admin_router
from app.domains.ai_models.router import router as ai_models_router
from app.domains.appconfig.router import router as app_config_router
from app.domains.brand_party.router import router as brand_party_router
from app.domains.design_assets.router import router as design_assets_router
from app.domains.floorplans.admin_router import router as floorplans_admin_router
from app.domains.floorplans.router import router as floorplans_router
from app.domains.identity.organization_router import router as organization_router
from app.domains.identity.router import router as identity_router
from app.domains.identity.seed import seed_identity
from app.domains.leads.router import router as leads_router
from app.domains.material.router import router as material_router
from app.domains.material.seed import seed_default_material_catalog
from app.domains.material.workflow_handler import register_material_workflow_handler
from app.domains.ops_plan_layouts.admin_router import router as ops_plan_layouts_admin_router
from app.domains.ops_plan_layouts.router import router as ops_plan_layouts_router
from app.domains.plan_furniture.admin_router import router as plan_furniture_admin_router
from app.domains.plan_furniture.router import router as plan_furniture_router
from app.domains.plan_furniture.seed import seed_builtin_plan_furniture
from app.domains.plan_web.floorplan_router import router as plan_web_floorplan_router
from app.domains.plan_web.plan_router import router as plan_web_plan_router
from app.domains.plan_web.render_router import router as plan_web_render_router
from app.domains.plan_web.router import router as plan_web_router
from app.domains.projects.router import router as projects_router
from app.domains.quantity.router import router as quantity_router
from app.domains.quotas.router import router as quotas_router
from app.domains.rendering.router import router as rendering_router
from app.domains.styles.platform_router import router as platform_styles_router
from app.domains.styles.router import router as styles_router
from app.domains.styles.seed import seed_default_style_templates
from app.domains.support.router import router as support_router
from app.domains.users.router import router as users_router
from app.domains.workflow.router import router as workflow_router
from app.domains.workflow.seed import seed_workflow_defaults


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    db = SessionLocal()
    try:
        require_current_structure_schema(db)
        with startup_seed_lock(db.get_bind()):
            seed_identity(db, environment=settings.environment)
            resolve_miniapp_tenant_context(db, settings)
            if settings.plan_web_enabled:
                resolve_plan_web_tenant_context(db, settings)
            seed_default_material_catalog(db)
            seed_default_style_templates(db)
            seed_workflow_defaults(db)
            seed_builtin_plan_furniture(db)
            db.commit()
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="AI Interior Rendering API", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(TenantResolutionError)
    async def tenant_resolution_exception_handler(
        _request: Request,
        exc: TenantResolutionError,
    ) -> JSONResponse:
        log_event("tenant.resolution_failed", reason=str(exc))
        return JSONResponse(status_code=503, content={"detail": "服务暂不可用"})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def trace_id_middleware(request: Request, call_next) -> Response:
        trace_id = request.headers.get("X-Trace-Id") or new_trace_id()
        token = bind_trace_id(trace_id)
        started_at = perf_counter()
        status_code = 500
        error_code: str | None = None
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Trace-Id"] = trace_id
            return response
        except Exception as error:
            error_code = error.__class__.__name__
            raise
        finally:
            duration_ms = int((perf_counter() - started_at) * 1000)
            record_http_request()
            log_event(
                "http.request",
                duration_ms=duration_ms,
                error_code=error_code,
                method=request.method,
                path=request.url.path,
                status_code=status_code,
            )
            reset_trace_id(token)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "ai-interior-api"}

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        try:
            check_readiness()
        except Exception:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return {"status": "ready", "service": "ai-interior-api"}

    @app.get("/internal/metrics")
    def internal_metrics() -> dict:
        return get_metrics_snapshot()

    async def _build_storage_proxy(request: Request, path: str):
        try:
            safe_path = normalize_storage_path(path.lstrip("/"))
        except StoragePathError:
            return Response(status_code=404)

        qs = request.url.query or ""
        if not verify_storage_signature(request.url.path, qs, settings.jwt_secret_key):
            return Response(status_code=403)

        storage = build_storage(settings)
        try:
            opened = await anyio.to_thread.run_sync(storage.open_object, safe_path)
        except StorageObjectNotFoundError:
            return Response(status_code=404)
        except StorageBackendError:
            return Response(status_code=502)

        def _stream():
            try:
                yield from opened.body.iter_chunks(chunk_size=65536)
            finally:
                opened.body.close()

        headers = {
            "Content-Type": opened.content_type,
            "Cache-Control": "public, max-age=86400",
        }
        if opened.content_length is not None:
            headers["Content-Length"] = str(opened.content_length)

        return StreamingResponse(
            _stream(),
            headers=headers,
            media_type=opened.content_type,
        )

    @app.get("/storage/{path:path}")
    async def storage_proxy(request: Request, path: str):
        return await _build_storage_proxy(request, path)

    @app.get("/api/v1/storage/{path:path}")
    async def storage_proxy_v1(request: Request, path: str):
        return await _build_storage_proxy(request, path)

    app.include_router(identity_router)
    app.include_router(organization_router)
    app.include_router(users_router)
    app.include_router(quotas_router)
    app.include_router(floorplans_router)
    app.include_router(floorplans_admin_router)
    app.include_router(ops_plan_layouts_router)
    app.include_router(ops_plan_layouts_admin_router)
    app.include_router(material_router)
    app.include_router(brand_party_router)
    app.include_router(styles_router)
    app.include_router(platform_styles_router)
    app.include_router(rendering_router)
    app.include_router(quantity_router)
    app.include_router(projects_router)
    app.include_router(leads_router)
    app.include_router(support_router)
    app.include_router(app_config_router)
    app.include_router(ai_models_router)
    app.include_router(admin_router)
    app.include_router(design_assets_router)
    app.include_router(plan_furniture_admin_router)
    app.include_router(plan_furniture_router)
    app.include_router(plan_web_router)
    app.include_router(plan_web_floorplan_router)
    app.include_router(plan_web_plan_router)
    app.include_router(plan_web_render_router)
    app.include_router(workflow_router)
    register_material_workflow_handler()

    return app


app = create_app()
