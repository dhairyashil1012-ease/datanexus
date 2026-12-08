import { apiFetch } from '@/api/client'

export interface Project {
  id: string
  project_code: string
  name: string
  description: string | null
  task_type: string
  target_labels: string[]
  label_taxonomy?: Array<{ id?: number; name: string; synonyms?: string[]; prompts?: string[]; color?: string }>
  target_count: number
  storage_destination?: string
  nas_path?: string | null
  ai_config?: Record<string, any>
  source_config?: Record<string, any>
  dataset_goal?: Record<string, any>
  status: string
  created_by: number | null
  created_at: string
  updated_at: string
  total_jobs: number
  curated_images_count: number
  annotated_images_count: number
  total_datasets: number
  total_predictions?: number
  total_reviews?: number
  total_versions?: number
}

export interface ProjectStatistics {
  project_id: string
  status: string
  target_count: number
  total_jobs: number
  active_jobs: number
  completed_jobs: number
  failed_jobs: number
  total_discovered: number
  total_downloaded: number
  total_filtered_out: number
  total_curated: number
  total_datasets: number
  total_assignments: number
  total_annotation_items: number
  items_pending: number
  items_in_progress: number
  items_submitted: number
  items_approved: number
  items_rejected: number
  collection_progress_pct: number
  annotation_progress_pct: number
}

export interface ProjectImageItem {
  asset_id: string
  job_id: string
  job_name: string | null
  source_type: string
  source_url: string | null
  file_path: string
  thumbnail_url: string | null
  file_size_bytes: number
  width: number | null
  height: number | null
  status: string
  relevance_score: number | null
  dedup_score: number | null
  annotation_path?: string | null
  has_annotations?: boolean
  created_at: string
}

