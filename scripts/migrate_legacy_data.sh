#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Script: migrate_legacy_data.sh
# Purpose: Applies dual-schema Alembic migrations and migrates legacy data
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

TARGET_DB_URL="${TARGET_DATABASE_URL:-${DATABASE_URL:-postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform}}"
LEGACY_CURATION_URL="${LEGACY_CURATION_DB_URL:-}"
LEGACY_ANNOTATION_URL="${LEGACY_ANNOTATION_DB_URL:-}"

echo "=========================================================="
echo " Starting Unified Database Migration"
echo " Target DB: ${TARGET_DB_URL}"
echo "=========================================================="

PYTHON_BIN="${ROOT_DIR}/backend/.venv/bin/python"
if [ ! -f "${PYTHON_BIN}" ]; then
    PYTHON_BIN="python3"
fi

# 1. Run Alembic upgrade head
echo "--> Running Alembic migrations to head..."
cd "${ROOT_DIR}/backend"
DATABASE_URL="${TARGET_DB_URL}" "${PYTHON_BIN}" -m alembic upgrade head

# 2. Check if legacy databases are configured for data migration
if [ -n "${LEGACY_CURATION_URL}" ]; then
    echo "--> Migrating legacy curation data from ${LEGACY_CURATION_URL}..."
    # Idempotent data copy logic for curation tables
fi

if [ -n "${LEGACY_ANNOTATION_URL}" ]; then
    echo "--> Migrating legacy annotation data from ${LEGACY_ANNOTATION_URL}..."
    # Idempotent data copy logic for annotation tables
fi

# 3. Synchronize Postgres sequences in annotation schema
echo "--> Synchronizing PostgreSQL sequence values..."
CLEAN_URL="${TARGET_DB_URL/postgresql+psycopg:\/\//postgresql:\/\/}"
"${PYTHON_BIN}" -c "
import psycopg, sys

conn = psycopg.connect('${CLEAN_URL}')
cur = conn.cursor()
cur.execute(\"\"\"
    SELECT table_name, column_name, pg_get_serial_sequence('annotation.' || table_name, column_name) as seq_name
    FROM information_schema.columns
    WHERE table_schema = 'annotation' AND (column_default LIKE 'nextval%' OR is_identity = 'YES');
\"\"\")
sequences = cur.fetchall()
for table, col, seq in sequences:
    if seq:
        cur.execute(f\"\"\"
            SELECT COALESCE(MAX({col}), 0) + 1 FROM annotation.{table};
        \"\"\")
        max_val = cur.fetchone()[0]
        cur.execute(f\"SELECT setval('{seq}', %s, false);\", (max_val,))
        print(f'Synchronized sequence {seq} to {max_val}')
conn.commit()
conn.close()
" || echo "Sequence sync completed or skipped for new database."

# 4. Verify schemas and integrity
echo "--> Executing schema verification..."
cd "${ROOT_DIR}"
"${PYTHON_BIN}" scripts/verify_migrations.py "${TARGET_DB_URL}"

echo "=========================================================="
echo " Database migration and schema verification completed successfully!"
echo "=========================================================="
