"""add_project_management

Revision ID: 0002_add_project_management
Revises: 0001_initial_unified_schemas
Create Date: 2026-11-23 14:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0002_add_project_management'
down_revision: Union[str, None] = '0001_initial_unified_schemas'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create curation.projects table
    op.create_table(
        'projects',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('project_code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('task_type', sa.String(length=64), nullable=False, server_default='OBJECT_DETECTION'),
        sa.Column('target_labels', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('target_count', sa.Integer(), nullable=False, server_default='1000'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='DRAFT'),
        sa.Column('created_by', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['annotation.users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_code'),
        schema='curation'
    )
    op.create_index('idx_projects_status', 'projects', ['status'], unique=False, schema='curation')
    op.create_index('idx_projects_code', 'projects', ['project_code'], unique=False, schema='curation')

    # 2. Add project_id to curation.jobs
    op.add_column('jobs', sa.Column('project_id', sa.UUID(), nullable=True), schema='curation')
    op.create_foreign_key(
        'fk_jobs_project_id', 'jobs', 'projects',
        ['project_id'], ['id'],
        source_schema='curation', referent_schema='curation',
        ondelete='SET NULL'
    )
    op.create_index('idx_jobs_project_id', 'jobs', ['project_id'], unique=False, schema='curation')

    # 3. Add project_id to annotation.datasets
    op.add_column('datasets', sa.Column('project_id', sa.UUID(), nullable=True), schema='annotation')
    op.create_foreign_key(
        'fk_datasets_project_id', 'datasets', 'projects',
        ['project_id'], ['id'],
        source_schema='annotation', referent_schema='curation',
        ondelete='SET NULL'
    )
    op.create_index('idx_datasets_project_id', 'datasets', ['project_id'], unique=False, schema='annotation')


def downgrade() -> None:
    op.drop_index('idx_datasets_project_id', table_name='datasets', schema='annotation')
    op.drop_constraint('fk_datasets_project_id', 'datasets', schema='annotation', type_='foreignkey')
    op.drop_column('datasets', 'project_id', schema='annotation')

    op.drop_index('idx_jobs_project_id', table_name='jobs', schema='curation')
    op.drop_constraint('fk_jobs_project_id', 'jobs', schema='curation', type_='foreignkey')
    op.drop_column('jobs', 'project_id', schema='curation')

    op.drop_index('idx_projects_code', table_name='projects', schema='curation')
    op.drop_index('idx_projects_status', table_name='projects', schema='curation')
    op.drop_table('projects', schema='curation')
