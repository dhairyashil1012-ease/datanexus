import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { getAssignment, cancelAssignment, Assignment, AssignmentItem } from '@/api/annotation'
import { ArrowLeftIcon, BanIcon, ImageIcon } from 'lucide-react'

export function AssignmentDetailPage() {
  const { assignmentId } = useParams<{ assignmentId: string }>()
  const id = Number(assignmentId)

  const [assignment, setAssignment] = useState<(Assignment & { items?: AssignmentItem[] }) | null>(
    null
  )
  const [loading, setLoading] = useState(true)
  const [cancelling, setCancelling] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadData = useCallback(async () => {
    if (!id) return
    try {
      setLoading(true)
      const data = await getAssignment(id)
      setAssignment(data)
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load assignment')
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    loadData()
  }, [loadData])

  const handleCancel = async () => {
    if (!confirm('Are you sure you want to cancel this assignment? Unsubmitted claims will be released back to the dataset.')) {
      return
    }
    setCancelling(true)
    try {
      await cancelAssignment(id)
      await loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to cancel assignment')
    } finally {
      setCancelling(false)
    }
  }

  if (loading && !assignment) {
    return <div className="p-8 text-center text-muted-foreground">Loading assignment details...</div>
  }

  const items = assignment?.items || []
  const completedItems = items.filter((i) => i.status === 'COMPLETED').length
  const progressPercent =
    assignment?.target_file_count && assignment.target_file_count > 0
      ? Math.round((completedItems / assignment.target_file_count) * 100)
      : 0

  return (
    <>
      <Topbar
        title={assignment ? `Assignment: ${assignment.name}` : 'Assignment Detail'}
        right={
          <div className="flex items-center gap-2">
            <Button asChild variant="outline" size="sm">
              <Link to="/annotation/assignments">
                <ArrowLeftIcon className="mr-1.5 size-3.5" /> Back
              </Link>
            </Button>
            {assignment?.status !== 'CANCELLED' && assignment?.status !== 'COMPLETED' && (
              <Button
                variant="destructive"
                size="sm"
                onClick={handleCancel}
                disabled={cancelling}
              >
                <BanIcon className="mr-1.5 size-3.5" /> Cancel Assignment
              </Button>
            )}
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md bg-destructive/15 p-4 text-sm text-destructive">{error}</div>
        )}

        {assignment && (
          <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
            <Card className="md:col-span-2">
              <CardHeader>
                <CardTitle className="text-xl">{assignment.name}</CardTitle>
                <CardDescription>
                  Dataset ID #{assignment.dataset_id} • Assigned to{' '}
                  <span className="font-semibold text-foreground">
                    {assignment.assignee_username || `User #${assignment.assignee_id}`}
                  </span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex items-center justify-between text-sm">
                  <span>Completion Progress</span>
                  <span className="font-semibold">
                    {completedItems} / {assignment.target_file_count} files ({progressPercent}%)
                  </span>
                </div>
                <Progress value={progressPercent} />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Metadata</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Status:</span>
                  <Badge variant="outline">{assignment.status}</Badge>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Ownership Gen:</span>
                  <span className="font-mono">{assignment.ownership_generation}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Created:</span>
                  <span>{new Date(assignment.created_at).toLocaleDateString()}</span>
                </div>
              </CardContent>
            </Card>
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Assigned File Items ({items.length})</CardTitle>
          </CardHeader>
          <CardContent>
            {items.length === 0 ? (
              <div className="py-8 text-center text-muted-foreground">
                No items populated or items still being prepared by worker.
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>File ID</TableHead>
                    <TableHead>Path</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Completed At</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((item) => (
                    <TableRow key={item.id}>
                      <TableCell className="font-mono text-xs">{item.file_id}</TableCell>
                      <TableCell className="font-mono text-xs flex items-center gap-2">
                        <ImageIcon className="size-3.5 text-primary-text" />
                        {item.normalized_path || `File #${item.file_id}`}
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            item.status === 'COMPLETED'
                              ? 'default'
                              : item.status === 'IN_PROGRESS'
                              ? 'secondary'
                              : 'outline'
                          }
                        >
                          {item.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right text-xs text-muted-foreground">
                        {item.completed_at ? new Date(item.completed_at).toLocaleString() : '—'}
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
