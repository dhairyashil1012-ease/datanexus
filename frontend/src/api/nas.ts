import { apiFetch } from '@/api/client'
import type {
  NasConfig,
  NasConfigInput,
  NasFoldersResponse,
  NasStatus,
  NasTestResult,
  NasTransferInput,
  NasTransferResult,
  NasVerifyFolderResponse,
} from '@/api/types'

export function getNasStatus(): Promise<NasStatus> {
  return apiFetch<NasStatus>('/curation/nas/status')
}

export function getNasConfig(): Promise<NasConfig> {
  return apiFetch<NasConfig>('/curation/nas/config')
}

export function saveNasConfig(payload: NasConfigInput): Promise<NasConfig> {
  return apiFetch<NasConfig>('/curation/nas/config', { method: 'PUT', body: payload })
}

export function deleteNasConfig(): Promise<void> {
  return apiFetch<void>('/curation/nas/config', { method: 'DELETE' })
}

/** Tests the given (possibly unsaved) values, or tests the saved configuration if omitted.
 * A failed connection comes back as `ok: false` with a message, not as an HTTP error. */
export function testNasConnection(payload?: NasConfigInput): Promise<NasTestResult> {
  return apiFetch<NasTestResult>('/curation/nas/test', { method: 'POST', body: payload })
}

/** Explores directories on the connected NAS in a single connection session. */
export function listNasFolders(path?: string): Promise<NasFoldersResponse> {
  return apiFetch<NasFoldersResponse>('/curation/nas/folders', {
    query: path ? { path } : undefined,
  })
}

/** Verifies whether a specific folder path exists on the NAS in a single connection session. */
export function verifyNasFolder(folderPath: string): Promise<NasVerifyFolderResponse> {
  return apiFetch<NasVerifyFolderResponse>('/curation/nas/verify-folder', {
    method: 'POST',
    body: { folder_path: folderPath },
  })
}

/** Transfers/copies images between NAS and local storage in a single connection session. */
export function transferNasImages(payload: NasTransferInput): Promise<NasTransferResult> {
  return apiFetch<NasTransferResult>('/curation/nas/transfer', { method: 'POST', body: payload })
}

/** Creates a folder on the connected NAS. */
export function createNasFolder(folderPath: string): Promise<{ success: boolean; path: string; message: string }> {
  return apiFetch<{ success: boolean; path: string; message: string }>('/curation/nas/create-folder', {
    method: 'POST',
    body: { folder_path: folderPath },
  })
}

/** Tests read and write access on a specific NAS folder path. */
export function testNasAccess(folderPath: string = ''): Promise<{ read_access: boolean; write_access: boolean; message: string }> {
  return apiFetch<{ read_access: boolean; write_access: boolean; message: string }>('/curation/nas/test-access', {
    method: 'POST',
    body: { folder_path: folderPath },
  })
}
