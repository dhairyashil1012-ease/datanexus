import { useState, useEffect } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { listSyncJobs, SyncJobRecord } from '@/api/annotation'
import { useNasStatus } from '@/hooks/useNasStatus'
import { HardDriveIcon, RefreshCwIcon, ServerIcon } from 'lucide-react'

export function OperationsPage() {
  const { data: nasStatus, refetch: refetchNas } = useNasStatus()
  const [recentJobs, setRecentJobs] = useState<SyncJobRecord[]>([])
  const [loading, setLoading] = useState(true)

  const loadData = async () => {
    try {
      setLoading(true)
      const [jobs] = await Promise.all([
        listSyncJobs(),
        refetchNas(),
      ])
      setRecentJobs(jobs.slice(0, 5))
    } catch {
      // Ignored
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  return (
    <>
      <Topbar
        title="Operations & Background Sync"
        right={
          <Button variant="outline" size="sm" onClick={loadData}>
            <RefreshCwIcon className="mr-1.5 size-3.5" /> Refresh
          </Button>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-base font-medium">Annotation NAS Status</CardTitle>
              <HardDriveIcon className="size-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              {loading ? (
                <div className="text-sm text-muted-foreground">Checking NAS status...</div>
              ) : (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <span className="text-2xl font-bold">
                      {nasStatus?.status || (nasStatus?.connected ? 'CONNECTED' : 'UNKNOWN')}
                    </span>
                    <Badge variant={nasStatus?.connected ? 'default' : 'secondary'}>
                      {nasStatus?.is_stale ? 'Stale' : nasStatus?.connected ? 'Online' : 'Offline'}
                    </Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Protocol: {nasStatus?.protocol || 'unconfigured'}
                    {nasStatus?.host ? ` · ${nasStatus.host}:${nasStatus.port ?? ''}` : ''}
                    {nasStatus?.checked_at ? ` · Checked ${new Date(nasStatus.checked_at).toLocaleTimeString()}` : ''}
                  </p>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-base font-medium">Sync Worker Queue</CardTitle>
              <ServerIcon className="size-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="flex items-center gap-2">
                <span className="text-2xl font-bold">{recentJobs.length}</span>
                <span className="text-sm text-muted-foreground">total queued/processed jobs</span>
              </div>
              <p className="text-xs text-muted-foreground mt-2">
                PostgreSQL durable queue processing NAS catalog scans and uploads.
              </p>
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Recent Sync Jobs</CardTitle>
            <CardDescription>Latest background I/O operations.</CardDescription>
          </CardHeader>
          <CardContent>
            {recentJobs.length === 0 ? (
              <div className="py-6 text-center text-sm text-muted-foreground">No recent sync jobs.</div>
            ) : (
              <div className="space-y-2">
                {recentJobs.map((j) => (
                  <div
                    key={j.id}
                    className="flex items-center justify-between border-b pb-2 text-sm last:border-none"
                  >
                    <div>
                      <span className="font-semibold">{j.job_type}</span>
                      <span className="ml-2 font-mono text-xs text-muted-foreground">#{j.id}</span>
                    </div>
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
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  )
}
