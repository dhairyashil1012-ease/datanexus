import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  FolderKanbanIcon,
  PlusIcon,
  LayersIcon,
  HardDriveIcon,
  DatabaseIcon,
  UserCheckIcon,
  ArrowRightIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  ActivityIcon,
} from 'lucide-react'

import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { getDashboardGlobalMetrics, DashboardGlobalMetrics } from '@/api/projects'

export function DashboardPage() {
  const [metrics, setMetrics] = useState<DashboardGlobalMetrics | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const loadMetrics = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await getDashboardGlobalMetrics()
      setMetrics(data)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load dashboard metrics')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadMetrics()
  }, [])

  return (
    <>
      <Topbar
        title="Platform Overview"
        right={
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={loadMetrics}>
              <RefreshCwIcon className="mr-1.5 size-3.5" /> Refresh
            </Button>
            <Button asChild size="sm">
              <Link to="/projects/new">
                <PlusIcon className="mr-1.5 size-4" /> New Project
              </Link>
            </Button>
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
            {error}
          </div>
        )}

        {/* 4 Primary Metric Cards */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">Active Projects</span>
              <FolderKanbanIcon className="size-4 text-primary" />
            </div>
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-bold">{metrics?.active_projects ?? 0}</span>
              <span className="text-xs text-muted-foreground font-mono">
                / {metrics?.total_projects ?? 0} total
              </span>
            </div>
            <p className="text-[11px] text-muted-foreground">End-to-end computer vision pipelines</p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">Curated Assets</span>
              <LayersIcon className="size-4 text-emerald-600" />
            </div>
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-bold text-emerald-600">
                {metrics?.total_assets_curated ?? 0}
              </span>
              <span className="text-xs text-muted-foreground font-mono">
                {metrics?.total_assets_discovered ?? 0} discovered
              </span>
            </div>
            <p className="text-[11px] text-muted-foreground">Filtered & deduplicated images</p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">Annotation Batches</span>
              <DatabaseIcon className="size-4 text-blue-600" />
            </div>
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-bold">{metrics?.total_assignments ?? 0}</span>
              <span className="text-xs text-muted-foreground font-mono">
                {metrics?.active_annotators_count ?? 0} annotators
              </span>
            </div>
            <p className="text-[11px] text-muted-foreground">Across {metrics?.total_datasets ?? 0} datasets</p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">Review Queue</span>
              <UserCheckIcon className="size-4 text-amber-600" />
            </div>
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-bold text-amber-600">
                {metrics?.total_pending_review ?? 0}
              </span>
              <span className="text-xs text-muted-foreground font-mono">
                {metrics?.total_annotated_items ?? 0} verified
              </span>
            </div>
            <p className="text-[11px] text-muted-foreground">Submitted annotations awaiting verification</p>
          </Card>
        </div>

        {/* Central Workspace Content */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Recent Active Projects (2 Cols) */}
          <Card className="lg:col-span-2">
            <CardHeader className="flex flex-row items-center justify-between pb-3">
              <div>
                <CardTitle className="text-base font-semibold">Active AI Projects</CardTitle>
                <CardDescription>
                  Vision AI projects currently undergoing data sourcing and annotation.
                </CardDescription>
              </div>
              <Button asChild variant="ghost" size="sm">
                <Link to="/projects" className="gap-1 text-xs">
                  View All <ArrowRightIcon className="size-3.5" />
                </Link>
              </Button>
            </CardHeader>
            <CardContent>
              {loading ? (
                <div className="py-12 text-center text-sm text-muted-foreground animate-pulse">
                  Loading projects...
                </div>
              ) : !metrics?.recent_projects || metrics.recent_projects.length === 0 ? (
                <div className="py-12 text-center text-muted-foreground">
                  <FolderKanbanIcon className="mx-auto size-10 stroke-1 mb-2 opacity-50" />
                  <p className="font-medium">No projects created yet.</p>
                  <p className="text-xs mt-1">
                    Create a project to launch multi-source data collection and annotation.
                  </p>
                  <Button asChild size="sm" className="mt-4">
                    <Link to="/projects/new">
                      <PlusIcon className="size-4 mr-1.5" /> Create First Project
                    </Link>
                  </Button>
                </div>
              ) : (
                <div className="divide-y">
                  {metrics.recent_projects.map((p) => {
                    const curated = p.curated_images_count || 0
                    const target = Math.max(1, p.target_count)
                    const pct = Math.min(100, Math.round((curated / target) * 100))

                    return (
                      <div key={p.id} className="py-3.5 flex items-center justify-between gap-4">
                        <div className="space-y-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <Link
                              to={`/projects/${p.id}`}
                              className="font-semibold text-sm hover:underline text-foreground truncate block"
                            >
                              {p.name}
                            </Link>
                            <Badge variant="outline" className="font-mono text-[10px] px-1 py-0">
                              {p.project_code}
                            </Badge>
                            <Badge variant="secondary" className="text-[10px] px-1.5 py-0">
                              {p.status}
                            </Badge>
                          </div>
                          <p className="text-xs text-muted-foreground truncate max-w-md">
                            {p.description || 'No description provided'}
                          </p>
                        </div>

                        <div className="w-36 shrink-0 space-y-1">
                          <div className="flex justify-between text-[11px] font-mono">
                            <span className="text-muted-foreground">Progress</span>
                            <span>{pct}%</span>
                          </div>
                          <Progress value={pct} className="h-1.5" />
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Platform Status & Activity Feed (1 Col) */}
          <div className="space-y-6">
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base font-semibold">Infrastructure Status</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <div className="flex items-center justify-between border-b pb-2">
                  <div className="flex items-center gap-2">
                    <HardDriveIcon className="size-3.5 text-muted-foreground" />
                    <span>Central NAS Storage</span>
                  </div>
                  <Badge variant="default" className="bg-emerald-600 font-mono text-[10px]">
                    {metrics?.nas_storage_status || 'ONLINE'}
                  </Badge>
                </div>
                <div className="flex items-center justify-between border-b pb-2">
                  <div className="flex items-center gap-2">
                    <ActivityIcon className="size-3.5 text-muted-foreground" />
                    <span>Celery Execution Mesh</span>
                  </div>
                  <Badge variant="default" className="bg-emerald-600 font-mono text-[10px]">
                    {metrics?.active_jobs ? `${metrics.active_jobs} Jobs Active` : 'Ready'}
                  </Badge>
                </div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <ShieldCheckIcon className="size-3.5 text-muted-foreground" />
                    <span>Desktop Protocol Port</span>
                  </div>
                  <Badge variant="outline" className="font-mono text-[10px]">
                    8080 (Live Gateway)
                  </Badge>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base font-semibold">Recent Audit Feed</CardTitle>
                <CardDescription>Live mutations and system security events</CardDescription>
              </CardHeader>
              <CardContent>
                {!metrics?.recent_activity || metrics.recent_activity.length === 0 ? (
                  <p className="text-xs text-muted-foreground py-4 text-center">
                    No recent audit events recorded.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {metrics.recent_activity.slice(0, 5).map((act) => (
                      <div key={act.id} className="text-xs space-y-0.5 border-b pb-2 last:border-0 last:pb-0">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-foreground truncate max-w-[150px]">
                            {act.action}
                          </span>
                          <span className="text-[10px] text-muted-foreground font-mono">
                            {act.created_at ? new Date(act.created_at).toLocaleTimeString() : ''}
                          </span>
                        </div>
                        <p className="text-[11px] text-muted-foreground">
                          {act.resource_type ? `${act.resource_type} #${act.resource_id}` : 'System operation'}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    </>
  )
}
