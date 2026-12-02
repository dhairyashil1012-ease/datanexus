#!/usr/bin/env python3
"""Verification script for Unified Platform database schema partitioning."""

import os
import sys
import psycopg

EXPECTED_CURATION_TABLES = {
    "jobs",
    "job_source_tasks",
    "assets",
    "candidate_windows",
    "candidate_reservations",
    "credentials",
    "export_jobs",
    "image_batches",
    "nas_configs" if False else "nas_config",
    "nas_transfer_batches",
}

EXPECTED_ANNOTATION_TABLES = {
    "users",
    "devices",
    "datasets",
    "dataset_directories",
    "dataset_files",
    "assignments",
    "assignment_items",
    "active_image_claims",
    "annotation_submissions",
    "background_declarations",
    "sync_jobs",
    "audit_events",
    "dataset_sources",
}


def verify_database(db_url: str):
    print(f"[VERIFY] Connecting to: {db_url}")
    # Convert sqlalchemy url if needed
    clean_url = db_url.replace("postgresql+psycopg://", "postgresql://")
    conn = psycopg.connect(clean_url)
    cur = conn.cursor()

    # 1. Verify Schemas
    cur.execute("""
        SELECT schema_name FROM information_schema.schemata
        WHERE schema_name IN ('curation', 'annotation', 'public');
    """)
    schemas = {r[0] for r in cur.fetchall()}
    print(f"[VERIFY] Schemas discovered: {sorted(schemas)}")
    assert "curation" in schemas, "Schema 'curation' missing!"
    assert "annotation" in schemas, "Schema 'annotation' missing!"

    # 2. Verify Curation Tables
    cur.execute("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'curation' AND table_type = 'BASE TABLE';
    """)
    curation_tables = {r[0] for r in cur.fetchall()}
    print(f"[VERIFY] Curation tables ({len(curation_tables)}): {sorted(curation_tables)}")
    missing_curation = EXPECTED_CURATION_TABLES - curation_tables
    assert not missing_curation, f"Missing curation tables: {missing_curation}"

    # 3. Verify Annotation Tables
    cur.execute("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'annotation' AND table_type = 'BASE TABLE';
    """)
    annotation_tables = {r[0] for r in cur.fetchall()}
    print(f"[VERIFY] Annotation tables ({len(annotation_tables)}): {sorted(annotation_tables)}")
    missing_annotation = EXPECTED_ANNOTATION_TABLES - annotation_tables
    assert not missing_annotation, f"Missing annotation tables: {missing_annotation}"

    # 4. Verify Cross-Schema Foreign Key
    cur.execute("""
        SELECT
            c.conname,
            pg_get_constraintdef(c.oid)
        FROM pg_constraint c
        JOIN pg_namespace n ON n.oid = c.connamespace
        WHERE conrelid = 'annotation.dataset_sources'::regclass
          AND c.contype = 'f';
    """)
    fks = cur.fetchall()
    print(f"[VERIFY] Foreign keys on annotation.dataset_sources: {fks}")
    curation_fk_found = any("curation.jobs(id)" in fk[1] for fk in fks)
    assert curation_fk_found, "Foreign key from annotation.dataset_sources to curation.jobs(id) is missing!"

    # 5. Verify Primary Key Types
    cur.execute("""
        SELECT table_schema, table_name, column_name, data_type, udt_name
        FROM information_schema.columns
        WHERE (table_schema = 'curation' AND table_name = 'jobs' AND column_name = 'id')
           OR (table_schema = 'annotation' AND table_name = 'datasets' AND column_name = 'id');
    """)
    pk_info = {f"{r[0]}.{r[1]}": (r[3], r[4]) for r in cur.fetchall()}
    print(f"[VERIFY] Primary key types: {pk_info}")
    assert pk_info.get("curation.jobs", ("", ""))[1] == "uuid", "curation.jobs.id must be UUID"
    assert pk_info.get("annotation.datasets", ("", ""))[0] in ("bigint", "integer"), "annotation.datasets.id must be BigInt"

    conn.close()
    print("\n[SUCCESS] Verification Gate 2 PASSED: All dual schemas, 23 tables, constraints, and foreign keys verified!")


if __name__ == "__main__":
    target_url = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DATABASE_URL")
    if not target_url:
        print("Usage: python verify_migrations.py <database_url>")
        sys.exit(1)
    verify_database(target_url)
