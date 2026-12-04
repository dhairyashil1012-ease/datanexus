import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  getDataset,
  listDatasetDirectories,
  listDatasetFiles,
  triggerCatalogScan,
  Dataset,
  DatasetDirectory,
  DatasetFile,
} from '@/api/annotation'
import { ArrowLeftIcon, RefreshCwIcon, FolderIcon, ImageIcon, PlusIcon } from 'lucide-react'

export function DatasetDetailPage() {
  const { datasetId } = useParams<{ datasetId: string }>()
  const id = Number(datasetId)

  const [dataset, setDataset] = useState<Dataset | null>(null)
  const [directories, setDirectories] = useState<DatasetDirectory[]>([])
  const [files, setFiles] = useState<DatasetFile[]>([])
  const [loading, setLoading] = useState(true)
  const [scanning, setScanning] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadAll = useCallback(async () => {
    if (!id) return
    try {
      setLoading(true)
      const [ds, dirs, fls] = await Promise.all([
        getDataset(id),
        listDatasetDirectories(id),
        listDatasetFiles(id, { limit: 100 }),
      ])
      setDataset(ds)
      setDirectories(dirs)
      setFiles(fls)
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load dataset details')
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  const handleScan = async () => {
    if (!id) return
    try {
      setScanning(true)
      await triggerCatalogScan(id)
      await loadAll()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Scan request failed')
    } finally {
      setScanning(false)
    }
  }

  if (loading && !dataset) {
    return (
      <div className="flex h-64 items-center justify-center text-muted-foreground">
        Loading dataset details...
      </div>
    )
  }

  return (
    <>
      <Topbar
        title={dataset ? `Dataset: ${dataset.name}` : 'Dataset Detail'}
        right={
          <div className="flex items-center gap-2">
            <Button asChild variant="outline" size="sm">
              <Link to="/annotation/datasets">
                <ArrowLeftIcon className="mr-1.5 size-3.5" /> Back
              </Link>
            </Button>
            <Button variant="outline" size="sm" onClick={handleScan} disabled={scanning}>
              <RefreshCwIcon className={`mr-1.5 size-3.5 ${scanning ? 'animate-spin' : ''}`} />
              Rescan Catalog
            </Button>
            <Button asChild size="sm">
              <Link to={`/annotation/assignments/new?dataset_id=${id}`}>
                <PlusIcon className="mr-1.5 size-3.5" /> New Assignment
              </Link>
            </Button>
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md bg-destructive/15 p-4 text-sm text-destructive">{error}</div>
        )}

        {dataset && (
          <Card>
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between">
                <div>
                  <CardTitle className="text-xl">{dataset.title || dataset.name}</CardTitle>
                  <CardDescription className="font-mono text-xs mt-1">
                    {dataset.remote_path} ({dataset.remote_name})
                  </CardDescription>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant={dataset.catalog_state === 'READY' ? 'default' : 'secondary'}>
                    Catalog: {dataset.catalog_state}
                  </Badge>
                  <Badge variant="outline">Version: {dataset.current_catalog_version || 'None'}</Badge>
                </div>
              </div>
            </CardHeader>
          </Card>
        )}

        <Tabs defaultValue="directories">
          <TabsList>
            <TabsTrigger value="directories">Directory Hierarchy ({directories.length})</TabsTrigger>
            <TabsTrigger value="files">Catalog Files ({files.length})</TabsTrigger>
          </TabsList>

          <TabsContent value="directories" className="mt-4">
            <Card>
              <CardContent className="pt-6">
                {directories.length === 0 ? (
                  <div className="py-8 text-center text-muted-foreground">
                    No directories indexed yet. Trigger a catalog scan.
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Directory Path</TableHead>
                        <TableHead className="text-right">Direct Images</TableHead>
                        <TableHead className="text-right">Direct Annotations (JSON)</TableHead>
                        <TableHead className="text-right">Recursive Images</TableHead>
                        <TableHead className="text-right">Recursive JSON</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {directories.map((dir) => (
                        <TableRow key={dir.id}>
                          <TableCell className="font-mono text-xs flex items-center gap-2">
                            <FolderIcon className="size-4 text-yellow-text" />
                            {dir.normalized_path || '/ (root)'}
                          </TableCell>
                          <TableCell className="text-right">{dir.direct_image_count}</TableCell>
                          <TableCell className="text-right">{dir.direct_json_count}</TableCell>
                          <TableCell className="text-right font-semibold">
                            {dir.recursive_image_count}
                          </TableCell>
                          <TableCell className="text-right font-semibold">
                            {dir.recursive_json_count}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="files" className="mt-4">
            <Card>
              <CardContent className="pt-6">
                {files.length === 0 ? (
                  <div className="py-8 text-center text-muted-foreground">
                    No files found in catalog.
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>File Path</TableHead>
                        <TableHead>Category</TableHead>
                        <TableHead>Size (bytes)</TableHead>
                        <TableHead>State</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {files.map((file) => (
                        <TableRow key={file.id}>
                          <TableCell className="font-mono text-xs flex items-center gap-2">
                            <ImageIcon className="size-3.5 text-primary-text" />
                            {file.normalized_path}
                          </TableCell>
                          <TableCell>
                            <Badge variant="outline">{file.category}</Badge>
                          </TableCell>
                          <TableCell>{file.size.toLocaleString()}</TableCell>
                          <TableCell>
                            <Badge
                              variant={
                                file.file_state === 'ELIGIBLE'
                                  ? 'default'
                                  : file.file_state === 'ASSIGNED'
                                    ? 'secondary'
                                    : 'destructive'
                              }
                            >
                              {file.file_state}
                            </Badge>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>
    </>
  )
}
