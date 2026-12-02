import React, { useEffect, useState } from 'react'
import {
  FolderIcon,
  FolderPlusIcon,
  RefreshCwIcon,
  ArrowUpIcon,
  CheckCircle2Icon,
  XCircleIcon,
  ShieldCheckIcon,
  ChevronRightIcon,
  FolderOpenIcon,
  HardDriveIcon,
  Loader2Icon,
} from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { listNasFolders, createNasFolder, testNasAccess } from '@/api/nas'

interface NasFileExplorerProps {
  initialPath?: string
  onSelectPath?: (path: string) => void
  selectable?: boolean
  selectedPath?: string
  className?: string
}

export function NasFileExplorer({
  initialPath = '',
  onSelectPath,
  selectable = true,
  selectedPath,
  className = '',
}: NasFileExplorerProps) {
  const [currentPath, setCurrentPath] = useState<string>(initialPath)
  const [parentPath, setParentPath] = useState<string | null>(null)
  const [folders, setFolders] = useState<string[]>([])
  const [loading, setLoading] = useState<boolean>(true)
  const [refreshing, setRefreshing] = useState<boolean>(false)
  const [newFolderName, setNewFolderName] = useState<string>('')
  const [showCreateFolder, setShowCreateFolder] = useState<boolean>(false)
  const [creatingFolder, setCreatingFolder] = useState<boolean>(false)
  const [accessTesting, setAccessTesting] = useState<boolean>(false)
  const [accessResult, setAccessResult] = useState<{
    read_access: boolean
    write_access: boolean
    message: string
  } | null>(null)

  const loadDirectory = async (path: string) => {
    setLoading(true)
    setAccessResult(null)
    try {
      const res = await listNasFolders(path)
      setCurrentPath(res.current_path || '')
      setParentPath(res.parent_path ?? null)
      setFolders(res.folders || [])
    } catch (err: any) {
      toast.error(err?.message || 'Failed to list NAS directory')
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  useEffect(() => {
    loadDirectory(initialPath)
  }, [initialPath])

  const handleRefresh = () => {
    setRefreshing(true)
    loadDirectory(currentPath)
  }

  const handleNavigate = (folderName: string) => {
    const next = currentPath ? `${currentPath}/${folderName}` : folderName
    loadDirectory(next)
  }

  const handleNavigateUp = () => {
    if (parentPath !== null) {
      loadDirectory(parentPath)
    }
  }

  const handleBreadcrumbClick = (index: number, segments: string[]) => {
    if (index === -1) {
      loadDirectory('')
    } else {
      const target = segments.slice(0, index + 1).join('/')
      loadDirectory(target)
    }
  }

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault()
    const name = newFolderName.trim()
    if (!name) return

    setCreatingFolder(true)
    const targetPath = currentPath ? `${currentPath}/${name}` : name
    try {
      await createNasFolder(targetPath)
      toast.success(`Created folder "${name}"`)
      setNewFolderName('')
      setShowCreateFolder(false)
      loadDirectory(currentPath)
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create folder')
    } finally {
      setCreatingFolder(false)
    }
  }

  const handleTestAccess = async () => {
    setAccessTesting(true)
    try {
      const res = await testNasAccess(currentPath)
      setAccessResult(res)
      if (res.read_access && res.write_access) {
        toast.success('Read & write access verified!')
      } else {
        toast.warning(res.message || 'Access test had issues')
      }
    } catch (err: any) {
      toast.error(err?.message || 'Failed to test NAS folder access')
    } finally {
      setAccessTesting(false)
    }
  }

  const pathSegments = currentPath ? currentPath.split('/').filter(Boolean) : []
  const isSelected = selectedPath === currentPath

  return (
    <Card className={`border shadow-sm ${className}`}>
      <CardHeader className="p-4 pb-3 border-b bg-muted/20">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <HardDriveIcon className="size-5 text-primary" />
            <CardTitle className="text-sm font-semibold">NAS Directory Browser</CardTitle>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleRefresh}
              disabled={loading || refreshing}
              className="h-8 px-2 text-xs"
              title="Refresh Directory"
            >
              <RefreshCwIcon className={`size-3.5 mr-1 ${refreshing ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setShowCreateFolder(!showCreateFolder)}
              className="h-8 px-2 text-xs"
            >
              <FolderPlusIcon className="size-3.5 mr-1" />
              New Folder
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleTestAccess}
              disabled={accessTesting}
              className="h-8 px-2 text-xs"
            >
              <ShieldCheckIcon className="size-3.5 mr-1 text-emerald-600" />
              {accessTesting ? 'Testing...' : 'Test Access'}
            </Button>
          </div>
        </div>

        {/* Breadcrumb Navigation */}
        <div className="flex flex-wrap items-center gap-1 pt-2 text-xs text-muted-foreground">
          <button
            type="button"
            onClick={() => handleBreadcrumbClick(-1, pathSegments)}
            className="flex items-center hover:text-foreground font-medium px-1.5 py-0.5 rounded hover:bg-muted"
          >
            Root
          </button>
          {pathSegments.map((segment, idx) => (
            <React.Fragment key={idx}>
              <ChevronRightIcon className="size-3.5 text-muted-foreground/60 shrink-0" />
              <button
                type="button"
                onClick={() => handleBreadcrumbClick(idx, pathSegments)}
                className={`flex items-center px-1.5 py-0.5 rounded hover:bg-muted font-medium ${
                  idx === pathSegments.length - 1 ? 'text-foreground font-semibold bg-muted/50' : 'hover:text-foreground'
                }`}
              >
                {segment}
              </button>
            </React.Fragment>
          ))}
        </div>
      </CardHeader>

      <CardContent className="p-4 space-y-3">
        {/* Access test results badge */}
        {accessResult && (
          <div
            className={`p-2.5 rounded-md text-xs flex items-center justify-between border ${
              accessResult.read_access && accessResult.write_access
                ? 'bg-emerald-50 text-emerald-800 border-emerald-200 dark:bg-emerald-950/30 dark:text-emerald-300 dark:border-emerald-800'
                : 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/30 dark:text-amber-300 dark:border-amber-800'
            }`}
          >
            <div className="flex items-center gap-2">
              {accessResult.read_access && accessResult.write_access ? (
                <CheckCircle2Icon className="size-4 text-emerald-600 shrink-0" />
              ) : (
                <XCircleIcon className="size-4 text-amber-600 shrink-0" />
              )}
              <span>{accessResult.message}</span>
            </div>
            <div className="flex items-center gap-1.5 font-medium">
              <Badge variant={accessResult.read_access ? 'default' : 'destructive'} className="text-[10px] h-4">
                Read: {accessResult.read_access ? 'OK' : 'DENIED'}
              </Badge>
              <Badge variant={accessResult.write_access ? 'default' : 'destructive'} className="text-[10px] h-4">
                Write: {accessResult.write_access ? 'OK' : 'DENIED'}
              </Badge>
            </div>
          </div>
        )}

        {/* New Folder Inline Form */}
        {showCreateFolder && (
          <form onSubmit={handleCreateFolder} className="flex items-center gap-2 p-2 rounded-md bg-muted/40 border">
            <FolderPlusIcon className="size-4 text-muted-foreground ml-1 shrink-0" />
            <Input
              type="text"
              placeholder="Folder name"
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              className="h-8 text-xs bg-background"
              autoFocus
            />
            <Button type="submit" size="sm" className="h-8 px-3 text-xs" disabled={creatingFolder || !newFolderName.trim()}>
              {creatingFolder ? 'Creating...' : 'Create'}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setShowCreateFolder(false)}
              className="h-8 px-2 text-xs"
            >
              Cancel
            </Button>
          </form>
        )}

        {/* Folder items grid / list */}
        <div className="min-h-[160px] max-h-[300px] overflow-y-auto border rounded-md divide-y bg-background">
          {parentPath !== null && (
            <div
              onClick={handleNavigateUp}
              className="flex items-center gap-2 p-2 px-3 text-xs text-muted-foreground hover:bg-muted/50 cursor-pointer font-medium select-none"
            >
              <ArrowUpIcon className="size-4 text-muted-foreground" />
              <span>.. (Parent Directory)</span>
            </div>
          )}

          {loading ? (
            <div className="flex flex-col items-center justify-center p-8 text-muted-foreground gap-2">
              <Loader2Icon className="size-5 animate-spin" />
              <span className="text-xs">Loading NAS directory...</span>
            </div>
          ) : folders.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-8 text-muted-foreground gap-1.5">
              <FolderOpenIcon className="size-6 text-muted-foreground/50" />
              <span className="text-xs font-medium">No subdirectories found in this folder</span>
              <span className="text-[11px] text-muted-foreground/70">
                You can create a new folder or select this path directly.
              </span>
            </div>
          ) : (
            folders.map((name) => (
              <div
                key={name}
                onClick={() => handleNavigate(name)}
                className="flex items-center justify-between p-2.5 px-3 text-xs hover:bg-muted/60 cursor-pointer group transition-colors"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <FolderIcon className="size-4 text-blue-500 shrink-0 group-hover:text-blue-600" />
                  <span className="font-medium truncate">{name}</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[10px] text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity">
                    Click to open
                  </span>
                  <ChevronRightIcon className="size-3.5 text-muted-foreground/50 group-hover:text-foreground" />
                </div>
              </div>
            ))
          )}
        </div>

        {/* Current Path & Selection Bar */}
        {selectable && onSelectPath && (
          <div className="flex items-center justify-between pt-2 border-t text-xs">
            <div className="flex items-center gap-1.5 min-w-0 mr-2">
              <span className="text-muted-foreground shrink-0">Selected Path:</span>
              <code className="bg-muted px-1.5 py-0.5 rounded font-mono text-[11px] truncate">
                {currentPath ? `/${currentPath}` : '/ (Root)'}
              </code>
            </div>
            <Button
              type="button"
              size="sm"
              onClick={() => onSelectPath(currentPath)}
              variant={isSelected ? 'default' : 'outline'}
              className="h-8 px-3 text-xs shrink-0"
            >
              {isSelected ? '✓ Path Confirmed' : 'Choose This Folder'}
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
