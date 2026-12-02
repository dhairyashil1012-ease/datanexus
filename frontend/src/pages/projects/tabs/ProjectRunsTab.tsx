import {
  HardDriveIcon,
  PlayIcon,
  PauseIcon,
  SquareIcon,
  ExternalLinkIcon,
  PlusIcon,
  ActivityIcon,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { Card } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Project, ProjectJobItem } from '@/api/projects'

interface ProjectRunsTabProps {
  project: Project
  jobs: ProjectJobItem[]
  onJobAction: (jobId: string, action: 'start' | 'pause' | 'resume' | 'cancel') => void
  onLaunchJobClick: () => void
}

export function ProjectRunsTab({
  jobs,
  onJobAction,
  onLaunchJobClick,
}: ProjectRunsTabProps) {
  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-bold flex items-center gap-2">
            <HardDriveIcon className="size-5 text-primary" /> Project Collection Runs & Execution History
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Every collection run inherits this project's annotation task, taxonomy, AI settings, and storage destination.
          </p>
        </div>
        <Button size="sm" onClick={onLaunchJobClick} className="gap-1.5 shrink-0">
          <PlusIcon className="size-4" /> Launch New Collection Run
        </Button>
      </div>

      {jobs.length === 0 ? (
        <Card className="p-8 text-center border-dashed">
          <div className="flex flex-col items-center justify-center space-y-3">
            <div className="p-3 bg-muted rounded-full">
              <ActivityIcon className="size-6 text-muted-foreground" />
            </div>
            <h4 className="text-sm font-semibold">No Collection Runs Yet</h4>
            <p className="text-xs text-muted-foreground max-w-sm">
              Launch your first collection run to discover and filter images across connectors using your project's target taxonomy.
            </p>
            <Button size="sm" onClick={onLaunchJobClick} className="gap-1.5 mt-2">
              <PlusIcon className="size-3.5" /> Start First Collection Run
            </Button>
          </div>
        </Card>
      ) : (
        <Card className="border shadow-xs">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40">
                <TableHead className="text-xs">Run Name & Query</TableHead>
                <TableHead className="text-xs">Status</TableHead>
                <TableHead className="text-xs">Progress</TableHead>
                <TableHead className="text-xs text-right">Discovered</TableHead>
                <TableHead className="text-xs text-right">Downloaded</TableHead>
                <TableHead className="text-xs text-right">Filtered</TableHead>
                <TableHead className="text-xs text-right">Curated</TableHead>
                <TableHead className="text-xs">Created</TableHead>
                <TableHead className="text-xs text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {jobs.map((job) => {
                const target = job.target_count || 100
                const accepted = job.total_accepted || 0
                const pct = Math.min(100, Math.round((accepted / target) * 100))
                const statusStr = (job.status || '').toUpperCase()

                return (
                  <TableRow key={job.id}>
                    <TableCell className="space-y-0.5">
                      <Link
                        to={`/jobs/${job.id}`}
                        className="font-bold text-xs text-foreground hover:text-primary transition-colors block"
                      >
                        {job.name}
                      </Link>
                      <span className="text-[11px] text-muted-foreground font-mono block">
                        Query: "{job.query}"
                      </span>
                    </TableCell>

                    <TableCell>
                      <Badge
                        variant={
                          statusStr === 'COMPLETED'
                            ? 'default'
                            : statusStr === 'RUNNING' || statusStr === 'DISCOVERING'
                            ? 'secondary'
                            : statusStr === 'FAILED'
                            ? 'destructive'
                            : 'outline'
                        }
                        className="text-[10px]"
                      >
                        {job.status}
                      </Badge>
                    </TableCell>

                    <TableCell className="w-36">
                      <div className="space-y-1">
                        <div className="flex justify-between text-[10px] text-muted-foreground font-mono">
                          <span>{accepted} / {target}</span>
                          <span>{pct}%</span>
                        </div>
                        <Progress value={pct} className="h-1.5" />
                      </div>
                    </TableCell>

                    <TableCell className="text-xs text-right font-mono font-medium">{job.total_discovered}</TableCell>
                    <TableCell className="text-xs text-right font-mono font-medium">{job.total_downloaded}</TableCell>
                    <TableCell className="text-xs text-right font-mono font-medium text-destructive">{job.total_filtered_out}</TableCell>
                    <TableCell className="text-xs text-right font-mono font-bold text-emerald-600">{accepted}</TableCell>

                    <TableCell className="text-xs text-muted-foreground">
                      {new Date(job.created_at).toLocaleDateString()}
                    </TableCell>

                    <TableCell className="text-right">
                      <div className="flex items-center justify-end gap-1">
                        {statusStr === 'RUNNING' && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => onJobAction(job.id, 'pause')}
                            className="h-7 w-7 p-0"
                            title="Pause Run"
                          >
                            <PauseIcon className="size-3.5" />
                          </Button>
                        )}
                        {statusStr === 'PAUSED' && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => onJobAction(job.id, 'resume')}
                            className="h-7 w-7 p-0"
                            title="Resume Run"
                          >
                            <PlayIcon className="size-3.5" />
                          </Button>
                        )}
                        {(statusStr === 'PENDING' || statusStr === 'CREATED') && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => onJobAction(job.id, 'start')}
                            className="h-7 w-7 p-0 text-emerald-600"
                            title="Start Run"
                          >
                            <PlayIcon className="size-3.5" />
                          </Button>
                        )}
                        {statusStr !== 'COMPLETED' && statusStr !== 'CANCELLED' && statusStr !== 'FAILED' && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => onJobAction(job.id, 'cancel')}
                            className="h-7 w-7 p-0 text-destructive"
                            title="Cancel Run"
                          >
                            <SquareIcon className="size-3.5" />
                          </Button>
                        )}
                        <Button asChild variant="ghost" size="sm" className="h-7 text-xs px-2 gap-1">
                          <Link to={`/jobs/${job.id}/assets`}>
                            <ExternalLinkIcon className="size-3.5" /> Assets
                          </Link>
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </Card>
      )}
    </div>
  )
}
