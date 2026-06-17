# Local Development Setup

## Prerequisites

- Python 3.12+
- PostgreSQL 16 (or use Docker)
- Redis 7 (or use Docker)
- uv (Python package manager)

## Infrastructure (Docker)

Start PostgreSQL and Redis:

```bash
cd infra/docker
docker compose -f docker-compose.local.yml up -d
```

Optionally start MinIO for S3-compatible object storage:

```bash
docker compose -f docker-compose.local.yml --profile object-storage up -d
```

## Python Environment

```bash
cd apps/api
uv sync
```

## Database Migrations

```bash
cd apps/api
uv run alembic upgrade head
```

## Run the API

```bash
cd apps/api
uv run uvicorn app.main:app --reload
```

## Run Tests

```bash
cd apps/api
uv run pytest -q
```

## WeasyPrint (PDF Export)

WeasyPrint requires system libraries for PDF rendering.

### macOS

```bash
brew install pango cairo gdk-pixbuf libffi
```

For Chinese fonts, download Noto Sans CJK or use system fonts:

```bash
brew install font-noto-sans-cjk-sc
```

### Linux (Debian/Ubuntu)

```bash
sudo apt-get install -y \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b \
    libcairo2 libgdk-pixbuf-2.0-0 shared-mime-info \
    fonts-noto-cjk
```

If WeasyPrint system deps are not available, the WeasyPrint smoke test will
be skipped automatically via `pytest.importorskip("weasyprint")`.

## Environment Variables

Copy `apps/api/.env.example` to `apps/api/.env` and customize, or set:

```bash
export AI_INTERIOR_DATABASE_URL="postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
export AI_INTERIOR_REDIS_URL="redis://localhost:6379/0"
```
