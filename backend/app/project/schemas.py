"""Pydantic Schemas for Project Management Domain."""

from datetime import datetime
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class LabelTaxonomyItem(BaseModel):
    id: Optional[int] = None
    name: str
    synonyms: List[str] = Field(default_factory=list)
    prompts: List[str] = Field(default_factory=list)
    color: Optional[str] = None


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    project_code: Optional[str] = Field(None, max_length=32)
    description: Optional[str] = None
    task_type: str = Field("OBJECT_DETECTION", description="Task type (e.g. OBJECT_DETECTION, INSTANCE_SEGMENTATION, SEMANTIC_SEGMENTATION, CLASSIFICATION, OCR, KEYPOINT)")
    target_labels: List[str] = Field(default_factory=list, description="Target label taxonomy (simple list)")
    label_taxonomy: List[Dict[str, Any]] = Field(default_factory=list, description="Detailed label taxonomy items with synonyms/prompts")
    target_count: Optional[int] = Field(None, description="Target number of curated images (optional, allows any number)")
    storage_destination: str = Field("nas", description="'nas' or 'local'")
    nas_path: Optional[str] = Field(None, description="Path on NAS server")
    ai_config: Dict[str, Any] = Field(default_factory=dict, description="Project AI settings (SAM3 thresholds, VLM filters)")
    source_config: Dict[str, Any] = Field(default_factory=dict, description="Default data sourcing config")
    dataset_goal: Dict[str, Any] = Field(default_factory=dict, description="Dataset goal criteria (resolutions, quality standards)")


class ProjectUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    description: Optional[str] = None
    task_type: Optional[str] = None
    target_labels: Optional[List[str]] = None
    label_taxonomy: Optional[List[Dict[str, Any]]] = None
    target_count: Optional[int] = None
    storage_destination: Optional[str] = None
    nas_path: Optional[str] = None
    ai_config: Optional[Dict[str, Any]] = None
    source_config: Optional[Dict[str, Any]] = None
    dataset_goal: Optional[Dict[str, Any]] = None
    status: Optional[str] = None


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_code: str
    name: str
    description: Optional[str] = None
    task_type: str
    target_labels: List[str]
    label_taxonomy: List[Dict[str, Any]] = []
    target_count: int
    storage_destination: str = "nas"
    nas_path: Optional[str] = None
    ai_config: Dict[str, Any] = {}
    source_config: Dict[str, Any] = {}
    dataset_goal: Dict[str, Any] = {}
    status: str
    created_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    # Summary metrics
    total_jobs: int = 0
    curated_images_count: int = 0
    annotated_images_count: int = 0
    total_datasets: int = 0


class ProjectStatisticsResponse(BaseModel):
    project_id: uuid.UUID
    status: str
    target_count: int
    
    # Collection metrics
    total_jobs: int = 0
    active_jobs: int = 0
    completed_jobs: int = 0
    failed_jobs: int = 0
    total_discovered: int = 0
    total_downloaded: int = 0
    total_filtered_out: int = 0
    total_curated: int = 0

    # Annotation metrics
    total_datasets: int = 0
    total_assignments: int = 0
    total_annotation_items: int = 0
    items_pending: int = 0
    items_in_progress: int = 0
    items_submitted: int = 0
    items_approved: int = 0
    items_rejected: int = 0
    
    # Progress percentages
    collection_progress_pct: float = 0.0
    annotation_progress_pct: float = 0.0


class ProjectImageItem(BaseModel):
    asset_id: uuid.UUID
    job_id: uuid.UUID
    job_name: Optional[str] = None
    source_type: str
    source_url: Optional[str] = None
    file_path: str
    thumbnail_url: Optional[str] = None
    file_size_bytes: Optional[int] = 0
    width: Optional[int] = None
    height: Optional[int] = None
    status: str
    relevance_score: Optional[float] = None
    dedup_score: Optional[float] = None
    annotation_path: Optional[str] = None
    has_annotations: bool = False
    created_at: datetime


