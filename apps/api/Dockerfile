FROM python:3.12-slim

# System dependencies for WeasyPrint (PDF export)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz0b \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    shared-mime-info \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-cache --no-dev

# Dependencies are frozen into the image; runtime commands must not contact package indexes.
ENV UV_NO_SYNC=1

COPY apps/api/ .

RUN chmod +x entrypoint.sh

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uv", "run", "gunicorn", "app.main:app", "-c", "gunicorn.conf.py"]
