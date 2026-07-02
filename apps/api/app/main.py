from contextlib import asynccontextmanager
from time import perf_counter

import anyio
import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from app.core.config import get_settings
from app.core.logging import bind_trace_id, log_event, new_trace_id, reset_trace_id
from app.core.metrics import get_metrics_snapshot, record_http_request
from app.core.readiness import check_readiness
from app.core.storage import StoragePathError, normalize_storage_path
from app.db.session import SessionLocal
from app.domains.admin.router import router as admin_router
from app.domains.ai_models.router import router as ai_models_router
from app.domains.appconfig.router import router as app_config_router
from app.domains.floorplans.router import router as floorplans_router
from app.domains.identity.router import router as identity_router
from app.domains.identity.seed import seed_identity
from app.domains.leads.router import router as leads_router
from app.domains.material.router import router as material_router
from app.domains.quantity.router import router as quantity_router
from app.domains.quotas.router import router as quotas_router
from app.domains.rendering.router import router as rendering_router
from app.domains.styles.router import router as styles_router
from app.domains.users.router import router as users_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    db = SessionLocal()
    try:
        seed_identity(db, environment=settings.environment)
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="AI Interior Rendering API", version="0.1.0", lifespan=lifespan)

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

    async def _build_storage_proxy(path: str):
        """Proxy a storage path through to the configured S3/MinIO backend."""
        try:
            safe_path = normalize_storage_path(path.lstrip("/"))
        except StoragePathError:
            return Response(status_code=404)

        minio_url = (
            f"{settings.object_storage_endpoint_url}"
            f"/{settings.object_storage_bucket}"
            f"/{safe_path}"
        )

        def _fetch():
            client = httpx.Client(timeout=30)
            resp = client.send(client.build_request("GET", minio_url), stream=True)
            return resp

        try:
            upstream = await anyio.to_thread.run_sync(_fetch)
        except httpx.RequestError:
            return Response(status_code=502)

        if upstream.status_code == 404:
            upstream.close()
            return Response(status_code=404)

        async def _stream():
            try:
                for chunk in upstream.iter_bytes(chunk_size=65536):
                    yield chunk
            finally:
                upstream.close()

        return StreamingResponse(
            _stream(),
            status_code=upstream.status_code,
            headers={
                "Content-Type": upstream.headers.get("Content-Type", "application/octet-stream"),
                "Cache-Control": "public, max-age=86400",
            },
            media_type=upstream.headers.get("Content-Type"),
        )

    @app.get("/storage/{path:path}")
    async def storage_proxy(path: str):
        return await _build_storage_proxy(path)

    @app.get("/api/v1/storage/{path:path}")
    async def storage_proxy_v1(path: str):
        return await _build_storage_proxy(path)

    app.include_router(identity_router)
    app.include_router(users_router)
    app.include_router(quotas_router)
    app.include_router(floorplans_router)
    app.include_router(material_router)
    app.include_router(styles_router)
    app.include_router(rendering_router)
    app.include_router(quantity_router)
    app.include_router(leads_router)
    app.include_router(app_config_router)
    app.include_router(ai_models_router)
    app.include_router(admin_router)

    return app


app = create_app()
