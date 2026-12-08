import { apiFetch } from './client'

export interface Dataset {
  id: number
  name: string
  title?: string
  description?: string
  remote_name: string
  remote_path: string
  catalog_state: string
  project_status: string
  current_catalog_version?: string
  created_at: string
  updated_at: string
}

export interface DatasetDirectory {
  id: number
  dataset_id: number
  normalized_path: string
  parent_path?: string
  direct_image_count: number
  direct_json_count: number
  direct_txt_count: number
  direct_other_count: number
  recursive_image_count: number
  recursive_json_count: number
  recursive_txt_count: number
  recursive_other_count: number
}

export interface DatasetFile {
  id: number
  dataset_id: number
  normalized_path: string
  basename: string
  extension: string
  category: string
  size: number
  file_state: string
  created_at: string
}

export interface Assignment {
  id: number
  name?: string
  dataset_id: number
  dataset_name?: string
  assignee_id?: number
  annotator_id?: number
  assignee_username?: string
  status: string
  target_file_count?: number
  requested_count?: number
  allocated_count?: number
  completed_count?: number
  accepted_count?: number
  rejected_count?: number
  pending_review_count?: number
  ownership_generation: number
  created_at: string
  updated_at: string
}

export interface AssignmentItem {
  id: number
  assignment_id: number
  file_id: number
  ordinal?: number
  normalized_path?: string
  file_path?: string
  item_state?: string
  status?: string
  error?: string
  completed_at?: string
}

export interface ReviewItem {
  id: number
  assignment_id: number
  file_id: number
  annotator_id: number
  annotator_username?: string
  file_path: string
  reason: string
  status: string
  created_at: string
}

export interface SyncJobRecord {
  id: number
  job_type: string
  status: string
  payload: Record<string, unknown>
  attempts: number
  max_retries: number
  error?: string
  created_at: string
  updated_at: string
}

export interface AuditEventRecord {
  id: number
  user_id?: number
  username?: string
  action: string
  resource_type?: string
  resource_id?: string
  details?: Record<string, unknown>
  created_at: string
}

