FROM python:3.12-slim

# Use Tencent Cloud APT mirror for faster downloads from mainland China
RUN sed -i 's|http://deb.debian.org|http://mirrors.tencentyun.com|g' /etc/apt/sources.list.d/debian.sources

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

# Tencent Cloud intranet PyPI mirror — free & fast from Tencent CVM
ENV PIP_INDEX_URL=https://mirrors.tencentyun.com/pypi/simple \
    UV_DEFAULT_INDEX=https://mirrors.tencentyun.com/pypi/simple

# Install Python dependencies
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN pip install uv && uv sync --frozen

COPY apps/api/ .

RUN chmod +x entrypoint.sh

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uv", "run", "gunicorn", "app.main:app", "-c", "gunicorn.conf.py"]
