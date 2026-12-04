import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  PlusIcon,
  FolderKanbanIcon,
  ArrowRightIcon,
  Trash2Icon,
  EditIcon,
  CalendarIcon,
  ClockIcon,
  AlertTriangleIcon,
} from 'lucide-react'
import { toast } from 'sonner'

import { Topbar } from '@/components/layout/Topbar'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { listProjects, deleteProject, updateProject, Project } from '@/api/projects'

export function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  // Delete modal state
  const [projectToDelete, setProjectToDelete] = useState<Project | null>(null)
  const [confirmNameInput, setConfirmNameInput] = useState('')
  const [deleting, setDeleting] = useState(false)

  // Edit modal state
  const [projectToEdit, setProjectToEdit] = useState<Project | null>(null)
  const [editName, setEditName] = useState('')
  const [editDesc, setEditDesc] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)

  useEffect(() => {
    loadProjects()
  }, [])

  const loadProjects = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await listProjects()
      setProjects(data)
    } catch (err: any) {
      setError(err?.message || 'Failed to load projects')
    } finally {
      setLoading(false)
    }
  }

  const handleDelete = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!projectToDelete) return
    if (confirmNameInput.trim() !== projectToDelete.name.trim()) {
      toast.error('Project name confirmation does not match')
      return
    }

    setDeleting(true)
    try {
      await deleteProject(projectToDelete.id)
      toast.success(`Project "${projectToDelete.name}" and all associated data were safely removed`)
      setProjectToDelete(null)
      setConfirmNameInput('')
      loadProjects()
    } catch (err: any) {
      toast.error(err?.message || 'Failed to delete project')
    } finally {
      setDeleting(false)
    }
  }

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!projectToEdit) return
    if (!editName.trim()) {
      toast.error('Project name is required')
      return
    }

    setSavingEdit(true)
    try {
      await updateProject(projectToEdit.id, {
        name: editName.trim(),
        description: editDesc.trim(),
      })
      toast.success('Project updated successfully')
      setProjectToEdit(null)
      loadProjects()
    } catch (err: any) {
      toast.error(err?.message || 'Failed to update project')
    } finally {
      setSavingEdit(false)
    }
  }

  const openEditModal = (p: Project, e: React.MouseEvent) => {
    e.stopPropagation()
    projectToEdit && setProjectToEdit(null)
    setEditName(p.name)
    setEditDesc(p.description || '')
    setProjectToEdit(p)
  }

  const openDeleteModal = (p: Project, e: React.MouseEvent) => {
    e.stopPropagation()
    setConfirmNameInput('')
    setProjectToDelete(p)
  }

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'ACTIVE':
        return <Badge variant="default">Active</Badge>
      case 'COLLECTION':
        return <Badge variant="secondary" className="bg-yellow-lightest text-yellow-text border-transparent">Collecting</Badge>
      case 'CURATION':
        return <Badge variant="secondary" className="bg-purple-lightest text-purple-text border-transparent">Curating</Badge>
      case 'ANNOTATION':
        return <Badge variant="secondary" className="bg-primary-lightest text-primary-text border-transparent">Annotating</Badge>
      case 'COMPLETED':
        return <Badge variant="secondary" className="bg-green-lightest text-green-text border-transparent">Completed</Badge>
      case 'ARCHIVED':
        return <Badge variant="outline" className="text-muted-foreground">Archived</Badge>
      default:
        return <Badge variant="outline">{status}</Badge>
    }
  }

  return (
    <>
      <Topbar
        title="DataNexus Projects"
        right={
          <Button asChild size="sm">
            <Link to="/projects/new">
              <PlusIcon className="size-4 mr-1.5" /> Create Project
            </Link>
          </Button>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        <div>
          <h2 className="text-xl font-bold tracking-tight">DataNexus Projects</h2>
          <p className="text-sm text-muted-foreground">
            Unified workspaces linking image collection, quality filtering, annotator assignments, review, and final datasets.
          </p>
        </div>

        {error && (
          <div className="rounded-md border border-line-red bg-red-lightest p-4 text-sm text-red-text">
            {error}
          </div>
        )}

        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {[1, 2, 3].map((i) => (
              <Card key={i} className="animate-pulse h-52 bg-muted/40" />
            ))}
          </div>
        ) : projects.length === 0 ? (
          <Card className="flex flex-col items-center justify-center p-14 text-center border-dashed">
            <FolderKanbanIcon className="size-12 text-muted-foreground/60 mb-3" />
            <CardTitle className="text-lg">No projects yet</CardTitle>
            <CardDescription className="max-w-md mt-1 mb-5">
              Create your first DataNexus project to get started with data collection and annotation.
            </CardDescription>
            <Button asChild size="default">
              <Link to="/projects/new">
                <PlusIcon className="size-4 mr-1.5" /> Create Project
              </Link>
            </Button>
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {projects.map((p) => {
              const curationPct = Math.min(100, Math.round(((p.curated_images_count || 0) / Math.max(1, p.target_count)) * 100))
              const annotationPct = Math.min(100, Math.round(((p.annotated_images_count || 0) / Math.max(1, p.target_count)) * 100))
              const createdDate = new Date(p.created_at).toLocaleDateString(undefined, {
                month: 'short',
                day: 'numeric',
                year: 'numeric',
              })
              const updatedDate = new Date(p.updated_at).toLocaleDateString(undefined, {
                month: 'short',
                day: 'numeric',
              })

              return (
                <Card key={p.id} className="flex flex-col justify-between hover:border-primary/50 transition-colors shadow-sm">
                  <CardHeader className="pb-3">
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant="outline" className="font-mono text-[11px] font-semibold">{p.project_code}</Badge>
                      <div className="flex items-center gap-1.5">
                        {getStatusBadge(p.status)}
                      </div>
                    </div>
                    <CardTitle className="text-base font-semibold mt-2 text-txt">
                      <Link to={`/projects/${p.id}`} className="text-txt hover:text-primary-text transition-colors">
                        {p.name}
                      </Link>
                    </CardTitle>
                    <CardDescription className="line-clamp-2 text-xs">
                      {p.description || 'No description provided.'}
                    </CardDescription>
                  </CardHeader>

                  <CardContent className="flex flex-col gap-4">
                    <div className="flex flex-wrap gap-1.5">
                      <Badge variant="secondary" className="text-[11px]">
                        {p.task_type.replace('_', ' ')}
                      </Badge>
                      {p.target_labels?.slice(0, 3).map((l, i) => (
                        <Badge key={i} variant="outline" className="text-[11px] text-muted-foreground">
                          {l}
                        </Badge>
                      ))}
                      {(p.target_labels?.length || 0) > 3 && (
                        <span className="text-[11px] text-muted-foreground self-center">
                          +{p.target_labels.length - 3} more
                        </span>
                      )}
                    </div>

                    <div className="space-y-2 text-xs">
                      <div className="flex justify-between text-muted-foreground">
                        <span>Collection: {p.curated_images_count || 0} / {p.target_count}</span>
                        <span className="font-medium text-foreground">{curationPct}%</span>
                      </div>
                      <Progress value={curationPct} className="h-1.5" />

                      <div className="flex justify-between text-muted-foreground">
                        <span>Annotation: {p.annotated_images_count || 0} / {p.target_count}</span>
                        <span className="font-medium text-foreground">{annotationPct}%</span>
                      </div>
                      <Progress value={annotationPct} className="h-1.5 bg-muted" />
                    </div>

                    <div className="flex items-center justify-between text-[11px] text-muted-foreground pt-1">
                      <span className="flex items-center gap-1">
                        <CalendarIcon className="size-3" /> Created: {createdDate}
                      </span>
                      <span className="flex items-center gap-1">
                        <ClockIcon className="size-3" /> Active: {updatedDate}
                      </span>
                    </div>

                    <div className="flex items-center justify-between pt-2 border-t text-xs">
                      <div className="flex items-center gap-2">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={(e) => openEditModal(p, e)}
                          className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
                          title="Edit Project"
                        >
                          <EditIcon className="size-3.5 mr-1" /> Edit
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={(e) => openDeleteModal(p, e)}
                          className="h-7 px-2 text-xs text-red-text hover:bg-red-lightest"
                          title="Delete Project"
                        >
                          <Trash2Icon className="size-3.5 mr-1" /> Delete
                        </Button>
                      </div>
                      <Button asChild size="sm" className="h-7 px-2.5 text-xs">
                        <Link to={`/projects/${p.id}`}>
                          Open <ArrowRightIcon className="size-3.5 ml-1" />
                        </Link>
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              )
            })}
          </div>
        )}
      </div>

      {/* Safe Delete Confirmation Dialog */}
      {projectToDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/80 backdrop-blur-sm p-4">
          <Card className="w-full max-w-md border-destructive/50 shadow-lg">
            <CardHeader className="pb-3">
              <div className="flex items-center gap-2 text-destructive">
                <AlertTriangleIcon className="size-5 shrink-0" />
                <CardTitle className="text-base">Confirm Permanent Project Deletion</CardTitle>
              </div>
              <CardDescription className="text-xs pt-1">
                This action is non-reversible. It will permanently remove <strong>{projectToDelete.name}</strong>, along with all associated sourcing jobs, curated assets, and annotation assignments.
              </CardDescription>
            </CardHeader>
            <form onSubmit={handleDelete}>
              <CardContent className="space-y-3 pb-3">
                <p className="text-xs text-muted-foreground">
                  Please type the project name <code className="font-semibold text-foreground bg-muted px-1 py-0.5 rounded">{projectToDelete.name}</code> to confirm:
                </p>
                <Input
                  value={confirmNameInput}
                  onChange={(e) => setConfirmNameInput(e.target.value)}
                  placeholder={projectToDelete.name}
                  className="h-9 text-xs"
                  autoFocus
                />
              </CardContent>
              <div className="flex items-center justify-end gap-2 p-4 pt-2 border-t">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setProjectToDelete(null)}
                  disabled={deleting}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="destructive"
                  size="sm"
                  disabled={deleting || confirmNameInput.trim() !== projectToDelete.name.trim()}
                >
                  {deleting ? 'Deleting...' : 'Permanently Delete'}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {/* Edit Project Dialog */}
      {projectToEdit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/80 backdrop-blur-sm p-4">
          <Card className="w-full max-w-md shadow-lg">
            <CardHeader className="pb-3">
              <div className="flex items-center gap-2">
                <EditIcon className="size-5 text-primary shrink-0" />
                <CardTitle className="text-base">Edit Project Information</CardTitle>
              </div>
            </CardHeader>
            <form onSubmit={handleEditSubmit}>
              <CardContent className="space-y-4 pb-3">
                <div className="space-y-1.5">
                  <Label className="text-xs font-medium">Project Name</Label>
                  <Input
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    required
                    className="h-9 text-xs"
                    autoFocus
                  />
                </div>
                <div className="space-y-1.5">
                  <Label className="text-xs font-medium">Description</Label>
                  <Textarea
                    value={editDesc}
                    onChange={(e) => setEditDesc(e.target.value)}
                    rows={3}
                    className="text-xs"
                  />
                </div>
              </CardContent>
              <div className="flex items-center justify-end gap-2 p-4 pt-2 border-t">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setProjectToEdit(null)}
                  disabled={savingEdit}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  size="sm"
                  disabled={savingEdit || !editName.trim()}
                >
                  {savingEdit ? 'Saving...' : 'Save Changes'}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}
    </>
  )
}
