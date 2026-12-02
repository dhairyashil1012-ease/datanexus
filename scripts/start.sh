#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$ROOT_DIR"

echo "=========================================================="
echo " Starting Unified Vision AI Data & Annotation Platform"
echo "=========================================================="

# Build frontend production bundle if not present
if [ ! -d "frontend/dist" ]; then
    echo "[1/3] Building frontend production bundle..."
    (cd frontend && npm run build)
fi

echo "[2/3] Starting Docker Compose stack..."
docker compose up -d --build

echo "[3/3] Awaiting services health..."
"$SCRIPT_DIR/health.sh"

echo "=========================================================="
echo " Unified Platform is UP and running!"
echo "   - Web UI: http://localhost (and http://localhost:8080)"
echo "   - API Docs: http://localhost/api/docs"
echo "   - Celery Flower: http://localhost/flower/"
echo "   - Annotator Desktop App SERVER_URL: http://localhost:8080"
echo "=========================================================="
