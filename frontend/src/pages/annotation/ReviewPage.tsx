import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  getReviewSummary,
  decideItemReview,
  AssignmentReviewSummary,
  SubmissionReviewItem,
} from '@/api/annotation'
import { CheckCircleIcon, XCircleIcon, CheckCheckIcon, RefreshCwIcon } from 'lucide-react'

export function ReviewPage() {
  const [assignments, setAssignments] = useState<AssignmentReviewSummary[]>([])
  const [items, setItems] = useState<SubmissionReviewItem[]>([])
  const [filterAssignmentId, setFilterAssignmentId] = useState<number | undefined>(undefined)
  const [rejectingItemId, setRejectingItemId] = useState<number | null>(null)
  const [rejectComment, setRejectComment] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [processingId, setProcessingId] = useState<number | null>(null)

  const loadData = async () => {
    try {
      setLoading(true)
      const data = await getReviewSummary(filterAssignmentId)
      setAssignments(data.assignments || [])
      setItems(data.items || [])
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load review queue')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [filterAssignmentId])

  const handleAccept = async (itemId: number) => {
    try {
      setProcessingId(itemId)
      await decideItemReview(itemId, 'ACCEPT')
      await loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to accept annotation')
    } finally {
      setProcessingId(null)
    }
  }

  const handleConfirmReject = async (itemId: number) => {
    const comment = rejectComment.trim()
    if (!comment) {
      alert('Please enter a mandatory rejection comment explaining what needs to be corrected.')
      return
    }
    try {
      setProcessingId(itemId)
      await decideItemReview(itemId, 'REJECT', comment)
      setRejectingItemId(null)
      setRejectComment('')
      await loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to reject annotation')
    } finally {
      setProcessingId(null)
    }
  }

  const pendingItems = items.filter((i) =>
    ['SUBMITTED', 'UPLOAD_PENDING', 'BACKGROUND_DECLARED'].includes(i.item_state)
  )
  const rejectedItems = items.filter((i) => i.item_state === 'REJECTED')

  return (
    <>
      <Topbar
        title="Annotation Review"
        right={
          <Button variant="outline" size="sm" onClick={loadData} disabled={loading}>
            <RefreshCwIcon className="mr-1.5 size-3.5" /> Refresh
          </Button>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
            {error}
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Annotator Progress & Review Summary</CardTitle>
            <CardDescription>
              Track assigned, completed, accepted, rejected, and pending-review counts per annotator batch.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {assignments.length === 0 ? (
              <div className="py-6 text-center text-muted-foreground">No active assignments found.</div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Annotator</TableHead>
                    <TableHead>Batch / Dataset</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Assigned</TableHead>
                    <TableHead className="text-right">Completed</TableHead>
                    <TableHead className="text-right">Accepted</TableHead>
                    <TableHead className="text-right">Rejected</TableHead>
                    <TableHead className="text-right">Pending Review</TableHead>
                    <TableHead className="text-right">Filter</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {assignments.map((a) => (
                    <TableRow key={a.assignment_id}>
                      <TableCell className="font-medium">{a.annotator_username}</TableCell>
                      <TableCell>
                        <Link
                          to={`/annotation/assignments/${a.assignment_id}`}
                          className="text-primary hover:underline"
                        >
                          {a.dataset_name} (#{a.assignment_id})
                        </Link>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline">{a.status}</Badge>
                      </TableCell>
                      <TableCell className="text-right font-mono">{a.total_assigned}</TableCell>
                      <TableCell className="text-right font-mono">{a.completed}</TableCell>
                      <TableCell className="text-right font-mono text-emerald-600">{a.accepted}</TableCell>
                      <TableCell className="text-right font-mono text-destructive">{a.rejected}</TableCell>
                      <TableCell className="text-right font-mono text-amber-600">{a.pending_review}</TableCell>
                      <TableCell className="text-right">
                        <Button
                          size="sm"
                          variant={filterAssignmentId === a.assignment_id ? 'default' : 'ghost'}
                          onClick={() =>
                            setFilterAssignmentId(
                              filterAssignmentId === a.assignment_id ? undefined : a.assignment_id
                            )
                          }
                        >
                          {filterAssignmentId === a.assignment_id ? 'Showing' : 'Inspect'}
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">
              Submitted Annotations Pending Review ({pendingItems.length})
            </CardTitle>
            <CardDescription>
              Accept valid annotations or reject with mandatory correction instructions to reassign back to the annotator.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="py-8 text-center text-muted-foreground">Loading review items...</div>
            ) : pendingItems.length === 0 ? (
              <div className="py-10 text-center text-muted-foreground">
                <CheckCheckIcon className="mx-auto mb-2 size-8 opacity-40 text-emerald-600" />
                No submitted annotations waiting for review.
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Image</TableHead>
                    <TableHead>Annotator</TableHead>
                    <TableHead>Batch</TableHead>
                    <TableHead>Annotations</TableHead>
                    <TableHead>Submitted</TableHead>
                    <TableHead className="text-right">Decision</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {pendingItems.map((it) => (
                    <TableRow key={it.item_id}>
                      <TableCell className="font-mono text-xs max-w-xs truncate">
                        {it.file_path}
                      </TableCell>
                      <TableCell>{it.annotator_username}</TableCell>
                      <TableCell>#{it.assignment_id}</TableCell>
                      <TableCell className="text-xs">
                        {it.shapes_count} shape(s)
                        {it.labels.length > 0 && (
                          <span className="ml-1 text-muted-foreground">({it.labels.join(', ')})</span>
                        )}
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground">
                        {it.submitted_at ? new Date(it.submitted_at).toLocaleString() : '—'}
                      </TableCell>
                      <TableCell className="text-right">
                        {rejectingItemId === it.item_id ? (
                          <div className="flex items-center justify-end gap-2">
                            <Input
                              value={rejectComment}
                              onChange={(e) => setRejectComment(e.target.value)}
                              placeholder="Mandatory rejection reason..."
                              className="h-8 w-64 text-xs"
                            />
                            <Button
                              size="sm"
                              variant="destructive"
                              onClick={() => handleConfirmReject(it.item_id)}
                              disabled={processingId === it.item_id}
                            >
                              Send Back
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setRejectingItemId(null)
                                setRejectComment('')
                              }}
                            >
                              Cancel
                            </Button>
                          </div>
                        ) : (
                          <div className="space-x-2">
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-emerald-600 border-emerald-500/40"
                              onClick={() => handleAccept(it.item_id)}
                              disabled={processingId === it.item_id}
                            >
                              <CheckCircleIcon className="mr-1 size-3.5" /> Accept
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-destructive"
                              onClick={() => {
                                setRejectingItemId(it.item_id)
                                setRejectComment('')
                              }}
                              disabled={processingId === it.item_id}
                            >
                              <XCircleIcon className="mr-1 size-3.5" /> Reject
                            </Button>
                          </div>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        {rejectedItems.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle className="text-lg">
                Rejected Images Reassigned for Correction ({rejectedItems.length})
              </CardTitle>
              <CardDescription>
                Returned to the original annotator with your instructions; awaiting resubmission.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Image</TableHead>
                    <TableHead>Annotator</TableHead>
                    <TableHead>Batch</TableHead>
                    <TableHead>Rejection Comment</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rejectedItems.map((it) => (
                    <TableRow key={it.item_id}>
                      <TableCell className="font-mono text-xs">{it.file_path}</TableCell>
                      <TableCell>{it.annotator_username}</TableCell>
                      <TableCell>#{it.assignment_id}</TableCell>
                      <TableCell className="text-xs text-destructive">
                        {it.rejection_comment || '—'}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        )}
      </div>
    </>
  )
}
