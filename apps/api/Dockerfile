FROM python:3.12-slim

# Use Tencent Cloud APT mirror for faster downloads from mainland China
RUN sed -i 's|http://deb.debian.org|http://mirrors.tencentyun.com|g' /etc/apt/sources.list.d/debian.sources

# System dependencies for WeasyPrint (PDF export)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz0b \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    shared-mime-info \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python package index mirror.
# pypi.org is unreliable from mainland China hosts: pip/uv receive an empty index
# and fail with "No matching distribution found". The Docker *registry* mirror only
# accelerates base-image pulls, NOT Python packages — those need this. Placed after
# apt so the apt layer stays cached on rebuild. On Tencent Cloud you may switch to
# the free intranet mirror https://mirrors.tencentyun.com/pypi/simple for speed.
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple

# Install Python dependencies
COPY pyproject.toml uv.lock ./
RUN pip install uv && uv sync --frozen

COPY . .

RUN chmod +x entrypoint.sh

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uv", "run", "gunicorn", "app.main:app", "-c", "gunicorn.conf.py"]
