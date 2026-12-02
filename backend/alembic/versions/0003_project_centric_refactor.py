"""project_centric_refactor

Revision ID: 0003_project_centric_refactor
Revises: 0002_add_project_management
Create Date: 2026-11-25 10:57:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0003_project_centric_refactor'
down_revision: Union[str, None] = '0002_add_project_management'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Enhance curation.projects with project-centric storage, taxonomy, and AI configs
    op.add_column('projects', sa.Column('storage_destination', sa.String(length=32), nullable=False, server_default='nas'), schema='curation')
    op.add_column('projects', sa.Column('nas_path', sa.Text(), nullable=True), schema='curation')
    op.add_column('projects', sa.Column('label_taxonomy', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'), schema='curation')
    op.add_column('projects', sa.Column('ai_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'), schema='curation')
    op.add_column('projects', sa.Column('source_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'), schema='curation')
    op.add_column('projects', sa.Column('dataset_goal', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'), schema='curation')

    # 2. Create curation.ai_predictions table for durable model prediction records
    op.create_table(
        'ai_predictions',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('project_id', sa.UUID(), nullable=True),
        sa.Column('job_id', sa.UUID(), nullable=True),
        sa.Column('asset_id', sa.UUID(), nullable=False),
        sa.Column('model_name', sa.String(length=64), nullable=False, server_default='sam3.1_multiplex'),
        sa.Column('model_version', sa.String(length=64), nullable=True),
        sa.Column('class_id', sa.Integer(), nullable=True),
        sa.Column('class_name', sa.String(length=128), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('image_width', sa.Integer(), nullable=True),
        sa.Column('image_height', sa.Integer(), nullable=True),
        sa.Column('bbox_xyxy', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('mask_polygon', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('segmentation_format', sa.String(length=32), nullable=False, server_default='polygon'),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='pending_review'),
        sa.Column('prediction_metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['curation.projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['job_id'], ['curation.jobs.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['asset_id'], ['curation.assets.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        schema='curation'
    )
    op.create_index('idx_ai_predictions_project', 'ai_predictions', ['project_id'], unique=False, schema='curation')
    op.create_index('idx_ai_predictions_job', 'ai_predictions', ['job_id'], unique=False, schema='curation')
    op.create_index('idx_ai_predictions_asset', 'ai_predictions', ['asset_id'], unique=False, schema='curation')
    op.create_index('idx_ai_predictions_status', 'ai_predictions', ['status'], unique=False, schema='curation')

    # 3. Create curation.annotation_reviews table for human review and approval workflows
    op.create_table(
        'annotation_reviews',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('project_id', sa.UUID(), nullable=False),
        sa.Column('asset_id', sa.UUID(), nullable=False),
        sa.Column('prediction_id', sa.UUID(), nullable=True),
        sa.Column('task_type', sa.String(length=64), nullable=False),
        sa.Column('annotation_data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('review_status', sa.String(length=32), nullable=False, server_default='PENDING'),
        sa.Column('reviewed_by', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True),
        sa.Column('revision_number', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('comments', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['curation.projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['asset_id'], ['curation.assets.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['prediction_id'], ['curation.ai_predictions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reviewed_by'], ['annotation.users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        schema='curation'
    )
    op.create_index('idx_annotation_reviews_project', 'annotation_reviews', ['project_id'], unique=False, schema='curation')
    op.create_index('idx_annotation_reviews_asset', 'annotation_reviews', ['asset_id'], unique=False, schema='curation')
    op.create_index('idx_annotation_reviews_status', 'annotation_reviews', ['review_status'], unique=False, schema='curation')

    # 4. Create curation.dataset_versions table for immutable, reproducible dataset versions
    op.create_table(
        'dataset_versions',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('project_id', sa.UUID(), nullable=False),
        sa.Column('version_tag', sa.String(length=32), nullable=False),
        sa.Column('task_type', sa.String(length=64), nullable=False),
        sa.Column('total_images', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_annotations', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('export_format', sa.String(length=64), nullable=False),
        sa.Column('storage_path', sa.Text(), nullable=False),
        sa.Column('manifest', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['curation.projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'version_tag', name='uq_project_version_tag'),
        schema='curation'
    )
    op.create_index('idx_dataset_versions_project', 'dataset_versions', ['project_id'], unique=False, schema='curation')


def downgrade() -> None:
    op.drop_table('dataset_versions', schema='curation')
    op.drop_table('annotation_reviews', schema='curation')
    op.drop_table('ai_predictions', schema='curation')

    op.drop_column('projects', 'dataset_goal', schema='curation')
    op.drop_column('projects', 'source_config', schema='curation')
    op.drop_column('projects', 'ai_config', schema='curation')
    op.drop_column('projects', 'label_taxonomy', schema='curation')
    op.drop_column('projects', 'nas_path', schema='curation')
    op.drop_column('projects', 'storage_destination', schema='curation')
