import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { listDatasets, createDataset, triggerCatalogScan, Dataset } from '@/api/annotation'
import { DatabaseIcon, PlusIcon, RefreshCwIcon, FolderTreeIcon } from 'lucide-react'

export function DatasetsPage() {
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [isDialogOpen, setIsDialogOpen] = useState(false)
  const [name, setName] = useState('')
  const [title, setTitle] = useState('')
  const [remotePath, setRemotePath] = useState('')
  const [remoteName, setRemoteName] = useState('nas_default')
  const [creating, setCreating] = useState(false)

  const loadData = async () => {
    try {
      setLoading(true)
      const data = await listDatasets()
      setDatasets(data)
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load datasets')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setCreating(true)
    try {
      await createDataset({
        name,
        title,
        remote_path: remotePath,
        remote_name: remoteName,
      })
      setIsDialogOpen(false)
      setName('')
      setTitle('')
      setRemotePath('')
      loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to create dataset')
    } finally {
      setCreating(false)
    }
  }

  const handleScan = async (id: number) => {
    try {
      await triggerCatalogScan(id)
      loadData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to trigger scan')
    }
  }

  return (
    <>
      <Topbar
        title="Annotation Datasets"
        right={
          <Button onClick={() => setIsDialogOpen(true)} size="sm">
            <PlusIcon className="mr-2 size-4" /> New Dataset
          </Button>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md bg-destructive/15 p-4 text-sm text-destructive">
            {error}
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Registered Datasets</CardTitle>
            <CardDescription>
              Datasets scanned from NAS storage available for annotation assignments.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="py-8 text-center text-muted-foreground">Loading datasets...</div>
            ) : datasets.length === 0 ? (
              <div className="py-12 text-center text-muted-foreground">
                <DatabaseIcon className="mx-auto mb-2 size-8 opacity-40" />
                No datasets registered yet. Create one or hand off from Data Sourcing.
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>ID</TableHead>
                    <TableHead>Name / Title</TableHead>
                    <TableHead>Remote Path</TableHead>
                    <TableHead>Catalog State</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {datasets.map((ds) => (
                    <TableRow key={ds.id}>
                      <TableCell className="font-mono text-xs">{ds.id}</TableCell>
                      <TableCell>
                        <Link
                          to={`/annotation/datasets/${ds.id}`}
                          className="font-medium hover:underline text-primary"
                        >
                          {ds.name}
                        </Link>
                        {ds.title && <div className="text-xs text-muted-foreground">{ds.title}</div>}
                      </TableCell>
                      <TableCell className="font-mono text-xs">{ds.remote_path}</TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            ds.catalog_state === 'READY'
                              ? 'default'
                              : ds.catalog_state === 'SCANNING'
                              ? 'secondary'
                              : 'outline'
                          }
                        >
                          {ds.catalog_state}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline">{ds.project_status}</Badge>
                      </TableCell>
                      <TableCell className="text-right space-x-2">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleScan(ds.id)}
                          title="Trigger Catalog Rescan"
                        >
                          <RefreshCwIcon className="size-3.5" />
                        </Button>
                        <Button asChild variant="outline" size="sm">
                          <Link to={`/annotation/datasets/${ds.id}`}>
                            <FolderTreeIcon className="mr-1.5 size-3.5" /> Explore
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

      <Dialog open={isDialogOpen} onOpenChange={setIsDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Register New Dataset</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreate} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="ds-name">Dataset Slug / Folder Name</Label>
              <Input
                id="ds-name"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="autonomous-vehicles-2026"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="ds-title">Display Title</Label>
              <Input
                id="ds-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Autonomous Vehicles Dataset"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="ds-path">Remote Path (relative to NAS root)</Label>
              <Input
                id="ds-path"
                required
                value={remotePath}
                onChange={(e) => setRemotePath(e.target.value)}
                placeholder="/datasets/autonomous-vehicles-2026"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="ds-remote">Remote Target</Label>
              <Input
                id="ds-remote"
                value={remoteName}
                onChange={(e) => setRemoteName(e.target.value)}
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setIsDialogOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={creating}>
                {creating ? 'Registering...' : 'Register'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  )
}
