import { useState, useEffect } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { listReviewQueue, decideReview, ReviewItem } from '@/api/annotation'
import { CheckCircleIcon, XCircleIcon, CheckCheckIcon } from 'lucide-react'

export function ReviewPage() {
  const [reviews, setReviews] = useState<ReviewItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [processingId, setProcessingId] = useState<number | null>(null)

  const loadData = async () => {
    try {
      setLoading(true)
      const data = await listReviewQueue()
      setReviews(data)
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load review queue')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  const handleDecision = async (id: number, decision: 'APPROVED' | 'REJECTED') => {
    try {
      setProcessingId(id)
      await decideReview(id, decision)
      await loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : `Failed to ${decision.toLowerCase()} review`)
    } finally {
      setProcessingId(null)
    }
  }

  return (
    <>
      <Topbar title="Review Queue" />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md border border-line-red bg-red-lightest p-4 text-sm text-red-text">{error}</div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Background & Exclusion Declarations</CardTitle>
            <CardDescription>
              Review images declared as pure background or un-annotatable by annotators in X-AnyLabeling.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="py-8 text-center text-muted-foreground">Loading review items...</div>
            ) : reviews.length === 0 ? (
              <div className="py-12 text-center text-muted-foreground">
                <CheckCheckIcon className="mx-auto mb-2 size-8 opacity-40 text-green-text" />
                All declarations reviewed. Queue is currently empty!
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>File ID</TableHead>
                    <TableHead>Path</TableHead>
                    <TableHead>Annotator</TableHead>
                    <TableHead>Reason</TableHead>
                    <TableHead>Submitted At</TableHead>
                    <TableHead className="text-right">Decision</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {reviews.map((rev) => (
                    <TableRow key={rev.id}>
                      <TableCell className="font-mono text-xs">{rev.file_id}</TableCell>
                      <TableCell className="font-mono text-xs max-w-xs truncate">
                        {rev.file_path}
                      </TableCell>
                      <TableCell>{rev.annotator_username || `User #${rev.annotator_id}`}</TableCell>
                      <TableCell className="text-sm italic">"{rev.reason}"</TableCell>
                      <TableCell className="text-xs text-muted-foreground">
                        {new Date(rev.created_at).toLocaleString()}
                      </TableCell>
                      <TableCell className="text-right space-x-2">
                        <Button
                          size="sm"
                          variant="outline"
                          className="text-green-text hover:bg-green-lightest border-line-green"
                          onClick={() => handleDecision(rev.id, 'APPROVED')}
                          disabled={processingId === rev.id}
                        >
                          <CheckCircleIcon className="mr-1 size-3.5" /> Approve
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          className="text-destructive hover:text-destructive"
                          onClick={() => handleDecision(rev.id, 'REJECTED')}
                          disabled={processingId === rev.id}
                        >
                          <XCircleIcon className="mr-1 size-3.5" /> Reject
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
