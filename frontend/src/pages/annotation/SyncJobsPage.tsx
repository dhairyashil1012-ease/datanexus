import { useState, useEffect } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { listSyncJobs, retrySyncJob, SyncJobRecord } from '@/api/annotation'
import { RefreshCwIcon } from 'lucide-react'

export function SyncJobsPage() {
  const [jobs, setJobs] = useState<SyncJobRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [retryingId, setRetryingId] = useState<number | null>(null)

  const loadData = async () => {
    try {
      setLoading(true)
      const data = await listSyncJobs()
      setJobs(data)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  const handleRetry = async (id: number) => {
    try {
      setRetryingId(id)
      await retrySyncJob(id)
      await loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Retry failed')
    } finally {
      setRetryingId(null)
    }
  }

  return (
    <>
      <Topbar
        title="Annotation Sync Jobs"
        right={
          <Button variant="outline" size="sm" onClick={loadData}>
            <RefreshCwIcon className="mr-1.5 size-3.5" /> Refresh
          </Button>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Durable Sync Job Queue</CardTitle>
            <CardDescription>
              Background catalog scanning, assignment workspace staging, and NAS uploads.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="py-8 text-center text-muted-foreground">Loading sync jobs...</div>
            ) : jobs.length === 0 ? (
              <div className="py-8 text-center text-muted-foreground">No sync jobs in queue.</div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>ID</TableHead>
                    <TableHead>Type</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Attempts</TableHead>
                    <TableHead>Error</TableHead>
                    <TableHead>Updated</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {jobs.map((job) => (
                    <TableRow key={job.id}>
                      <TableCell className="font-mono text-xs">{job.id}</TableCell>
                      <TableCell className="font-semibold">{job.job_type}</TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            job.status === 'COMPLETED'
                              ? 'default'
                              : job.status === 'FAILED'
                              ? 'destructive'
                              : 'secondary'
                          }
                        >
                          {job.status}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        {job.attempts} / {job.max_retries}
                      </TableCell>
                      <TableCell className="max-w-xs truncate text-xs text-destructive">
                        {job.error || '—'}
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground">
                        {new Date(job.updated_at).toLocaleString()}
                      </TableCell>
                      <TableCell className="text-right">
                        {job.status === 'FAILED' && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => handleRetry(job.id)}
                            disabled={retryingId === job.id}
                          >
                            <RefreshCwIcon className="mr-1 size-3.5" /> Retry
                          </Button>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  )
}
