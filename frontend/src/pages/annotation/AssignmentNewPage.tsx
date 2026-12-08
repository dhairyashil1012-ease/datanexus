import React, { useState, useEffect } from 'react'
import { useNavigate, useSearchParams, Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription, CardFooter } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import {
  listDatasets,
  listUsers,
  createAssignment,
  listDatasetDirectories,
  getDatasetEligibleCount,
  Dataset,
  UserRecord,
  DatasetDirectory,
} from '@/api/annotation'
import { ArrowLeftIcon } from 'lucide-react'

export function AssignmentNewPage() {
  const [searchParams] = useSearchParams()
  const initialDatasetId = searchParams.get('dataset_id')

  const navigate = useNavigate()
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [users, setUsers] = useState<UserRecord[]>([])
  const [directories, setDirectories] = useState<DatasetDirectory[]>([])

  const [selectedDatasetId, setSelectedDatasetId] = useState<string>(initialDatasetId || '')
  const [selectedUserId, setSelectedUserId] = useState<string>('')
  const [targetCount, setTargetCount] = useState<number>(50)
  const [selectedDir, setSelectedDir] = useState<string>('__ALL__')
  const [eligibleCount, setEligibleCount] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    async function loadMeta() {
      try {
        setLoading(true)
        const [dsList, userList] = await Promise.all([listDatasets(), listUsers()])
        setDatasets(dsList)
        setUsers(userList.filter((u) => u.is_active && u.role === 'ANNOTATOR'))
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : 'Failed to load options')
      } finally {
        setLoading(false)
      }
    }
    loadMeta()
  }, [])

  useEffect(() => {
    if (!selectedDatasetId) {
      setDirectories([])
      setEligibleCount(null)
      return
    }
    const dsId = Number(selectedDatasetId)
    listDatasetDirectories(dsId)
      .then((dirs) => setDirectories(dirs))
      .catch(() => setDirectories([]))
  }, [selectedDatasetId])

  useEffect(() => {
    if (!selectedDatasetId) {
      setEligibleCount(null)
      return
    }
    const scope = selectedDir === '__ALL__' ? '' : selectedDir
    getDatasetEligibleCount(Number(selectedDatasetId), scope, 'RECURSIVE')
      .then((res) => setEligibleCount(res.eligible_count))
      .catch(() => setEligibleCount(null))
  }, [selectedDatasetId, selectedDir])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedDatasetId || !selectedUserId) {
      setError('Please select both a dataset and an annotator.')
      return
    }
    if (eligibleCount !== null && eligibleCount === 0) {
      setError('No unassigned eligible images remain in this dataset/scope.')
      return
    }
    setError(null)
    setSubmitting(true)
    try {
      const payload = {
        dataset_id: Number(selectedDatasetId),
        annotator_id: Number(selectedUserId),
        requested_count: Number(targetCount),
        directory_scope: selectedDir === '__ALL__' ? '' : selectedDir,
        scope_type: 'RECURSIVE',
      }
      const created = await createAssignment(payload)
      navigate(`/annotation/assignments/${created.id}`)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to create assignment')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
      <Topbar
        title="Create Assignment"
        right={
          <Button asChild variant="outline" size="sm">
            <Link to="/annotation/assignments">
              <ArrowLeftIcon className="mr-1.5 size-3.5" /> Back
            </Link>
          </Button>
        }
      />

      <div className="mx-auto max-w-2xl p-6">
        <Card>
          <CardHeader>
            <CardTitle>Allocate Work to Annotator</CardTitle>
            <CardDescription>
              Select an indexed dataset, choose eligible images, and assign them to an annotator.
            </CardDescription>
          </CardHeader>
          <form onSubmit={handleSubmit}>
            <CardContent className="space-y-4">
              {error && (
                <div className="rounded-md bg-destructive/15 p-3 text-sm text-destructive">
                  {error}
                </div>
              )}

              <div className="space-y-2">
                <Label htmlFor="dataset">Target Dataset</Label>
                <Select
                  value={selectedDatasetId}
                  onValueChange={(val) => setSelectedDatasetId(val ?? '')}
                >
                  <SelectTrigger id="dataset">
                    <SelectValue placeholder="Select dataset" />
                  </SelectTrigger>
                  <SelectContent>
                    {datasets.map((ds) => (
                      <SelectItem key={ds.id} value={String(ds.id)}>
                        {ds.name} ({ds.catalog_state})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              {directories.length > 0 && (
                <div className="space-y-2">
                  <Label htmlFor="directory">Filter by Directory (Optional)</Label>
                  <Select
                    value={selectedDir}
                    onValueChange={(val) => setSelectedDir(val ?? '__ALL__')}
                  >
                    <SelectTrigger id="directory">
                      <SelectValue placeholder="All directories" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="__ALL__">All Directories</SelectItem>
                      {directories.map((dir) => (
                        <SelectItem key={dir.id} value={dir.normalized_path}>
                          {dir.normalized_path} ({dir.direct_image_count} images)
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}

              <div className="space-y-2">
                <Label htmlFor="assignee">Annotator</Label>
                <Select
                  value={selectedUserId}
                  onValueChange={(val) => setSelectedUserId(val ?? '')}
                >
                  <SelectTrigger id="assignee">
                    <SelectValue placeholder="Select annotator" />
                  </SelectTrigger>
                  <SelectContent>
                    {users.map((u) => (
                      <SelectItem key={u.id} value={String(u.id)}>
                        {u.username}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label htmlFor="target-count">Target Image Count</Label>
                  {eligibleCount !== null && (
                    <span className="text-xs text-muted-foreground">
                      Unassigned available: <strong className="text-foreground">{eligibleCount}</strong>
                    </span>
                  )}
                </div>
                <Input
                  id="target-count"
                  type="number"
                  min={1}
                  max={eligibleCount !== null && eligibleCount > 0 ? eligibleCount : 5000}
                  value={targetCount}
                  onChange={(e) => setTargetCount(Number(e.target.value))}
                />
              </div>
            </CardContent>
            <CardFooter className="flex justify-between">
              <Button asChild variant="outline" type="button">
                <Link to="/annotation/assignments">Cancel</Link>
              </Button>
              <Button type="submit" disabled={submitting || loading}>
                {submitting ? 'Creating Assignment...' : 'Create Assignment'}
              </Button>
            </CardFooter>
          </form>
        </Card>
      </div>
    </>
  )
}
