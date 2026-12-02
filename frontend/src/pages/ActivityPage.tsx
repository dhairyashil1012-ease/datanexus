import { useState, useEffect } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { listAuditEvents, listSyncJobs, retrySyncJob, AuditEventRecord, SyncJobRecord } from '@/api/annotation'
import {
  ShieldAlertIcon,
  RefreshCwIcon,
  ActivityIcon,
  ExternalLinkIcon,
  CheckCircle2Icon,
  ClockIcon,
  CpuIcon,
} from 'lucide-react'

export function ActivityPage() {
  const [events, setEvents] = useState<AuditEventRecord[]>([])
  const [jobs, setJobs] = useState<SyncJobRecord[]>([])
  const [loadingAudits, setLoadingAudits] = useState(true)
  const [loadingJobs, setLoadingJobs] = useState(true)
  const [retryingId, setRetryingId] = useState<number | null>(null)

  const loadAudits = async () => {
    try {
      setLoadingAudits(true)
      const data = await listAuditEvents()
      setEvents(data)
    } catch {
      // ignore
    } finally {
      setLoadingAudits(false)
    }
  }

  const loadJobs = async () => {
    try {
      setLoadingJobs(true)
      const data = await listSyncJobs()
      setJobs(data)
    } catch {
      // ignore
    } finally {
      setLoadingJobs(false)
    }
  }

  useEffect(() => {
    loadAudits()
    loadJobs()
  }, [])

  const handleRetryJob = async (id: number) => {
    try {
      setRetryingId(id)
      await retrySyncJob(id)
      await loadJobs()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Retry failed')
    } finally {
      setRetryingId(null)
    }
  }

  return (
    <>
      <Topbar
        title="Operations & Activity"
        right={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                loadAudits()
                loadJobs()
              }}
            >
              <RefreshCwIcon className="mr-1.5 size-3.5" /> Refresh
            </Button>
            <Button asChild variant="secondary" size="sm">
              <a href="http://localhost:8081" target="_blank" rel="noreferrer" className="flex items-center gap-1.5">
                <CpuIcon className="size-3.5" /> Flower Dashboard <ExternalLinkIcon className="size-3" />
              </a>
            </Button>
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-primary/10 p-2 text-primary">
                <ShieldAlertIcon className="size-5" />
              </div>
              <div>
                <p className="text-xs text-muted-foreground font-medium">Logged Audit Events</p>
                <p className="text-2xl font-bold">{events.length}</p>
              </div>
            </div>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-amber-500/10 p-2 text-amber-600">
                <ClockIcon className="size-5" />
              </div>
              <div>
                <p className="text-xs text-muted-foreground font-medium">Background Sync Jobs</p>
                <p className="text-2xl font-bold">{jobs.length}</p>
              </div>
            </div>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-emerald-500/10 p-2 text-emerald-600">
                <CheckCircle2Icon className="size-5" />
              </div>
              <div>
                <p className="text-xs text-muted-foreground font-medium">Celery Engine</p>
                <p className="text-2xl font-bold">Active</p>
              </div>
            </div>
          </Card>
        </div>

        <Tabs defaultValue="audit" className="w-full">
          <TabsList className="mb-4">
            <TabsTrigger value="audit" className="flex items-center gap-2">
              <ShieldAlertIcon className="size-4" /> Security & Audit Trail ({events.length})
            </TabsTrigger>
            <TabsTrigger value="sync" className="flex items-center gap-2">
              <ActivityIcon className="size-4" /> Sync Job Queue ({jobs.length})
            </TabsTrigger>
            <TabsTrigger value="workers" className="flex items-center gap-2">
              <CpuIcon className="size-4" /> Background Workers
            </TabsTrigger>
          </TabsList>

          {/* Audit Tab */}
          <TabsContent value="audit">
            <Card>
              <CardHeader>
                <CardTitle className="text-base font-semibold">Security Audit Log</CardTitle>
                <CardDescription>
                  Immutable event log capturing authentication, project mutations, and review actions.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {loadingAudits ? (
                  <div className="py-8 text-center text-muted-foreground text-sm">Loading audit trail...</div>
                ) : events.length === 0 ? (
                  <div className="py-12 text-center text-muted-foreground">
                    <ShieldAlertIcon className="mx-auto size-10 stroke-1 mb-2 opacity-50" />
                    <p className="font-medium">No audit events recorded yet.</p>
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Timestamp</TableHead>
                        <TableHead>Action</TableHead>
                        <TableHead>User</TableHead>
                        <TableHead>Resource</TableHead>
                        <TableHead>Details</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {events.map((ev) => (
                        <TableRow key={ev.id}>
                          <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                            {new Date(ev.created_at).toLocaleString()}
                          </TableCell>
                          <TableCell>
                            <Badge variant="outline" className="font-mono text-[11px]">
                              {ev.action}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-xs font-medium">
                            {ev.username || (ev.user_id ? `User #${ev.user_id}` : 'System')}
                          </TableCell>
                          <TableCell className="text-xs font-mono text-muted-foreground">
                            {ev.resource_type ? `${ev.resource_type}:${ev.resource_id}` : '—'}
                          </TableCell>
                          <TableCell className="font-mono text-xs max-w-md truncate text-muted-foreground">
                            {ev.details ? JSON.stringify(ev.details) : '—'}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          {/* Sync Job Queue Tab */}
          <TabsContent value="sync">
            <Card>
              <CardHeader>
                <CardTitle className="text-base font-semibold">Durable Work Queue</CardTitle>
                <CardDescription>
                  PostgreSQL-backed transactional queue for dataset scanning and NAS synchronization.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {loadingJobs ? (
                  <div className="py-8 text-center text-muted-foreground text-sm">Loading sync queue...</div>
                ) : jobs.length === 0 ? (
                  <div className="py-12 text-center text-muted-foreground">
                    <CheckCircle2Icon className="mx-auto size-10 stroke-1 mb-2 text-emerald-500 opacity-60" />
                    <p className="font-medium">Sync work queue is currently clear.</p>
                    <p className="text-xs mt-1">Jobs will queue automatically when assignments or scans run.</p>
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>ID</TableHead>
                        <TableHead>Job Type</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Attempts</TableHead>
                        <TableHead>Queued</TableHead>
                        <TableHead className="text-right">Action</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {jobs.map((j) => (
                        <TableRow key={j.id}>
                          <TableCell className="font-mono text-xs">{j.id}</TableCell>
                          <TableCell className="font-semibold text-xs">{j.job_type}</TableCell>
                          <TableCell>
                            <Badge
                              variant={
                                j.status === 'COMPLETED'
                                  ? 'default'
                                  : j.status === 'FAILED'
                                  ? 'destructive'
                                  : 'secondary'
                              }
                            >
                              {j.status}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-xs font-mono">
                            {j.attempts} / {j.max_retries}
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground">
                            {new Date(j.created_at).toLocaleString()}
                          </TableCell>
                          <TableCell className="text-right">
                            {j.status === 'FAILED' && (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={retryingId === j.id}
                                onClick={() => handleRetryJob(j.id)}
                              >
                                {retryingId === j.id ? 'Retrying...' : 'Retry'}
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
          </TabsContent>

          {/* Workers Tab */}
          <TabsContent value="workers">
            <Card>
              <CardHeader>
                <CardTitle className="text-base font-semibold">Celery Distributed Execution Pool</CardTitle>
                <CardDescription>
                  Worker pools handling IO download, GPU feature extraction/dedup, and NAS synchronization.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div className="rounded-lg border p-4 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-sm">unified_worker_io</span>
                      <Badge variant="default" className="bg-emerald-600">Online</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">Queues: discovery, download, web, youtube</p>
                    <p className="text-xs font-mono text-muted-foreground">Concurrency: 8 threads</p>
                  </div>

                  <div className="rounded-lg border p-4 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-sm">unified_worker_gpu</span>
                      <Badge variant="default" className="bg-emerald-600">Online</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">Queues: filtering, dedup, phash</p>
                    <p className="text-xs font-mono text-muted-foreground">Concurrency: 2 workers</p>
                  </div>

                  <div className="rounded-lg border p-4 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-sm">unified_sync_worker</span>
                      <Badge variant="default" className="bg-emerald-600">Online</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">Queues: nas_sync, catalog_scan, transfer</p>
                    <p className="text-xs font-mono text-muted-foreground">Durable queue monitor: 10s cycle</p>
                  </div>
                </div>

                <div className="pt-2">
                  <Button asChild variant="outline">
                    <a href="http://localhost:8081" target="_blank" rel="noreferrer" className="flex items-center gap-2">
                      <CpuIcon className="size-4 text-primary" /> Open Celery Flower Live Monitor
                      <ExternalLinkIcon className="size-3.5" />
                    </a>
                  </Button>
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>
    </>
  )
}
