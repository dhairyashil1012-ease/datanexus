import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog'
import {
  getAssignment,
  getAssignmentItems,
  getAssignmentItemAnnotation,
  fetchAssignmentImageBlobUrl,
  cancelAssignment,
  pauseAssignment,
  resumeAssignment,
  approveAssignmentCompletion,
  denyAssignmentCompletion,
  decideItemReview,
  dispatchRejectedToAnnotator,
  Assignment,
  AssignmentItem,
  AssignmentItemAnnotationPayload,
} from '@/api/annotation'
import { ArrowLeftIcon, BanIcon, CheckCircle2Icon, ChevronDownIcon, ChevronLeftIcon, ChevronRightIcon, ChevronUpIcon, EyeIcon, ImageIcon, PauseIcon, PlayIcon, SendIcon, Trash2Icon, XCircleIcon } from 'lucide-react'

export function AssignmentDetailPage() {
  const { assignmentId } = useParams<{ assignmentId: string }>()
  const id = Number(assignmentId)

  const [assignment, setAssignment] = useState<Assignment | null>(null)
  const [items, setItems] = useState<AssignmentItem[]>([])
  const [loading, setLoading] = useState(true)
  const [actionBusy, setActionBusy] = useState(false)
  const [showJson, setShowJson] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [inspectPayload, setInspectPayload] = useState<AssignmentItemAnnotationPayload | null>(null)
  const [inspectImageUrl, setInspectImageUrl] = useState<string | null>(null)
  const [inspectLoading, setInspectLoading] = useState(false)
  const [inspectError, setInspectError] = useState<string | null>(null)
  const [imgNaturalSize, setImgNaturalSize] = useState<{ w: number; h: number }>({ w: 640, h: 480 })
  const [activeBucket, setActiveBucket] = useState<'pending' | 'accepted' | 'rejected' | 'dumped'>('pending')

  const openInspector = async (item: AssignmentItem) => {
    setInspectLoading(true)
    setInspectError(null)
    setInspectPayload(null)
    if (inspectImageUrl) {
      URL.revokeObjectURL(inspectImageUrl)
      setInspectImageUrl(null)
    }
    try {
      const [annData, blobUrl] = await Promise.all([
        getAssignmentItemAnnotation(id, item.id),
        fetchAssignmentImageBlobUrl(id, item.file_id).catch(() => null),
      ])
      setInspectPayload(annData)
      setInspectImageUrl(blobUrl)
      if (annData.annotation_json?.imageWidth && annData.annotation_json?.imageHeight) {
        setImgNaturalSize({
          w: annData.annotation_json.imageWidth,
          h: annData.annotation_json.imageHeight,
        })
      }
    } catch (err: unknown) {
      setInspectError(err instanceof Error ? err.message : 'Failed to load annotation')
    } finally {
      setInspectLoading(false)
    }
  }

  const closeInspector = () => {
    if (inspectImageUrl) {
      URL.revokeObjectURL(inspectImageUrl)
    }
    setInspectImageUrl(null)
    setInspectPayload(null)
    setInspectError(null)
  }

  const loadData = useCallback(async () => {
    if (!id) return
    try {
      setLoading(true)
      const [data, itemRows] = await Promise.all([
        getAssignment(id),
        getAssignmentItems(id).catch(() => [] as AssignmentItem[]),
      ])
      setAssignment(data)
      setItems(itemRows.length > 0 ? itemRows : (data.items || []))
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

  const runAction = async (fn: () => Promise<unknown>, confirmMsg?: string) => {
    if (confirmMsg && !confirm(confirmMsg)) return
    setActionBusy(true)
    try {
      await fn()
      await loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Action failed')
    } finally {
      setActionBusy(false)
    }
  }

  if (loading && !assignment) {
    return <div className="p-8 text-center text-muted-foreground">Loading assignment details...</div>
  }

  const doneStates = new Set(['SUBMITTED', 'UPLOAD_PENDING', 'VERIFIED_COMPLETE', 'COMPLETED', 'BACKGROUND_DECLARED'])
  const pendingReviewStates = new Set(['SUBMITTED', 'UPLOAD_PENDING', 'BACKGROUND_DECLARED', 'FAILED'])
  const acceptedStates = new Set(['VERIFIED_COMPLETE', 'COMPLETED'])
  const completedItems = items.filter((i) => doneStates.has((i.item_state || i.status || '').toUpperCase())).length
  const acceptedItems = items.filter((i) => acceptedStates.has((i.item_state || '').toUpperCase())).length
  const dumpedItems = items.filter((i) => (i.item_state || '').toUpperCase() === 'DUMPED').length
  const rejectedItems = items.filter((i) => (i.item_state || '').toUpperCase() === 'REJECTED').length
  const pendingReviewItems = items.filter((i) => ['SUBMITTED', 'UPLOAD_PENDING', 'BACKGROUND_DECLARED'].includes((i.item_state || '').toUpperCase())).length
  const visibleItems = items.filter((i) => {
    const st = (i.item_state || i.status || 'PENDING').toUpperCase()
    if (activeBucket === 'accepted') return acceptedStates.has(st)
    if (activeBucket === 'rejected') return st === 'REJECTED'
    if (activeBucket === 'dumped') return st === 'DUMPED'
    return pendingReviewStates.has(st)
  })
  const targetCount = assignment?.target_file_count || assignment?.allocated_count || assignment?.requested_count || items.length
  const progressPercent = targetCount > 0 ? Math.min(100, Math.round((completedItems / targetCount) * 100)) : 0
  const inspectIndex = inspectPayload ? visibleItems.findIndex((it) => it.id === inspectPayload.item_id) : -1

  const advanceAfterDecision = async (currentItemId: number) => {
    const idx = visibleItems.findIndex((it) => it.id === currentItemId)
    const remaining = visibleItems.filter((it) => it.id !== currentItemId)
    if (remaining.length === 0) {
      closeInspector()
      return
    }
    const nextItem = remaining[Math.min(Math.max(0, idx), remaining.length - 1)]
    await openInspector(nextItem)
  }

  return (
    <>
      <Topbar
        title={assignment ? `Assignment: ${assignment.name || `#${assignment.id}`}` : 'Assignment Detail'}
        right={
          <div className="flex items-center gap-2">
            <Button asChild variant="outline" size="sm">
              <Link to="/annotation/assignments">
                <ArrowLeftIcon className="mr-1.5 size-3.5" /> Back
              </Link>
            </Button>
            {(assignment?.status === 'COMPLETION_REQUESTED' || assignment?.status === 'SUBMITTED_FOR_REVIEW') && (
              <>
                <Button
                  size="sm"
                  onClick={() => runAction(() => approveAssignmentCompletion(id))}
                  disabled={actionBusy}
                >
                  <CheckCircle2Icon className="mr-1.5 size-3.5" /> Approve Completion
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => runAction(() => denyAssignmentCompletion(id), 'Return this assignment to the annotator for rework?')}
                  disabled={actionBusy}
                >
                  <XCircleIcon className="mr-1.5 size-3.5" /> Deny
                </Button>
              </>
            )}
            {assignment && ['READY', 'IN_PROGRESS', 'ASSIGNED'].includes(assignment.status) && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => runAction(() => pauseAssignment(id))}
                disabled={actionBusy}
              >
                <PauseIcon className="mr-1.5 size-3.5" /> Pause
              </Button>
            )}
            {assignment?.status === 'PAUSED' && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => runAction(() => resumeAssignment(id))}
                disabled={actionBusy}
              >
                <PlayIcon className="mr-1.5 size-3.5" /> Resume
              </Button>
            )}
            {assignment?.status !== 'CANCELLED' && assignment?.status !== 'COMPLETED' && (
              <Button
                variant="destructive"
                size="sm"
                onClick={() => runAction(() => cancelAssignment(id), 'Are you sure you want to cancel this assignment? Unsubmitted claims will be released back to the dataset.')}
                disabled={actionBusy}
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
                <CardTitle className="text-xl">{assignment.name || `Assignment #${assignment.id}`}</CardTitle>
                <CardDescription>
                  Dataset ID #{assignment.dataset_id} • Assigned to{' '}
                  <span className="font-semibold text-foreground">
                    {assignment.assignee_username || `User #${assignment.assignee_id ?? assignment.annotator_id}`}
                  </span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex items-center justify-between text-sm">
                  <span>Completion Progress</span>
                  <span className="font-semibold">
                    {completedItems} / {targetCount} files ({progressPercent}%)
                  </span>
                </div>
                <Progress value={progressPercent} />
                <div className="grid grid-cols-4 gap-2 pt-2 text-center text-xs">
                  <div className="rounded border p-2">
                    <div className="text-muted-foreground">Assigned</div>
                    <div className="text-base font-semibold">{targetCount}</div>
                  </div>
                  <div className="rounded border p-2">
                    <div className="text-muted-foreground">Accepted</div>
                    <div className="text-base font-semibold text-emerald-600">{acceptedItems}</div>
                  </div>
                  <div className="rounded border p-2">
                    <div className="text-muted-foreground">Rejected</div>
                    <div className="text-base font-semibold text-destructive">{rejectedItems}</div>
                  </div>
                  <div className="rounded border p-2">
                    <div className="text-muted-foreground">Pending Review</div>
                    <div className="text-base font-semibold text-amber-600">{pendingReviewItems}</div>
                  </div>
                </div>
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
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <CardTitle className="text-lg">
              {activeBucket === 'pending'
                ? `Pending Review (${visibleItems.length})`
                : activeBucket === 'accepted'
                ? `Accepted (${acceptedItems})`
                : activeBucket === 'dumped'
                ? `Dumped (${dumpedItems})`
                : `Rejected (${rejectedItems})`}
            </CardTitle>
            <div className="flex items-center gap-1.5">
              <Button
                size="sm"
                variant={activeBucket === 'pending' ? 'default' : 'outline'}
                onClick={() => setActiveBucket('pending')}
              >
                Pending ({items.filter((i) => pendingReviewStates.has((i.item_state || i.status || 'PENDING').toUpperCase())).length})
              </Button>
              <Button
                size="sm"
                variant={activeBucket === 'accepted' ? 'default' : 'outline'}
                onClick={() => setActiveBucket('accepted')}
              >
                Accepted ({acceptedItems})
              </Button>
              <Button
                size="sm"
                variant={activeBucket === 'rejected' ? 'default' : 'outline'}
                onClick={() => setActiveBucket('rejected')}
              >
                Rejected ({rejectedItems})
              </Button>
              <Button
                size="sm"
                variant={activeBucket === 'dumped' ? 'default' : 'outline'}
                onClick={() => setActiveBucket('dumped')}
              >
                <Trash2Icon className="mr-1 size-3.5" /> Dumped ({dumpedItems})
              </Button>
              {activeBucket === 'rejected' && rejectedItems > 0 && (
                <Button
                  size="sm"
                  variant="destructive"
                  disabled={actionBusy}
                  onClick={async () => {
                    try {
                      setActionBusy(true)
                      const res = await dispatchRejectedToAnnotator(id)
                      await loadData()
                      alert(`Sent ${res.dispatched_count} rejected image(s) back to ${assignment?.assignee_username || `Annotator #${res.annotator_id}`} for correction!`)
                    } catch (err: unknown) {
                      alert(err instanceof Error ? err.message : 'Failed to send rejected images back')
                    } finally {
                      setActionBusy(false)
                    }
                  }}
                >
                  <SendIcon className="mr-1.5 size-3.5" /> Send Back to Annotator ({rejectedItems})
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent>
            {visibleItems.length === 0 ? (
              <div className="py-8 text-center text-muted-foreground">
                {activeBucket === 'pending'
                  ? 'All submitted images in this batch have been reviewed. Check the Accepted or Rejected tabs.'
                  : activeBucket === 'accepted'
                  ? 'No accepted images in this batch yet.'
                  : 'No rejected images in this batch.'}
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>File ID</TableHead>
                    <TableHead>Path</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Review Note</TableHead>
                    <TableHead className="text-right">Review Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {visibleItems.map((item) => {
                    const state = (item.item_state || item.status || 'PENDING').toUpperCase()
                    const canReview = ['SUBMITTED', 'UPLOAD_PENDING', 'BACKGROUND_DECLARED', 'VERIFIED_COMPLETE', 'COMPLETED'].includes(state)
                    return (
                    <TableRow key={item.id}>
                      <TableCell className="font-mono text-xs">{item.file_id}</TableCell>
                      <TableCell className="font-mono text-xs">
                        <button
                          type="button"
                          onClick={() => openInspector(item)}
                          className="flex items-center gap-2 text-primary hover:underline text-left"
                        >
                          <ImageIcon className="size-3.5 text-primary-text shrink-0" />
                          {item.file_path || item.normalized_path || `File #${item.file_id}`}
                        </button>
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            ['VERIFIED_COMPLETE', 'COMPLETED'].includes(state)
                              ? 'default'
                              : state === 'REJECTED'
                              ? 'destructive'
                              : canReview
                              ? 'secondary'
                              : 'outline'
                          }
                        >
                          {state}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground max-w-xs truncate">
                        {item.error || '—'}
                      </TableCell>
                      <TableCell className="text-right space-x-1.5 whitespace-nowrap">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => openInspector(item)}
                        >
                          <EyeIcon className="mr-1 size-3.5" /> Inspect
                        </Button>
                      </TableCell>
                    </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Visual Annotation & JSON Inspector Modal */}
      <Dialog open={Boolean(inspectPayload || inspectLoading || inspectError)} onOpenChange={(open) => !open && closeInspector()}>
        <DialogContent className="max-w-6xl w-[calc(100vw-2rem)] max-h-[92vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-base font-semibold truncate">
              {inspectPayload?.file_path || 'Annotation Inspector'}
            </DialogTitle>
            <DialogDescription className="text-xs flex items-center gap-3">
              <span>Item #{inspectPayload?.item_id}</span>
              <span>Status: <strong>{inspectPayload?.item_state}</strong></span>
              <span>Shapes: <strong>{inspectPayload?.annotation_json?.shapes?.length ?? 0}</strong></span>
            </DialogDescription>
          </DialogHeader>

          {inspectLoading ? (
            <div className="py-12 text-center text-sm text-muted-foreground">Loading image and JSON annotation...</div>
          ) : inspectError ? (
            <div className="rounded-md bg-destructive/15 p-4 text-sm text-destructive">{inspectError}</div>
          ) : inspectPayload && (
            <div className="space-y-3 pt-2">
              {/* Annotated Image with SVG Boxes/Polygons Overlay */}
              <div className="space-y-2">
                <div className="text-xs font-semibold text-muted-foreground">Annotated Image Preview</div>
                <div className="relative w-full rounded-md border bg-black/5 overflow-hidden flex items-center justify-center">
                  {inspectImageUrl ? (
                    <div className="relative inline-block max-w-full">
                      <img
                        src={inspectImageUrl}
                        alt={inspectPayload.file_path}
                        className="block max-h-[65vh] w-auto h-auto"
                        onLoad={(e) => {
                          const im = e.currentTarget
                          if (im.naturalWidth && im.naturalHeight) {
                            setImgNaturalSize({ w: im.naturalWidth, h: im.naturalHeight })
                          }
                        }}
                      />
                      <svg
                        viewBox={`0 0 ${inspectPayload.annotation_json?.imageWidth || imgNaturalSize.w} ${inspectPayload.annotation_json?.imageHeight || imgNaturalSize.h}`}
                        preserveAspectRatio="none"
                        className="absolute inset-0 w-full h-full pointer-events-none"
                      >
                        {(inspectPayload.annotation_json?.shapes || []).map((shp, idx) => {
                          const pts = shp.points || []
                          const st = (shp.shape_type || '').toLowerCase()
                          const labelText = shp.score !== undefined
                            ? `${shp.label || 'object'} (${Number(shp.score).toFixed(2)})`
                            : (shp.label || 'object')
                          if (st === 'rectangle' && pts.length >= 2) {
                            const x = Math.min(pts[0][0], pts[1][0])
                            const y = Math.min(pts[0][1], pts[1][1])
                            const w = Math.abs(pts[1][0] - pts[0][0])
                            const h = Math.abs(pts[1][1] - pts[0][1])
                            return (
                              <g key={idx}>
                                <rect
                                  x={x}
                                  y={y}
                                  width={w}
                                  height={h}
                                  fill="rgba(16, 185, 129, 0.15)"
                                  stroke="#10b981"
                                  strokeWidth="2.5"
                                  vectorEffect="non-scaling-stroke"
                                />
                                <rect x={x} y={Math.max(0, y - 20)} width={Math.max(60, labelText.length * 7)} height={20} fill="#10b981" />
                                <text x={x + 4} y={Math.max(14, y - 5)} fill="#ffffff" fontSize="13" fontWeight="bold">
                                  {labelText}
                                </text>
                              </g>
                            )
                          }
                          if (pts.length >= 3) {
                            const polyPts = pts.map((p) => `${p[0]},${p[1]}`).join(' ')
                            const x0 = pts[0][0]
                            const y0 = pts[0][1]
                            return (
                              <g key={idx}>
                                <polygon
                                  points={polyPts}
                                  fill="rgba(59, 130, 246, 0.25)"
                                  stroke="#3b82f6"
                                  strokeWidth="2.5"
                                  vectorEffect="non-scaling-stroke"
                                />
                                <rect x={x0} y={Math.max(0, y0 - 20)} width={Math.max(60, labelText.length * 7)} height={20} fill="#3b82f6" />
                                <text x={x0 + 4} y={Math.max(14, y0 - 5)} fill="#ffffff" fontSize="13" fontWeight="bold">
                                  {labelText}
                                </text>
                              </g>
                            )
                          }
                          return null
                        })}
                      </svg>
                    </div>
                  ) : (
                    <div className="py-12 text-xs text-muted-foreground">Image preview unavailable</div>
                  )}
                </div>

                {/* Approve / Reject & Prev / Next Controls inside Inspector */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      className="bg-emerald-600 hover:bg-emerald-700 text-white"
                      onClick={async () => {
                        const curId = inspectPayload.item_id
                        await runAction(() => decideItemReview(curId, 'ACCEPT'))
                        await advanceAfterDecision(curId)
                      }}
                      disabled={actionBusy}
                    >
                      <CheckCircle2Icon className="mr-1.5 size-4" /> Accept Annotation
                    </Button>
                    <Button
                      size="sm"
                      variant="destructive"
                      onClick={async () => {
                        const curId = inspectPayload.item_id
                        const comment = prompt('Enter mandatory rejection reason & correction instructions for the annotator:')
                        if (comment === null) return
                        if (!comment.trim()) {
                          alert('Rejection comment is mandatory.')
                          return
                        }
                        await runAction(() => decideItemReview(curId, 'REJECT', comment.trim()))
                        await advanceAfterDecision(curId)
                      }}
                      disabled={actionBusy}
                    >
                      <XCircleIcon className="mr-1.5 size-4" /> Reject & Reassign
                    </Button>
                    <Button
                      size="sm"
                      className="bg-amber-600 hover:bg-amber-700 text-white"
                      onClick={async () => {
                        const curId = inspectPayload.item_id
                        await runAction(() => decideItemReview(curId, 'DUMP'))
                        await advanceAfterDecision(curId)
                      }}
                      disabled={actionBusy}
                    >
                      <Trash2Icon className="mr-1.5 size-4" /> Dump
                    </Button>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={actionBusy || inspectIndex <= 0}
                      onClick={() => openInspector(visibleItems[inspectIndex - 1])}
                    >
                      <ChevronLeftIcon className="mr-1 size-4" /> Prev
                    </Button>
                    {inspectIndex >= 0 && (
                      <span className="text-xs font-mono text-muted-foreground px-1">
                        {inspectIndex + 1} / {visibleItems.length}
                      </span>
                    )}
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={actionBusy || inspectIndex < 0 || inspectIndex >= visibleItems.length - 1}
                      onClick={() => openInspector(visibleItems[inspectIndex + 1])}
                    >
                      Next <ChevronRightIcon className="ml-1 size-4" />
                    </Button>
                  </div>
                </div>
              </div>

              {/* Collapsible Raw JSON Annotation Dropdown */}
              <div className="border rounded-md">
                <button
                  type="button"
                  onClick={() => setShowJson((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-2 text-xs font-semibold text-muted-foreground hover:bg-muted/40 transition-colors"
                >
                  <span>Annotation JSON ({inspectPayload.annotation_json?.shapes?.length ?? 0} shapes)</span>
                  {showJson ? <ChevronUpIcon className="size-4" /> : <ChevronDownIcon className="size-4" />}
                </button>
                {showJson && (
                  <pre className="max-h-[45vh] overflow-auto border-t bg-muted/40 p-3 text-[11px] font-mono leading-relaxed">
                    {inspectPayload.annotation_json
                      ? JSON.stringify(inspectPayload.annotation_json, null, 2)
                      : 'No JSON annotation found for this image.'}
                  </pre>
                )}
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
