FROM python:3.13-slim

WORKDIR /app

# Install system dependencies:
# - rclone, postgresql-client: for NAS sync worker and db management
# - ffmpeg, deno: for video frame extraction and YouTube scraping
# - libgl1, libglib2.0-0, libxcb1, libx11-xcb1: for opencv runtime
# - git, curl, ca-certificates: essential build & network tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    git \
    rclone \
    postgresql-client \
    ffmpeg \
    unzip \
    libgl1 \
    libglib2.0-0 \
    libxcb1 \
    libx11-xcb1 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh
ENV PATH="/usr/local/bin:${PATH}"

RUN pip install --no-cache-dir uv

ENV UV_HTTP_TIMEOUT=300

COPY pyproject.toml uv.lock* ./
COPY sam3 ./sam3
RUN uv sync --no-dev || uv pip install --system -e .

COPY app ./app
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
