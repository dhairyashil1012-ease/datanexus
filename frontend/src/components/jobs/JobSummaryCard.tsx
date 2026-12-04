import { useState } from 'react'
import type { JobDetailResponse } from '@/api/types'
import { Card, CardContent } from '@/components/ui/card'
import { JobStatusBadge } from '@/components/jobs/JobStatusBadge'
import { JobProgressBar } from '@/components/jobs/JobProgressBar'
import { sourceTypeLabels, jobCompletionReasonLabels } from '@/lib/enumLabels'
import { formatDateTime } from '@/lib/dateFormat'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'
import { updateJobStorage } from '@/api/jobs'
import { Edit2Icon, HardDriveIcon, RefreshCwIcon } from 'lucide-react'

export function JobSummaryCard({
  job,
  onJobUpdated,
}: {
  job: JobDetailResponse
  onJobUpdated?: (updated: JobDetailResponse) => void
}) {
  const currentPath =
    job.nas_destination ||
    (job.config?.nas_storage_path as string | undefined) ||
    'Local storage (default)'

  const [dialogOpen, setDialogOpen] = useState(false)
  const [nasPathInput, setNasPathInput] = useState(
    (job.config?.nas_storage_path as string | undefined) ||
      job.nas_destination ||
      'ai_data_collection/data_automation/' + (job.name || job.query).toLowerCase().replace(/[^a-z0-9_-]+/g, '-')
  )
  const [saving, setSaving] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  async function handleSaveStorage() {
    setSaving(true)
    setErrorMsg(null)
    try {
      const updated = await updateJobStorage(job.id, {
        nas_storage_path: nasPathInput.trim(),
        sync_now: true,
      })
      if (onJobUpdated) {
        onJobUpdated(updated)
      }
      setDialogOpen(false)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update storage destination')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <Card>
        <CardContent className="flex flex-col gap-4">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex flex-col gap-1">
              <h2 className="text-lg font-semibold">{job.name || job.query}</h2>
              {job.name && <p className="text-sm text-muted-foreground">{job.query}</p>}
            </div>
            <JobStatusBadge status={job.status} sourceTasks={job.source_tasks} />
          </div>

          <JobProgressBar job={job} />

          <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-4">
            <Field
              label="Sources"
              value={job.sources
                .map((s) => sourceTypeLabels[s as keyof typeof sourceTypeLabels] ?? s)
                .join(', ')}
            />
            <Field label="Rejected" value={String(job.rejected_count)} />
            <Field label="Duplicates" value={String(job.duplicate_count)} />
            <div className="flex flex-col gap-0.5">
              <span className="text-xs text-muted-foreground">NAS Destination</span>
              <div className="flex items-center gap-1.5 font-medium">
                <span className="truncate max-w-[180px]" title={currentPath}>
                  {currentPath}
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-5 w-5 text-muted-foreground hover:text-foreground"
                  onClick={() => {
                    setErrorMsg(null)
                    setDialogOpen(true)
                  }}
                  title="Change NAS Storage Destination"
                >
                  <Edit2Icon className="h-3 w-3" />
                </Button>
              </div>
            </div>
            <Field
              label="Deadline"
              value={job.deadline_at ? formatDateTime(job.deadline_at) : 'None'}
            />
            <Field label="Created" value={formatDateTime(job.created_at)} />
            <Field label="Started" value={job.started_at ? formatDateTime(job.started_at) : '—'} />
            <Field label="Completed" value={job.completed_at ? formatDateTime(job.completed_at) : '—'} />
            <Field
              label="Completion reason"
              value={job.completion_reason ? jobCompletionReasonLabels[job.completion_reason] : '—'}
            />
          </div>

          {job.error_message && (
            <p className="rounded-md border border-line-red bg-red-lightest p-2 text-sm text-red-text">
              {job.error_message}
            </p>
          )}
        </CardContent>
      </Card>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <HardDriveIcon className="h-5 w-5 text-primary" />
              Configure NAS Storage Destination
            </DialogTitle>
            <DialogDescription>
              Specify the remote path on the connected SFTP/NAS server where collected images and
              manifests are uploaded and stored.
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col gap-3 py-2">
            <label className="text-sm font-medium">NAS Remote Path</label>
            <Input
              value={nasPathInput}
              onChange={(e) => setNasPathInput(e.target.value)}
              placeholder="e.g. ai_data_collection/data_automation/ball"
            />
            <p className="text-xs text-muted-foreground">
              Default collection folder:{' '}
              <code className="rounded bg-muted px-1 py-0.5 text-xs font-mono">
                ai_data_collection/data_automation
              </code>
            </p>
            {errorMsg && (
              <p className="rounded border border-line-red bg-red-lightest p-2 text-xs text-red-text">{errorMsg}</p>
            )}
          </div>

          <DialogFooter className="flex sm:justify-between items-center">
            <Button variant="outline" onClick={() => setDialogOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button onClick={handleSaveStorage} disabled={saving || !nasPathInput.trim()}>
              {saving ? (
                <>
                  <RefreshCwIcon className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  Updating & Syncing...
                </>
              ) : (
                'Save & Sync to NAS'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="font-medium">{value}</span>
    </div>
  )
}
