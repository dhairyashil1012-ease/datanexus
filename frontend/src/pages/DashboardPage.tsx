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
  BellIcon,
} from 'lucide-react'

import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import {
  getDashboardGlobalMetrics,
  getGlobalAssignmentOverview,
  DashboardGlobalMetrics,
  AssignmentOverviewResponse,
} from '@/api/projects'

export function DashboardPage() {
  const [metrics, setMetrics] = useState<DashboardGlobalMetrics | null>(null)
  const [overview, setOverview] = useState<AssignmentOverviewResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const loadMetrics = async () => {
    setLoading(true)
    setError(null)
    // Load assignment overview independently so it never blocks primary dashboard metrics
    getGlobalAssignmentOverview()
      .then((ov) => setOverview(ov))
      .catch(() => setOverview(null))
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

  const submissionNotifications = (() => {
    const items: Array<{
      assignment_id: number
      annotator_username: string
      project_name: string
      pending_review: number
      image_count: number
      status: string
      updated_at?: string | null
    }> = []
    if (overview?.annotators) {
      for (const ann of overview.annotators) {
        for (const b of ann.batches || []) {
          const pend = b.pending_review ?? 0
          if (pend > 0 || b.status === 'SUBMITTED_FOR_REVIEW') {
            items.push({
              assignment_id: b.assignment_id,
              annotator_username: ann.annotator_username,
              project_name: ann.project_name,
              pending_review: pend,
              image_count: b.image_count,
              status: b.status,
              updated_at: b.updated_at,
            })
          }
        }
      }
      items.sort((a, b) => (b.assignment_id || 0) - (a.assignment_id || 0))
    }
    return items
  })()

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
          <div className="rounded-md border border-line-red bg-red-lightest p-4 text-sm text-red-text">
            {error}
          </div>
        )}

        {/* 4 Primary Metric Cards */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Link to="/projects" className="block group">
            <Card className="p-4 space-y-2 transition-colors group-hover:border-primary/60 group-hover:bg-muted/20">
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
          </Link>

          <Link to="/projects" className="block group">
            <Card className="p-4 space-y-2 transition-colors group-hover:border-primary/60 group-hover:bg-muted/20">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">Curated Assets</span>
                <LayersIcon className="size-4 text-green-text" />
              </div>
              <div className="flex items-baseline justify-between">
                <span className="text-2xl font-bold text-green-text">
                  {metrics?.total_assets_curated ?? 0}
                </span>
                <span className="text-xs text-muted-foreground font-mono">
                  {metrics?.total_assets_discovered ?? 0} discovered
                </span>
              </div>
              <p className="text-[11px] text-muted-foreground">Filtered & deduplicated images</p>
            </Card>
          </Link>

          <a href="#annotator-workload" className="block group">
            <Card className="p-4 space-y-2 transition-colors group-hover:border-primary/60 group-hover:bg-muted/20">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">Annotation Batches</span>
                <DatabaseIcon className="size-4 text-primary-text" />
              </div>
              <div className="flex items-baseline justify-between">
                <span className="text-2xl font-bold">{metrics?.total_assignments ?? 0}</span>
                <span className="text-xs text-muted-foreground font-mono">
                  {metrics?.active_annotators_count ?? 0} annotators
                </span>
              </div>
              <p className="text-[11px] text-muted-foreground">Across {metrics?.total_datasets ?? 0} datasets</p>
            </Card>
          </a>

          <Link
            to={
              submissionNotifications.length > 0
                ? `/annotation/assignments/${submissionNotifications[0].assignment_id}`
                : '/projects'
            }
            className="block group"
          >
            <Card className="p-4 space-y-2 transition-colors group-hover:border-amber-500/60 group-hover:bg-muted/20">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">Review Queue</span>
                <UserCheckIcon className="size-4 text-yellow-text" />
              </div>
              <div className="flex items-baseline justify-between">
                <span className="text-2xl font-bold text-yellow-text">
                  {metrics?.total_pending_review ?? 0}
                </span>
                <span className="text-xs text-muted-foreground font-mono">
                  {metrics?.total_annotated_items ?? 0} verified
                </span>
              </div>
              <p className="text-[11px] text-muted-foreground">
                {submissionNotifications.length > 0
                  ? `Click to review Batch #${submissionNotifications[0].assignment_id}`
                  : 'Submitted annotations awaiting verification'}
              </p>
            </Card>
          </Link>
        </div>

        {/* Central Workspace Content */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
          {/* Left Column (2 Cols): Active Projects + Assignment Distribution + Annotator Workload */}
          <div className="lg:col-span-2 flex flex-col gap-6">
            <Card>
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
                      <Link
                        key={p.id}
                        to={`/projects/${p.id}`}
                        className="flex items-center justify-between gap-4 rounded-md px-2 -mx-2 py-3.5 transition-colors hover:bg-muted/40"
                      >
                        <div className="space-y-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-sm text-foreground truncate block">
                              {p.name}
                            </span>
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
                      </Link>
                    )
                  })}
                </div>
              )}
              </CardContent>
            </Card>

            {overview && (
              <>
                <Card>
                  <CardHeader className="pb-3">
                    <CardTitle className="text-base font-semibold">Project Assignment Distribution</CardTitle>
                    <CardDescription>Total, assigned, remaining unassigned, and review status per project</CardDescription>
                  </CardHeader>
                  <CardContent className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="text-muted-foreground border-b">
                        <tr>
                          <th className="py-2 pr-3 text-left whitespace-nowrap">Project</th>
                          <th className="py-2 px-2.5 text-right whitespace-nowrap">Total</th>
                          <th className="py-2 px-2.5 text-right whitespace-nowrap">Assigned</th>
                          <th className="py-2 px-2.5 text-right whitespace-nowrap">Unassigned</th>
                          <th className="py-2 px-2.5 text-right whitespace-nowrap">Annotators</th>
                          <th className="py-2 px-2.5 text-right whitespace-nowrap">Batches</th>
                          <th className="py-2 px-2.5 text-right whitespace-nowrap">Accepted</th>
                          <th className="py-2 pl-2.5 text-right whitespace-nowrap">Rejected</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.projects.map((p) => (
                          <tr key={p.project_id} className="border-b last:border-0">
                            <td className="py-2 pr-3 font-medium whitespace-nowrap">
                              <Link to={`/projects/${p.project_id}`} className="text-primary hover:underline">
                                {p.project_name}
                              </Link>
                            </td>
                            <td className="py-2 px-2.5 text-right font-mono whitespace-nowrap">{p.total_images}</td>
                            <td className="py-2 px-2.5 text-right font-mono whitespace-nowrap">{p.assigned_images}</td>
                            <td className="py-2 px-2.5 text-right font-mono text-primary-text whitespace-nowrap">{p.unassigned_images}</td>
                            <td className="py-2 px-2.5 text-right font-mono whitespace-nowrap">{p.annotators_count}</td>
                            <td className="py-2 px-2.5 text-right font-mono whitespace-nowrap">{p.batches_count}</td>
                            <td className="py-2 px-2.5 text-right font-mono text-emerald-600 whitespace-nowrap">{p.accepted_images}</td>
                            <td className="py-2 pl-2.5 text-right font-mono text-destructive whitespace-nowrap">{p.rejected_images}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </CardContent>
                </Card>

                <Card id="annotator-workload">
                  <CardHeader className="pb-3">
                    <CardTitle className="text-base font-semibold">Annotator Workload & Progress</CardTitle>
                    <CardDescription>Click any batch badge to open its Accept / Reject review page</CardDescription>
                  </CardHeader>
                  <CardContent className="overflow-x-auto">
                    {overview.annotators.length === 0 ? (
                      <p className="text-xs text-muted-foreground py-4 text-center">No active annotator assignments.</p>
                    ) : (
                      <table className="w-full text-xs">
                        <thead className="text-muted-foreground border-b">
                          <tr>
                            <th className="py-2 pr-3 text-left whitespace-nowrap">Annotator</th>
                            <th className="py-2 px-2.5 text-left whitespace-nowrap">Project</th>
                            <th className="py-2 px-2.5 text-right whitespace-nowrap">Assigned</th>
                            <th className="py-2 px-3 text-left whitespace-nowrap">Batches (Click to Review)</th>
                            <th className="py-2 px-2.5 text-right whitespace-nowrap">Completed</th>
                            <th className="py-2 px-2.5 text-right whitespace-nowrap">Pending Rev</th>
                            <th className="py-2 px-2.5 text-right whitespace-nowrap">Accepted</th>
                            <th className="py-2 px-2.5 text-right whitespace-nowrap">Rejected</th>
                            <th className="py-2 pl-2.5 text-right whitespace-nowrap">Remaining</th>
                          </tr>
                        </thead>
                        <tbody>
                          {overview.annotators.map((a) => (
                            <tr key={`${a.project_id}-${a.annotator_id}`} className="border-b last:border-0">
                              <td className="py-2 pr-3 font-medium whitespace-nowrap">
                                <Link to="/team" className="hover:underline text-foreground">
                                  {a.annotator_username}
                                </Link>
                              </td>
                              <td className="py-2 px-2.5 whitespace-nowrap">
                                <Link to={`/projects/${a.project_id}`} className="text-primary hover:underline">
                                  {a.project_name}
                                </Link>
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono whitespace-nowrap">{a.total_assigned}</td>
                              <td className="py-2 px-3">
                                <div className="flex flex-wrap gap-1">
                                  {(a.batches || []).map((b) => {
                                    const hasPending = (b.pending_review ?? 0) > 0 || b.status === 'SUBMITTED_FOR_REVIEW'
                                    return (
                                      <Link
                                        key={b.assignment_id}
                                        to={`/annotation/assignments/${b.assignment_id}`}
                                        title={`Open Batch #${b.assignment_id} (${b.status})`}
                                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] border transition-colors ${
                                          hasPending
                                            ? 'border-amber-500/50 bg-amber-500/15 text-amber-400 hover:bg-amber-500/25'
                                            : 'border-line-subtlest bg-muted/40 text-muted-foreground hover:border-primary/50 hover:text-foreground'
                                        }`}
                                      >
                                        #{b.assignment_id}
                                        {hasPending ? ` (${b.pending_review ?? b.image_count} rev)` : ` (${b.image_count})`}
                                      </Link>
                                    )
                                  })}
                                </div>
                              </td>
                              <td className="py-2 px-2.5 text-right font-mono whitespace-nowrap">{a.completed}</td>
                              <td className="py-2 px-2.5 text-right font-mono text-amber-600 whitespace-nowrap">{a.pending_review}</td>
                              <td className="py-2 px-2.5 text-right font-mono text-emerald-600 whitespace-nowrap">{a.accepted}</td>
                              <td className="py-2 px-2.5 text-right font-mono text-destructive whitespace-nowrap">{a.rejected}</td>
                              <td className="py-2 pl-2.5 text-right font-mono whitespace-nowrap">{a.remaining_work}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </CardContent>
                </Card>
              </>
            )}
          </div>

          {/* Right Column (1 Col): Platform Status & Activity Feed */}
          <div className="space-y-6">
            <Card className={submissionNotifications.length > 0 ? 'border-amber-500/40' : undefined}>
              <CardHeader className="pb-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <BellIcon className={`size-4 ${submissionNotifications.length > 0 ? 'text-amber-500' : 'text-muted-foreground'}`} />
                    <CardTitle className="text-base font-semibold">Submission Notifications</CardTitle>
                  </div>
                  {submissionNotifications.length > 0 && (
                    <Badge variant="warning" className="font-mono text-[10px]">
                      {submissionNotifications.length} pending
                    </Badge>
                  )}
                </div>
                <CardDescription>Click a submitted batch to open Accept / Reject review</CardDescription>
              </CardHeader>
              <CardContent>
                {submissionNotifications.length === 0 ? (
                  <p className="text-xs text-muted-foreground py-4 text-center">
                    No submitted batches waiting for review.
                  </p>
                ) : (
                  <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                    {submissionNotifications.map((n) => (
                      <Link
                        key={n.assignment_id}
                        to={`/annotation/assignments/${n.assignment_id}`}
                        className="block rounded-md border bg-muted/30 p-2.5 text-xs transition-colors hover:border-primary/60 hover:bg-muted/70"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-foreground truncate">
                            {n.annotator_username} submitted Batch #{n.assignment_id}
                          </span>
                          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-primary shrink-0">
                            Review <ArrowRightIcon className="size-3" />
                          </span>
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[11px] text-muted-foreground">
                          <span className="truncate">{n.project_name}</span>
                          <span className="font-mono text-amber-500 shrink-0">
                            {n.pending_review > 0 ? `${n.pending_review} to review` : `${n.image_count} images`}
                          </span>
                        </div>
                      </Link>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>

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
                  <Badge variant="success" className="font-mono text-[10px]">
                    {metrics?.nas_storage_status || 'ONLINE'}
                  </Badge>
                </div>
                <div className="flex items-center justify-between border-b pb-2">
                  <div className="flex items-center gap-2">
                    <ActivityIcon className="size-3.5 text-muted-foreground" />
                    <span>Celery Execution Mesh</span>
                  </div>
                  <Badge variant="success" className="font-mono text-[10px]">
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
              <CardHeader className="flex flex-row items-center justify-between pb-3">
                <div>
                  <CardTitle className="text-base font-semibold">Recent Audit Feed</CardTitle>
                  <CardDescription>Live mutations and system security events</CardDescription>
                </div>
                <Button asChild variant="ghost" size="sm">
                  <Link to="/activity" className="gap-1 text-xs">
                    View All <ArrowRightIcon className="size-3.5" />
                  </Link>
                </Button>
              </CardHeader>
              <CardContent>
                {!metrics?.recent_activity || metrics.recent_activity.length === 0 ? (
                  <p className="text-xs text-muted-foreground py-4 text-center">
                    No recent audit events recorded.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {metrics.recent_activity.slice(0, 5).map((act) => {
                      const targetHref =
                        act.resource_type === 'ASSIGNMENT' && act.resource_id
                          ? `/annotation/assignments/${act.resource_id}`
                          : act.resource_type === 'PROJECT' && act.resource_id
                            ? `/projects/${act.resource_id}`
                            : '/activity'
                      return (
                        <Link
                          key={act.id}
                          to={targetHref}
                          className="block rounded px-1.5 py-1 -mx-1.5 text-xs space-y-0.5 border-b pb-2 last:border-0 last:pb-0 transition-colors hover:bg-muted/60"
                        >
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
                        </Link>
                      )
                    })}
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