class ProjectImagesResponse(BaseModel):
    project_id: uuid.UUID
    items: List[ProjectImageItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class ProjectAssignmentCreateRequest(BaseModel):
    dataset_name: Optional[str] = None
    title: str = Field(..., min_length=2, max_length=255)
    annotator_user_id: int
    asset_ids: Optional[List[uuid.UUID]] = Field(None, description="Specific asset IDs to assign. If omitted, takes eligible curated assets.")
    max_items: Optional[int] = Field(50, ge=1, le=5000, description="Max items if asset_ids is not explicitly supplied")


class ProjectBatchCreateRequest(BaseModel):
    dataset_id: Optional[int] = None
    batch_title_prefix: str = Field("Batch", min_length=1, max_length=100)
    images_per_batch: int = Field(50, ge=1, le=5000, description="Individual batch size")
    max_images: Optional[int] = Field(None, ge=1, le=50000, description="Total images to assign to this annotator")
    asset_ids: Optional[List[uuid.UUID]] = Field(None, description="Selected asset IDs. If select_all_matching is True, this can be omitted.")
    select_all_matching: bool = Field(False, description="Whether to batch all eligible assets matching project/filters")
    status_filter: Optional[str] = None
    source_type: Optional[str] = None
    search: Optional[str] = None
    annotator_user_id: Optional[int] = Field(None, description="Target annotator user ID")


class BatchDistributionItem(BaseModel):
    batch_index: int
    batch_title: str
    assignment_id: int
    dataset_id: int
    image_count: int
    status: str
    annotator_id: Optional[int] = None
    annotator_username: Optional[str] = None


class ProjectBatchCreateResponse(BaseModel):
    project_id: uuid.UUID
    dataset_id: int
    dataset_name: str
    total_images_batched: int
    images_per_batch_requested: int
    total_batches_created: int
    batches: List[BatchDistributionItem]


class ProjectAssetEligibilitySummary(BaseModel):
    project_id: uuid.UUID
    total_assets: int
    eligible_assets: int
    assigned_assets: int
    completed_assets: int
    excluded_assets: int
    eligible_asset_ids: List[uuid.UUID]


class ProjectJobCreateRequest(BaseModel):
    name: Optional[str] = None
    query: Optional[str] = Field(None, description="Optional search query override. If omitted, automatically derived from project taxonomy.")
    sources: Optional[List[str]] = None
    target_count: Optional[int] = None
    config: Optional[Dict[str, Any]] = None


class ProjectJobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    name: str
    query: str
    status: str
    sources: List[str]
    target_count: int = 0
    total_discovered: int = 0
    total_downloaded: int = 0
    total_filtered_out: int = 0
    total_accepted: int = 0
    created_at: datetime
    updated_at: datetime


class ProjectDatasetSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: Optional[uuid.UUID] = None
    name: str
    title: Optional[str] = None
    description: Optional[str] = None
    remote_path: str
    project_status: str
    catalog_state: str
    file_count: int = 0
    assignment_count: int = 0
    created_at: datetime
    updated_at: datetime


class ProjectAssignmentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: Optional[uuid.UUID] = None
    dataset_id: int
    dataset_name: Optional[str] = None
    annotator_id: int
    annotator_username: Optional[str] = None
    requested_count: int
    allocated_count: int
    status: str
    pending_count: int = 0
    in_progress_count: int = 0
    completed_count: int = 0
    rejected_count: int = 0
    created_at: datetime
    updated_at: datetime


class ProjectReviewItemSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    assignment_id: int
    file_id: int
    ordinal: int
    file_path: str
    image_url: str
    item_state: str
    annotator_id: int
    annotator_username: Optional[str] = None
    submission_id: Optional[int] = None
    raw_content: Optional[str] = None
    validation_state: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ProjectReviewActionRequest(BaseModel):
    action: str = Field(..., description="APPROVE or REJECT")
    reason: Optional[str] = None


class DashboardGlobalMetricsResponse(BaseModel):
    total_projects: int = 0
    active_projects: int = 0
    total_jobs: int = 0
    active_jobs: int = 0
    total_assets_discovered: int = 0
    total_assets_curated: int = 0
    total_datasets: int = 0
    total_assignments: int = 0
    total_annotated_items: int = 0
    total_pending_review: int = 0
    active_annotators_count: int = 0
    nas_storage_status: str = "ONLINE"
    recent_projects: List[ProjectResponse] = []
    recent_activity: List[Dict[str, Any]] = []


# --- Project-Centric AI Prediction, Review, and Version Schemas ---

class AiPredictionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    job_id: Optional[uuid.UUID] = None
    asset_id: uuid.UUID
    model_name: str
    model_version: Optional[str] = None
    class_id: Optional[int] = None
    class_name: str
    confidence: float
    image_width: Optional[int] = None
    image_height: Optional[int] = None
    bbox_xyxy: Optional[List[float]] = None
    mask_polygon: Optional[List[Any]] = None
    segmentation_format: str = "polygon"
    status: str = "pending_review"
    prediction_metadata: Dict[str, Any] = {}
    created_at: datetime


class AnnotationReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    asset_id: uuid.UUID
    prediction_id: Optional[uuid.UUID] = None
    task_type: str
    annotation_data: Dict[str, Any]
    review_status: str
    reviewed_by: Optional[int] = None
    revision_number: int = 1
    comments: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class AnnotationReviewActionRequest(BaseModel):
    action: str = Field(..., description="APPROVE, REJECT, or EDIT")
    comments: Optional[str] = None
    annotation_data: Optional[Dict[str, Any]] = None


class DatasetVersionCreateRequest(BaseModel):
    version_tag: str = Field(..., min_length=1, max_length=32, description="e.g. v1.0, 2026.11.v1")
    export_format: str = Field("YOLO", description="YOLO, COCO, VOC, LABELME")
    description: Optional[str] = None


class DatasetVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    version_tag: str
    task_type: str
    total_images: int = 0
    total_annotations: int = 0
    export_format: str
    storage_path: str
    manifest: Dict[str, Any] = {}
    created_at: datetime