export interface ProjectImagesResponse {
  project_id: string
  items: ProjectImageItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export function listProjects(params?: { skip?: number; limit?: number }): Promise<Project[]> {
  return apiFetch<Project[]>('/api/v1/projects', { query: params })
}

export function getProject(id: string): Promise<Project> {
  return apiFetch<Project>(`/api/v1/projects/${id}`)
}

export function createProject(body: {
  name: string
  project_code?: string
  description?: string
  task_type?: string
  target_labels?: string[]
  label_taxonomy?: Array<{ id?: number; name: string; synonyms?: string[]; prompts?: string[]; color?: string }>
  target_count?: number
  storage_destination?: string
  nas_path?: string
  ai_config?: Record<string, any>
  source_config?: Record<string, any>
  dataset_goal?: Record<string, any>
}): Promise<Project> {
  return apiFetch<Project>('/api/v1/projects', {
    method: 'POST',
    body,
  })
}

export function updateProject(id: string, body: Partial<Project>): Promise<Project> {
  return apiFetch<Project>(`/api/v1/projects/${id}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteProject(id: string): Promise<void> {
  return apiFetch<void>(`/api/v1/projects/${id}`, {
    method: 'DELETE',
  })
}

export function getProjectStatistics(id: string): Promise<ProjectStatistics> {
  return apiFetch<ProjectStatistics>(`/api/v1/projects/${id}/statistics`)
}

export interface ProjectAssetEligibilitySummary {
  project_id: string
  total_assets: number
  eligible_assets: number
  assigned_assets: number
  completed_assets: number
  excluded_assets: number
  eligible_asset_ids: string[]
}

export interface BatchDistributionItem {
  batch_index: number
  title: string
  assignment_id: number
  dataset_id: number
  item_count: number
  annotator_id: number | null
  status: string
}

export interface ProjectBatchCreateResponse {
  project_id: string
  dataset_id: number
  dataset_name: string
  total_images_batched: number
  images_per_batch_requested: number
  total_batches_created: number
  batches: BatchDistributionItem[]
}

export function getProjectAssetEligibility(
  id: string,
  params?: { status?: string; source_type?: string; search?: string }
): Promise<ProjectAssetEligibilitySummary> {
  return apiFetch<ProjectAssetEligibilitySummary>(`/api/v1/projects/${id}/assets/eligibility`, {
    query: params,
  })
}

export function createDynamicProjectBatches(
  id: string,
  body: {
    images_per_batch: number
    max_images?: number
    batch_title_prefix?: string
    annotator_user_id?: number | null
    asset_ids?: string[]
    select_all_matching?: boolean
    status?: string
    source_type?: string
    search?: string
  }
): Promise<ProjectBatchCreateResponse> {
  return apiFetch<ProjectBatchCreateResponse>(`/api/v1/projects/${id}/batches`, {
    method: 'POST',
    body,
  })
}

export function getProjectImages(
  id: string,
  params?: { page?: number; page_size?: number; status?: string; source_type?: string; search?: string }
): Promise<ProjectImagesResponse> {
  return apiFetch<ProjectImagesResponse>(`/api/v1/projects/${id}/images`, { query: params })
}

export function createProjectAssignment(
  id: string,
  body: {
    title: string
    annotator_user_id: number
    asset_ids?: string[]
    max_items?: number
  }
): Promise<any> {
  return apiFetch<any>(`/api/v1/projects/${id}/assignments`, {
    method: 'POST',
    body,
  })
}

export function createProjectJob(
  id: string,
  body: {
    name?: string
    query?: string
    sources?: string[]
    target_count?: number
    config?: Record<string, any>
  }
): Promise<any> {
  return apiFetch<any>(`/api/v1/projects/${id}/jobs`, {
    method: 'POST',
    body,
  })
}


export interface ProjectJobItem {
  id: string
  project_id: string | null
  name: string
  query: string
  status: string
  sources: string[]
  target_count: number
  total_discovered: number
  total_downloaded: number
  total_filtered_out: number
  total_accepted: number
  created_at: string
  updated_at: string
}

export interface ProjectDatasetItem {
  id: number
  project_id: string | null
  name: string
  title: string | null
  description: string | null
  remote_path: string
  project_status: string
  catalog_state: string
  file_count: number
  assignment_count: number
  created_at: string
  updated_at: string
}

export interface ProjectAssignmentItem {
  id: number
  project_id: string | null
  dataset_id: number
  dataset_name: string | null
  annotator_id: number
  annotator_username: string | null
  requested_count: number
  allocated_count: number
  status: string
  pending_count: number
  in_progress_count: number
  completed_count: number
  rejected_count: number
  created_at: string
  updated_at: string
}

export interface ProjectReviewItem {
  id: number
  assignment_id: number
  file_id: number
  ordinal: number
  file_path: string
  image_url: string
  item_state: string
  annotator_id: number
  annotator_username: string | null
  submission_id: number | null
  raw_content: string | null
  validation_state: string | null
  created_at: string | null
  updated_at: string | null
}

export interface DashboardGlobalMetrics {
  total_projects: number
  active_projects: number
  total_jobs: number
  active_jobs: number
  total_assets_discovered: number
  total_assets_curated: number
  total_datasets: number
  total_assignments: number
  total_annotated_items: number
  total_pending_review: number
  active_annotators_count: number
  nas_storage_status: string
  recent_projects: Project[]
  recent_activity: Array<{
    id: number
    action: string
    resource_type: string
    resource_id: string
    user_id: number | null
    created_at: string | null
    details: any
  }>
}

export function listProjectJobs(projectId: string): Promise<ProjectJobItem[]> {
  return apiFetch<ProjectJobItem[]>(`/api/v1/projects/${projectId}/jobs`)
}

export function startProjectJob(projectId: string, jobId: string): Promise<{ id: string; status: string }> {
  return apiFetch<{ id: string; status: string }>(`/api/v1/projects/${projectId}/jobs/${jobId}/start`, {
    method: 'POST',
  })
}

export function pauseProjectJob(projectId: string, jobId: string): Promise<{ id: string; status: string }> {
  return apiFetch<{ id: string; status: string }>(`/api/v1/projects/${projectId}/jobs/${jobId}/pause`, {
    method: 'POST',
  })
}

export function resumeProjectJob(projectId: string, jobId: string): Promise<{ id: string; status: string }> {
  return apiFetch<{ id: string; status: string }>(`/api/v1/projects/${projectId}/jobs/${jobId}/resume`, {
    method: 'POST',
  })
}

export function cancelProjectJob(projectId: string, jobId: string): Promise<{ id: string; status: string }> {
  return apiFetch<{ id: string; status: string }>(`/api/v1/projects/${projectId}/jobs/${jobId}/cancel`, {
    method: 'POST',
  })
}

export function listProjectDatasets(projectId: string): Promise<ProjectDatasetItem[]> {
  return apiFetch<ProjectDatasetItem[]>(`/api/v1/projects/${projectId}/datasets`)
}

export function listProjectAssignments(projectId: string): Promise<ProjectAssignmentItem[]> {
  return apiFetch<ProjectAssignmentItem[]>(`/api/v1/projects/${projectId}/assignments`)
}

export function listProjectReviews(projectId: string, status?: string): Promise<ProjectReviewItem[]> {
  return apiFetch<ProjectReviewItem[]>(`/api/v1/projects/${projectId}/reviews`, {
    query: status ? { status } : undefined,
  })
}

export function reviewProjectItem(
  projectId: string,
  itemId: number,
  body: { action: 'APPROVE' | 'REJECT'; reason?: string }
): Promise<any> {
  return apiFetch<any>(`/api/v1/projects/${projectId}/reviews/${itemId}`, {
    method: 'POST',
    body,
  })
}

export interface AssignmentOverviewProject {
  project_id: string
  project_name: string
  total_images: number
  assigned_images: number
  unassigned_images: number
  annotators_count: number
  batches_count: number
  completed_images: number
  pending_review_images: number
  accepted_images: number
  rejected_images: number
}

export interface AssignmentOverviewAnnotator {
  annotator_id: number
  annotator_username: string
  project_id: string
  project_name: string
  total_assigned: number
  batches_count: number
  batches: Array<{
    assignment_id: number
    image_count: number
    status: string
    pending_review?: number
    updated_at?: string | null
  }>
  completed: number
  pending_review: number
  accepted: number
  rejected: number
  remaining_work: number
}

export interface AssignmentOverviewResponse {
  projects: AssignmentOverviewProject[]
  annotators: AssignmentOverviewAnnotator[]
}

export function getGlobalAssignmentOverview(): Promise<AssignmentOverviewResponse> {
  return apiFetch<AssignmentOverviewResponse>('/api/v1/projects/dashboard/assignment-overview')
}

export function getProjectAssignmentOverview(projectId: string): Promise<AssignmentOverviewResponse> {
  return apiFetch<AssignmentOverviewResponse>(`/api/v1/projects/${projectId}/assignment-overview`)
}

export function getDashboardGlobalMetrics(): Promise<DashboardGlobalMetrics> {
  return apiFetch<DashboardGlobalMetrics>('/api/v1/projects/dashboard/metrics')
}

export interface AiPrediction {
  id: string
  project_id: string | null
  job_id: string | null
  asset_id: string
  model_name: string
  model_version: string | null
  class_id: number | null
  class_name: string
  confidence: number
  image_width: number | null
  image_height: number | null
  bbox_xyxy: number[] | null
  mask_polygon: any[] | null
  segmentation_format: string
  status: string
  prediction_metadata: Record<string, any>
  created_at: string
}

export interface DatasetVersion {
  id: string
  project_id: string
  version_tag: string
  task_type: string
  total_images: number
  total_annotations: number
  export_format: string
  storage_path: string
  manifest: Record<string, any>
  created_at: string
}

export function listProjectPredictions(projectId: string, limit?: number, offset?: number): Promise<AiPrediction[]> {
  return apiFetch<AiPrediction[]>(`/api/v1/projects/${projectId}/predictions`, {
    query: { limit, offset },
  })
}

export function listProjectVersions(projectId: string): Promise<DatasetVersion[]> {
  return apiFetch<DatasetVersion[]>(`/api/v1/projects/${projectId}/versions`)
}

export function createProjectVersion(
  projectId: string,
  body: { version_tag: string; export_format: string; description?: string }
): Promise<DatasetVersion> {
  return apiFetch<DatasetVersion>(`/api/v1/projects/${projectId}/versions`, {
    method: 'POST',
    body,
  })
}