export interface UserRecord {
  id: number
  username: string
  role: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface HandoffStatus {
  job_id: string
  dataset_id?: number
  dataset_name?: string
  created_at?: string
}

export interface HandoffResult {
  status: string
  is_new: boolean
  dataset_id: number
  dataset_name: string
  job_id: string
  catalog_scan_job_id?: number
  message: string
}

// ==========================================
// API Methods
// ==========================================

export async function listDatasets(): Promise<Dataset[]> {
  return apiFetch<Dataset[]>('/api/v1/annotation/datasets')
}

export async function getDataset(id: number): Promise<Dataset> {
  return apiFetch<Dataset>(`/api/v1/annotation/datasets/${id}`)
}

export async function createDataset(payload: {
  name: string
  title?: string
  description?: string
  remote_name?: string
  remote_path: string
}): Promise<Dataset> {
  return apiFetch<Dataset>('/api/v1/annotation/datasets', {
    method: 'POST',
    body: payload,
  })
}

export async function triggerCatalogScan(datasetId: number): Promise<{ status: string; job_id: number }> {
  return apiFetch<{ status: string; job_id: number }>(`/api/v1/annotation/datasets/${datasetId}/scan`, {
    method: 'POST',
  })
}

export async function listDatasetDirectories(datasetId: number): Promise<DatasetDirectory[]> {
  return apiFetch<DatasetDirectory[]>(`/api/v1/annotation/datasets/${datasetId}/directories`)
}

export async function listDatasetFiles(datasetId: number, query?: { limit?: number; offset?: number; state?: string }): Promise<DatasetFile[]> {
  return apiFetch<DatasetFile[]>(`/api/v1/annotation/datasets/${datasetId}/files`, { query })
}

export async function listAssignments(): Promise<Assignment[]> {
  return apiFetch<Assignment[]>('/api/v1/annotation/assignments')
}

export async function getAssignment(id: number): Promise<Assignment & { items?: AssignmentItem[] }> {
  return apiFetch<Assignment & { items?: AssignmentItem[] }>(`/api/v1/annotation/assignments/${id}`)
}

export async function getAssignmentItems(id: number): Promise<AssignmentItem[]> {
  return apiFetch<AssignmentItem[]>(`/api/v1/annotation/assignments/${id}/items`)
}

export interface AssignmentItemAnnotationPayload {
  item_id: number
  assignment_id: number
  file_id: number
  file_path: string
  item_state: string
  error?: string | null
  annotation_json: {
    version?: string
    flags?: Record<string, unknown>
    shapes?: Array<{
      label?: string
      score?: number
      points?: number[][]
      shape_type?: string
      description?: string
      flags?: Record<string, unknown>
    }>
    imagePath?: string
    imageHeight?: number
    imageWidth?: number
  } | null
}

export async function getAssignmentItemAnnotation(
  assignmentId: number,
  itemId: number
): Promise<AssignmentItemAnnotationPayload> {
  return apiFetch<AssignmentItemAnnotationPayload>(
    `/api/v1/annotation/assignments/${assignmentId}/items/${itemId}/annotation`
  )
}

export async function fetchAssignmentImageBlobUrl(assignmentId: number, fileId: number): Promise<string> {
  const token = localStorage.getItem('nas_token') || ''
  const resp = await fetch(`/api/v1/annotation/assignments/${assignmentId}/images/${fileId}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!resp.ok) {
    throw new Error(`Failed to load image (HTTP ${resp.status})`)
  }
  const blob = await resp.blob()
  return URL.createObjectURL(blob)
}

export async function getDatasetEligibleCount(
  datasetId: number,
  scope = '',
  scopeType = 'RECURSIVE'
): Promise<{ dataset_id: number; scope: string; scope_type: string; eligible_count: number }> {
  return apiFetch(`/api/v1/annotation/datasets/${datasetId}/eligible-count`, {
    query: { scope, scope_type: scopeType },
  })
}

export async function createAssignment(payload: {
  dataset_id: number
  annotator_id: number
  requested_count: number
  directory_scope?: string
  scope_type?: string
  batch_size?: number
}): Promise<Assignment> {
  return apiFetch<Assignment>('/api/v1/annotation/assignments', {
    method: 'POST',
    body: payload,
  })
}

export async function cancelAssignment(id: number): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/assignments/${id}/cancel`, {
    method: 'POST',
  })
}

export async function pauseAssignment(id: number): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/assignments/${id}/pause`, {
    method: 'POST',
  })
}

export async function resumeAssignment(id: number): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/assignments/${id}/resume`, {
    method: 'POST',
  })
}

export async function approveAssignmentCompletion(id: number): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/assignments/${id}/approve-completion`, {
    method: 'POST',
  })
}

export async function denyAssignmentCompletion(id: number, reason?: string): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/assignments/${id}/deny-completion`, {
    method: 'POST',
    body: { reason: reason || 'Needs further review' },
  })
}

export interface AssignmentReviewSummary {
  assignment_id: number
  dataset_id: number
  dataset_name: string
  annotator_id: number
  annotator_username: string
  status: string
  total_assigned: number
  completed: number
  accepted: number
  rejected: number
  pending_review: number
}

export interface SubmissionReviewItem {
  item_id: number
  assignment_id: number
  dataset_id: number
  dataset_name: string
  annotator_id: number
  annotator_username: string
  file_id: number
  file_path: string
  item_state: string
  rejection_comment?: string | null
  submission_id?: number | null
  shapes_count: number
  labels: string[]
  submitted_at?: string | null
}

export async function getReviewSummary(
  assignmentId?: number,
  stateFilter?: string
): Promise<{ assignments: AssignmentReviewSummary[]; items: SubmissionReviewItem[] }> {
  return apiFetch('/api/v1/annotation/submissions/review-summary', {
    query: {
      ...(assignmentId !== undefined ? { assignment_id: assignmentId } : {}),
      ...(stateFilter ? { state_filter: stateFilter } : {}),
    },
  })
}

