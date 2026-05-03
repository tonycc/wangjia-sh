from fastapi import FastAPI

from app.core.config import get_settings


def create_app() -> FastAPI:
    get_settings()
    app = FastAPI(title="AI Interior Rendering API", version="0.1.0")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "ai-interior-api"}

    return app


app = create_app()
