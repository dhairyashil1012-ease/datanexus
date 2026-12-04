"""production_hardening

Revision ID: 0004_production_hardening
Revises: 0003_project_centric_refactor
Create Date: 2026-12-04 06:00:00.000000

Adds:
1. Composite index ix_assets_source_type_item_id on curation.assets (source_type, source_item_id)
   for O(1) project-wide pre-download duplicate checks.
2. ON DELETE SET NULL on nullable user FKs in annotation.audit_events and annotation.background_declarations.
3. Safe closure of historical non-terminal candidate_windows and candidate_reservations belonging to
   already-terminal jobs (completed, completed_partial, cancelled, failed).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004_production_hardening"
down_revision: Union[str, None] = "0003_project_centric_refactor"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_assets_source_type_item_id",
        "assets",
        ["source_type", "source_item_id"],
        unique=False,
        schema="curation",
        if_not_exists=True,
    )

    op.drop_constraint(
        "fk_audit_events_user_id_users",
        "audit_events",
        schema="annotation",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_audit_events_user_id_users",
        "audit_events",
        "users",
        ["user_id"],
        ["id"],
        source_schema="annotation",
        referent_schema="annotation",
        ondelete="SET NULL",
    )

    op.drop_constraint(
        "fk_background_declarations_approved_by_users",
        "background_declarations",
        schema="annotation",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_background_declarations_approved_by_users",
        "background_declarations",
        "users",
        ["approved_by"],
        ["id"],
        source_schema="annotation",
        referent_schema="annotation",
        ondelete="SET NULL",
    )

    # Close historical non-terminal windows and open/staged reservations on already-terminal jobs
    op.execute(
        """
        UPDATE curation.candidate_windows w
        SET status = 'COMPLETED',
            completed_at = COALESCE(w.completed_at, now()),
            updated_at = now()
        FROM curation.jobs j
        WHERE w.job_id = j.id
          AND j.status IN ('completed', 'completed_partial', 'cancelled', 'failed')
          AND w.status NOT IN ('COMPLETED', 'LOCAL_FALLBACK');
        """
    )
    op.execute(
        """
        UPDATE curation.candidate_reservations r
        SET status = CASE
                WHEN j.status IN ('completed', 'completed_partial') THEN 'COMPLETED'
                ELSE 'CANCELLED'
            END,
            updated_at = now()
        FROM curation.jobs j
        WHERE r.job_id = j.id
          AND j.status IN ('completed', 'completed_partial', 'cancelled', 'failed')
          AND r.status IN ('RESERVED', 'ACQUIRING', 'STAGED');
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_background_declarations_approved_by_users",
        "background_declarations",
        schema="annotation",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_background_declarations_approved_by_users",
        "background_declarations",
        "users",
        ["approved_by"],
        ["id"],
        source_schema="annotation",
        referent_schema="annotation",
    )

    op.drop_constraint(
        "fk_audit_events_user_id_users",
        "audit_events",
        schema="annotation",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_audit_events_user_id_users",
        "audit_events",
        "users",
        ["user_id"],
        ["id"],
        source_schema="annotation",
        referent_schema="annotation",
    )

    op.drop_index(
        "ix_assets_source_type_item_id",
        table_name="assets",
        schema="curation",
        if_exists=True,
    )
