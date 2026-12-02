import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { listAssignments, Assignment } from '@/api/annotation'
import { ClipboardListIcon, PlusIcon, EyeIcon } from 'lucide-react'

export function AssignmentsPage() {
  const [assignments, setAssignments] = useState<Assignment[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    loadData()
  }, [])

  const loadData = async () => {
    try {
      setLoading(true)
      const data = await listAssignments()
      setAssignments(data)
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load assignments')
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <Topbar
        title="Annotation Assignments"
        right={
          <Button asChild size="sm">
            <Link to="/annotation/assignments/new">
              <PlusIcon className="mr-2 size-4" /> New Assignment
            </Link>
          </Button>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md bg-destructive/15 p-4 text-sm text-destructive">{error}</div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Active & Historical Assignments</CardTitle>
            <CardDescription>
              Work batches assigned to annotators for local annotation via X-AnyLabeling.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="py-8 text-center text-muted-foreground">Loading assignments...</div>
            ) : assignments.length === 0 ? (
              <div className="py-12 text-center text-muted-foreground">
                <ClipboardListIcon className="mx-auto mb-2 size-8 opacity-40" />
                No assignments created yet. Click New Assignment to allocate work.
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>ID</TableHead>
                    <TableHead>Assignment Name</TableHead>
                    <TableHead>Dataset</TableHead>
                    <TableHead>Assignee</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Files</TableHead>
                    <TableHead className="text-right">Generation</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {assignments.map((asgn) => (
                    <TableRow key={asgn.id}>
                      <TableCell className="font-mono text-xs">{asgn.id}</TableCell>
                      <TableCell className="font-medium">
                        <Link
                          to={`/annotation/assignments/${asgn.id}`}
                          className="hover:underline text-primary"
                        >
                          {asgn.name}
                        </Link>
                      </TableCell>
                      <TableCell>{asgn.dataset_name || `Dataset #${asgn.dataset_id}`}</TableCell>
                      <TableCell>{asgn.assignee_username || `User #${asgn.assignee_id}`}</TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            asgn.status === 'COMPLETED'
                              ? 'default'
                              : asgn.status === 'IN_PROGRESS'
                              ? 'secondary'
                              : asgn.status === 'STAGED'
                              ? 'outline'
                              : 'destructive'
                          }
                        >
                          {asgn.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right font-medium">
                        {asgn.completed_count !== undefined ? `${asgn.completed_count} / ` : ''}
                        {asgn.target_file_count}
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs">
                        gen {asgn.ownership_generation}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button asChild variant="outline" size="sm">
                          <Link to={`/annotation/assignments/${asgn.id}`}>
                            <EyeIcon className="mr-1.5 size-3.5" /> Details
                          </Link>
                        </Button>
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
