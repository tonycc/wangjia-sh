from fastapi import FastAPI

from app.core.config import get_settings
from app.domains.floorplans.router import router as floorplans_router
from app.domains.leads.router import router as leads_router
from app.domains.quotas.router import router as quotas_router
from app.domains.rendering.router import router as rendering_router
from app.domains.styles.router import router as styles_router
from app.domains.users.router import router as users_router


def create_app() -> FastAPI:
    get_settings()
    app = FastAPI(title="AI Interior Rendering API", version="0.1.0")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "ai-interior-api"}

    app.include_router(users_router)
    app.include_router(quotas_router)
    app.include_router(floorplans_router)
    app.include_router(styles_router)
    app.include_router(rendering_router)
    app.include_router(leads_router)

    return app


app = create_app()