export async function decideItemReview(
  itemId: number,
  decision: 'ACCEPT' | 'REJECT' | 'DUMP',
  comment?: string
): Promise<{ status: string; item_id: number; item_state: string; assignment_status: string; comment?: string }> {
  return apiFetch(`/api/v1/annotation/submissions/reviews/${itemId}/decide`, {
    method: 'POST',
    body: { decision, comment },
  })
}

export async function dispatchRejectedToAnnotator(
  assignmentId: number
): Promise<{ status: string; assignment_id: number; annotator_id: number; dispatched_count: number; assignment_status: string }> {
  return apiFetch(`/api/v1/annotation/submissions/assignments/${assignmentId}/dispatch-rejected`, {
    method: 'POST',
  })
}

export async function listReviewQueue(): Promise<ReviewItem[]> {
  return apiFetch<ReviewItem[]>('/api/v1/annotation/submissions/reviews')
}

export async function decideReview(
  id: number,
  decision: 'APPROVED' | 'REJECTED',
  notes?: string
): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/reviews/${id}/decide`, {
    method: 'POST',
    body: { decision, notes },
  })
}

export async function listSyncJobs(): Promise<SyncJobRecord[]> {
  return apiFetch<SyncJobRecord[]>('/api/v1/annotation/jobs')
}

export async function retrySyncJob(id: number): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/v1/annotation/jobs/${id}/retry`, {
    method: 'POST',
  })
}

export async function listAuditEvents(): Promise<AuditEventRecord[]> {
  return apiFetch<AuditEventRecord[]>('/api/v1/annotation/audit')
}

export async function listUsers(): Promise<UserRecord[]> {
  return apiFetch<UserRecord[]>('/api/v1/users')
}

export async function createUser(payload: {
  username: string
  password: string
  role: string
}): Promise<UserRecord> {
  return apiFetch<UserRecord>('/api/v1/users', {
    method: 'POST',
    body: payload,
  })
}

export async function toggleUserActive(userId: number, isActive: boolean): Promise<UserRecord> {
  return apiFetch<UserRecord>(`/api/v1/users/${userId}`, {
    method: 'PATCH',
    body: { is_active: isActive },
  })
}

export async function deleteUser(userId: number): Promise<{ status: string; message: string }> {
  return apiFetch<{ status: string; message: string }>(`/api/v1/users/${userId}`, {
    method: 'DELETE',
  })
}

export interface DeviceRecord {
  id: number
  user_id: number
  username: string | null
  device_identifier: string
  name: string
  is_active: boolean
  last_seen_at: string | null
}

export async function listDevices(): Promise<DeviceRecord[]> {
  return apiFetch<DeviceRecord[]>('/api/v1/users/devices/list')
}

export async function deleteDevice(deviceId: number): Promise<{ status: string; message: string }> {
  return apiFetch<{ status: string; message: string }>(`/api/v1/users/devices/${deviceId}`, {
    method: 'DELETE',
  })
}

export async function downloadDesktopClient(): Promise<void> {
  const res = await fetch('/api/v1/users/desktop-client/download', {
    method: 'GET',
    credentials: 'include',
  })
  if (!res.ok) {
    let msg = `Download failed (${res.status})`
    try {
      const data = await res.json()
      if (data?.detail) msg = String(data.detail)
    } catch {
      // ignore non-json
    }
    throw new Error(msg)
  }
  const blob = await res.blob()
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'DataNexus-Annotator-Client.zip'
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.URL.revokeObjectURL(url)
}

export async function getHandoffStatus(jobId: string): Promise<HandoffStatus> {
  return apiFetch<HandoffStatus>(`/api/v1/handoff/jobs/${jobId}/status`)
}

export async function sendJobToAnnotation(jobId: string): Promise<HandoffResult> {
  return apiFetch<HandoffResult>(`/api/v1/handoff/jobs/${jobId}/send-to-annotation`, {
    method: 'POST',
  })
}
