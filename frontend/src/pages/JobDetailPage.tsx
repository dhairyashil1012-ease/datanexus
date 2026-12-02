import { useState, useEffect } from 'react'
import { Link, useParams, useLocation, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'

import { Topbar } from '@/components/layout/Topbar'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { ConnectionStatusBadge } from '@/components/layout/ConnectionStatusBadge'
import { JobSummaryCard } from '@/components/jobs/JobSummaryCard'
import { JobSourceTaskTable } from '@/components/jobs/JobSourceTaskTable'
import { JobPhaseBanner } from '@/components/jobs/JobPhaseBanner'
import { JobControlBar } from '@/components/jobs/JobControlBar'
import { JobEventLog } from '@/components/jobs/JobEventLog'
import { DeleteJobDialog } from '@/components/jobs/DeleteJobDialog'
import { EditJobDialog } from '@/components/jobs/EditJobDialog'
import { useJob } from '@/hooks/useJob'
import { useJobProgress } from '@/hooks/useJobProgress'
import { useJobProgressSocket } from '@/hooks/useJobProgressSocket'
import { getJobActions } from '@/lib/transitions'
import { JOB_TERMINAL_STATUSES } from '@/api/types'
import { getHandoffStatus, sendJobToAnnotation, HandoffStatus } from '@/api/annotation'
import { SendIcon, CheckCircleIcon, ArrowLeftIcon } from 'lucide-react'

export function JobDetailPage() {
  const { jobId } = useParams<{ jobId: string }>()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const { data: job, isLoading, error } = useJob(jobId)
  const { status: connectionStatus, events, filtering } = useJobProgressSocket(jobId)
  const [handoff, setHandoff] = useState<HandoffStatus | null>(null)
  const [handoffLoading, setHandoffLoading] = useState(false)

  const locationState = location.state as { fromProjectId?: string } | null
  const backProjectId = locationState?.fromProjectId || searchParams.get('projectId') || job?.project_id

  useEffect(() => {
    if (jobId) {
      getHandoffStatus(jobId)
        .then((data) => setHandoff(data))
        .catch(() => {})
    }
  }, [jobId])

  const handleSendToAnnotation = async () => {
    if (!jobId) return
    setHandoffLoading(true)
    try {
      const res = await sendJobToAnnotation(jobId)
      alert(res.message || 'Job sent to annotation successfully!')
      const updated = await getHandoffStatus(jobId)
      setHandoff(updated)
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to send to annotation')
    } finally {
      setHandoffLoading(false)
    }
  }

  // Progress polling is a fallback: disabled while the socket is genuinely
  // connected, re-enabled at a 3s interval whenever it isn't (connecting,
  // reconnecting, or given up in favor of pure polling).
  useJobProgress(jobId, connectionStatus === 'connected' ? false : 3_000)

  return (
    <>
      <Topbar
        title="Job detail"
        left={
          backProjectId ? (
            <Button asChild variant="ghost" size="sm">
              <Link to={`/projects/${backProjectId}?tab=runs`}>
                <ArrowLeftIcon className="size-4 mr-1.5" /> Back to Runs
              </Link>
            </Button>
          ) : (
            <Button asChild variant="ghost" size="sm">
              <Link to="/jobs">
                <ArrowLeftIcon className="size-4 mr-1.5" /> Jobs
              </Link>
            </Button>
          )
        }
        right={
          job && (
            <>
              {!JOB_TERMINAL_STATUSES.includes(job.status) && <ConnectionStatusBadge status={connectionStatus} />}
              {getJobActions(job.status).canEdit && <EditJobDialog job={job} />}
              <JobControlBar jobId={job.id} status={job.status} />
              {getJobActions(job.status).canDelete && (
                <DeleteJobDialog jobId={job.id} jobLabel={job.name || job.query} />
              )}
              <Button asChild variant="outline" size="sm">
                <Link to={`/jobs/${job.id}/assets`}>View assets</Link>
              </Button>
              {handoff?.dataset_id ? (
                <Button asChild variant="outline" size="sm" className="border-emerald-500 text-emerald-600">
                  <Link to={`/annotation/datasets/${handoff.dataset_id}`}>
                    <CheckCircleIcon className="mr-1.5 size-3.5 text-emerald-500" />
                    In Annotation (ID: {handoff.dataset_id})
                  </Link>
                </Button>
              ) : (
                <Button
                  variant="default"
                  size="sm"
                  onClick={handleSendToAnnotation}
                  disabled={handoffLoading}
                  className="bg-primary text-primary-foreground"
                >
                  <SendIcon className="mr-1.5 size-3.5" />
                  {handoffLoading ? 'Sending...' : 'Send to Annotation'}
                </Button>
              )}
            </>
          )
        }
      />

      <div className="flex flex-col gap-4 p-6">
        {isLoading && <Skeleton className="h-40 w-full" />}

        {error && (
          <p className="rounded-md bg-destructive/10 p-4 text-sm text-destructive">
            Failed to load job: {error instanceof Error ? error.message : 'Unknown error'}
          </p>
        )}

        {job && (
          <>
            <JobSummaryCard
              job={job}
              onJobUpdated={() => {
                queryClient.invalidateQueries({ queryKey: ['job', jobId] })
              }}
            />

            <JobPhaseBanner job={job} filtering={filtering} />

            <Card>
              <CardHeader>
                <CardTitle>Per-source breakdown</CardTitle>
              </CardHeader>
              <CardContent className="px-0">
                <JobSourceTaskTable sourceTasks={job.source_tasks} jobStatus={job.status} />
              </CardContent>
            </Card>

            <JobEventLog events={events} />
          </>
        )}
      </div>
    </>
  )
}
