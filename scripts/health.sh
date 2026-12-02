#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$ROOT_DIR"

echo "Checking Unified Platform health..."

RETRIES=30
DELAY=2

echo -n "Waiting for Gateway (http://localhost:8080/health)..."
for i in $(seq 1 $RETRIES); do
    if curl -s -f http://localhost:8080/health > /dev/null 2>&1; then
        echo " OK!"
        break
    fi
    if [ "$i" -eq "$RETRIES" ]; then
        echo " FAILED (timeout awaiting health endpoint)"
        docker compose ps
        exit 1
    fi
    echo -n "."
    sleep $DELAY
done

echo "Container status:"
docker compose ps
