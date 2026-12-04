import React, { useState, useEffect, useMemo } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  FolderPlusIcon,
  HardDriveIcon,
  ServerIcon,
  SparklesIcon,
  CheckIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  FolderIcon,
  FolderOpenIcon,
  ChevronRightIcon,
  ArrowUpIcon,
  Loader2Icon,
  PencilIcon,
} from 'lucide-react'
import { toast } from 'sonner'

import { Topbar } from '@/components/layout/Topbar'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Badge } from '@/components/ui/badge'
import { createProject } from '@/api/projects'
import { listNasFolders, testNasAccess, createNasFolder } from '@/api/nas'

const TASK_OPTIONS = [
  {
    id: 'OBJECT_DETECTION',
    name: 'Object Detection',
    outputContract: 'Bounding Boxes (YOLO, Pascal VOC)',
    desc: 'Localized rectangular bounding boxes with class labels and confidence scores.',
    badge: 'Boxes (Default)',
    icon: '📦',
  },
  {
    id: 'INSTANCE_SEGMENTATION',
    name: 'Instance Segmentation',
    outputContract: 'Individual Instance Masks & Polygons (LabelMe, COCO)',
    desc: 'Exact object contour boundaries and polygons separated per instance.',
    badge: 'Instance Polygons',
    icon: '✨',
  },
  {
    id: 'SEMANTIC_SEGMENTATION',
    name: 'Semantic Segmentation',
    outputContract: 'Per-pixel Class Masks',
    desc: 'Pixel-level categorical label masks covering every pixel of the target class.',
    badge: 'Pixel Masks',
    icon: '🎨',
  },
  {
    id: 'CLASSIFICATION',
    name: 'Image Classification',
    outputContract: 'Image-level Class Labels',
    desc: 'Single or multi-label categorical tags assigned to the entire image.',
    badge: 'Class Tags',
    icon: '🏷️',
  },
  {
    id: 'OCR',
    name: 'OCR & Text Recognition',
    outputContract: 'Text & Oriented Text Regions',
    desc: 'Oriented text polygon boxes with corresponding transcribed string values.',
    badge: 'Text Regions',
    icon: '📝',
  },
  {
    id: 'KEYPOINT',
    name: 'Keypoint & Pose Estimation',
    outputContract: 'Keypoint Coordinates (x, y, v)',
    desc: 'Anatomical landmarks, joint coordinates, and geometric keypoints.',
    badge: 'Landmarks',
    icon: '🦴',
  },
]

// Annotation class palette persisted to label_taxonomy[].color and rendered in annotation tools (not UI theme)
const DEFAULT_COLORS = [
  '#3B82F6', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6', '#EC4899', '#06B6D4', '#84CC16',
  '#6366F1', '#14B8A6', '#F97316', '#E11D48', '#A855F7', '#D946EF', '#0EA5E9', '#65A30D',
]

export function ProjectNewPage() {
  const navigate = useNavigate()
  const [currentStep, setCurrentStep] = useState(1)

  // Step 1: Project Information
  const [name, setName] = useState('')
  const [projectCode, setProjectCode] = useState('')
  const [targetCount, setTargetCount] = useState<string>('')
  const [description, setDescription] = useState('')
  const [labelInput, setLabelInput] = useState('')
  const [targetLabels, setTargetLabels] = useState<string[]>([])

  // Step 2: Annotation Task
  const [taskType, setTaskType] = useState('OBJECT_DETECTION')

  // Step 3: Storage Destination & NAS
  const [storageDestination, setStorageDestination] = useState<'nas' | 'local'>('nas')
  const [selectedParentDir, setSelectedParentDir] = useState<string>('/ai_data_collection')
  const [currentBrowsePath, setCurrentBrowsePath] = useState<string>('ai_data_collection')
  const [parentBrowsePath, setParentBrowsePath] = useState<string | null>('')
  const [dirFolders, setDirFolders] = useState<string[]>([])
  const [loadingFolders, setLoadingFolders] = useState<boolean>(false)
  const [projectFolderName, setProjectFolderName] = useState<string>('')
  const [isCustomFolderName, setIsCustomFolderName] = useState<boolean>(false)
  const [showCreateParentModal, setShowCreateParentModal] = useState<boolean>(false)
  const [newParentName, setNewParentName] = useState<string>('')
  const [creatingParent, setCreatingParent] = useState<boolean>(false)

  const [testingAccess, setTestingAccess] = useState(false)
  const [accessResult, setAccessResult] = useState<{ read: boolean; write: boolean; message: string } | null>(null)

  const [submitting, setSubmitting] = useState(false)

  // Compute final full NAS path
  const finalNasPath = useMemo(() => {
    const parent = selectedParentDir.trim().replace(/\/+$/, '')
    const folder = projectFolderName.trim().replace(/^\/+|\/+$/g, '')
    if (!folder) return parent
    return `${parent}/${folder}`
  }, [selectedParentDir, projectFolderName])

  // Auto-generate project code and suggested project folder name based on name
  useEffect(() => {
    if (name.trim()) {
      const slug = name
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '_')
        .slice(0, 30)
      if (!projectCode) {
        setProjectCode(`PRJ-${name.trim().slice(0, 4).toUpperCase()}-${Math.floor(1000 + Math.random() * 9000)}`)
      }
      if (!isCustomFolderName) {
        setProjectFolderName(slug)
      }
    }
  }, [name, isCustomFolderName])

  // Load directory list whenever currentBrowsePath changes or reaching step 5
  const loadDirectory = async (browsePath: string) => {
    setLoadingFolders(true)
    setAccessResult(null)
    try {
      const res = await listNasFolders(browsePath)
      setCurrentBrowsePath(res.current_path || '')
      setParentBrowsePath(res.parent_path ?? null)
      setDirFolders(res.folders || [])
    } catch (e: any) {
      console.warn('Could not list NAS folders', e)
      toast.error('Failed to browse NAS: ' + (e?.message || 'Error'))
    } finally {
      setLoadingFolders(false)
    }
  }

  useEffect(() => {
    if (currentStep === 3 && storageDestination === 'nas') {
      loadDirectory(currentBrowsePath)
    }
  }, [currentStep, storageDestination])

  const handleSelectMainDirectory = (folderName?: string) => {
    let nextPath = currentBrowsePath
    if (folderName) {
      nextPath = currentBrowsePath ? `${currentBrowsePath}/${folderName}` : folderName
    }
    const cleanNormalized = nextPath.startsWith('/') ? nextPath : `/${nextPath}`
    setSelectedParentDir(cleanNormalized)
    toast.success(`Selected main directory: ${cleanNormalized}`)
  }

  const handleNavigateFolder = (folderName: string) => {
    const next = currentBrowsePath ? `${currentBrowsePath}/${folderName}` : folderName
    loadDirectory(next)
  }

  const handleNavigateUp = () => {
    if (parentBrowsePath !== null) {
      loadDirectory(parentBrowsePath)
    }
  }

  const handleCreateParentFolder = async (e: React.FormEvent) => {
    e.preventDefault()
    const folder = newParentName.trim()
    if (!folder) return
    setCreatingParent(true)
    try {
      const fullNewPath = currentBrowsePath ? `${currentBrowsePath}/${folder}` : folder
      await createNasFolder(fullNewPath)
      toast.success(`Created NAS directory "${folder}"`)
      setNewParentName('')
      setShowCreateParentModal(false)
      await loadDirectory(currentBrowsePath)
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create directory')
    } finally {
      setCreatingParent(false)
    }
  }

  const handleTestNasAccess = async () => {
    setTestingAccess(true)
    setAccessResult(null)
    try {
      // Test the selected parent directory or full path
      const pathToTest = selectedParentDir || finalNasPath
      const res = await testNasAccess(pathToTest)
      setAccessResult({
        read: res.read_access,
        write: res.write_access,
        message: res.message || 'Access test completed',
      })
      if (res.write_access) {
        toast.success(`NAS storage access verified for ${pathToTest}!`)
      } else {
        toast.warning(res.message || 'Write access could not be confirmed')
      }
    } catch (err: any) {
      setAccessResult({
        read: false,
        write: false,
        message: err.message || 'Failed to reach NAS server',
      })
      toast.error('NAS test failed: ' + (err.message || 'Network error'))
    } finally {
      setTestingAccess(false)
    }
  }

  const canProceedToNext = () => {
    if (currentStep === 1) {
      return Boolean(name.trim())
    }
    if (currentStep === 2) {
      return Boolean(taskType)
    }
    return true
  }

  const handleNext = () => {
    if (currentStep === 1 && !name.trim()) {
      toast.error('Project Name is required')
      return
    }
    if (currentStep < 3) {
      setCurrentStep(currentStep + 1)
    }
  }

  const handlePrev = () => {
    if (currentStep > 1) {
      setCurrentStep(currentStep - 1)
    }
  }

  const addLabelsFromInput = () => {
    const parts = labelInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    if (parts.length === 0) return
    setTargetLabels((prev) => {
      const existingLower = new Set(prev.map((x) => x.toLowerCase()))
      const next = [...prev]
      for (const p of parts) {
        if (!existingLower.has(p.toLowerCase())) {
          existingLower.add(p.toLowerCase())
          next.push(p)
        }
      }
      return next
    })
    setLabelInput('')
  }

  const removeTargetLabel = (idx: number) => {
    setTargetLabels((prev) => prev.filter((_, i) => i !== idx))
  }

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault()
    if (!name.trim()) {
      toast.error('Project Name is required')
      setCurrentStep(1)
      return
    }

    setSubmitting(true)
    try {
      const cleanName = name.trim().toLowerCase()
      const pendingParts = labelInput
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
      const combinedLabels = [...targetLabels]
      const seenLower = new Set(combinedLabels.map((x) => x.toLowerCase()))
      for (const p of pendingParts) {
        if (!seenLower.has(p.toLowerCase())) {
          seenLower.add(p.toLowerCase())
          combinedLabels.push(p)
        }
      }
      const finalLabels = combinedLabels.length > 0 ? combinedLabels : [cleanName]
      const parsedCount = targetCount.trim() ? parseInt(targetCount.trim(), 10) : undefined
      const finalTarget = parsedCount && !isNaN(parsedCount) && parsedCount > 0 ? parsedCount : 100
      const defaultTaxonomy = finalLabels.map((lbl, idx) => ({
        id: idx,
        name: lbl,
        synonyms: [],
        prompts: [lbl],
        color: DEFAULT_COLORS[idx % DEFAULT_COLORS.length],
      }))

      const payload = {
        name: name.trim(),
        project_code: projectCode.trim() || undefined,
        description: description.trim() || undefined,
        task_type: taskType,
        target_labels: finalLabels,
        label_taxonomy: defaultTaxonomy,
        target_count: finalTarget,
        storage_destination: storageDestination,
        nas_path: storageDestination === 'nas' ? finalNasPath.trim() : undefined,
        ai_config: {
          sam3: {
            enabled: true,
            confidence_threshold: 0.35,
            mask_threshold: 0.5,
            mask_fineness: 0.001,
          },
          vlm: {
            enabled: false,
            provider: 'gemini',
            filter_prompt: `Is this image relevant to ${finalLabels.join(', ')}?`,
          },
          dedup: {
            enabled: true,
            threshold: 0.95,
          },
          quality_filter: {
            enabled: true,
            min_blur_score: 100.0,
            min_resolution: '640x480',
          },
        },
        source_config: {
          default_mode: 'auto',
          sources: [],
        },
        dataset_goal: {
          target_images: finalTarget,
          min_resolution: '640x480',
          quality_threshold: 0.5,
        },
      }

      const created = await createProject(payload)
      toast.success(`Project "${created.name}" created and configured!`)
      navigate(`/projects/${created.id}`)
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create project')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
      <Topbar
        title="Project Centric Workspace Setup"
        left={
          <Button asChild variant="ghost" size="sm">
            <Link to="/projects">
              <ArrowLeftIcon className="size-4 mr-1.5" /> Back to Projects
            </Link>
          </Button>
        }
      />

      <div className="max-w-4xl mx-auto p-6 space-y-6">
        {/* Wizard Steps Indicator */}
        <div className="bg-card border rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between">
            {[
              { num: 1, label: 'Info' },
              { num: 2, label: 'Task Contract' },
              { num: 3, label: 'Storage & NAS' },
            ].map((step, idx) => (
              <React.Fragment key={step.num}>
                <div
                  onClick={() => {
                    if (step.num < currentStep || canProceedToNext()) {
                      setCurrentStep(step.num)
                    }
                  }}
                  className={`flex items-center gap-2 cursor-pointer transition-all ${
                    currentStep === step.num
                      ? 'text-primary font-bold'
                      : currentStep > step.num
                      ? 'text-green-text font-medium'
                      : 'text-muted-foreground'
                  }`}
                >
                  <div
                    className={`size-7 rounded-full flex items-center justify-center text-xs font-semibold ${
                      currentStep === step.num
                        ? 'bg-primary text-primary-foreground shadow-sm'
                        : currentStep > step.num
                        ? 'bg-green-lightest text-green-text'
                        : 'bg-muted text-muted-foreground'
                    }`}
                  >
                    {currentStep > step.num ? <CheckIcon className="size-4" /> : step.num}
                  </div>
                  <span className="text-xs hidden sm:inline">{step.label}</span>
                </div>
                {idx < 2 && <div className="h-0.5 flex-1 bg-muted mx-2" />}
              </React.Fragment>
            ))}
          </div>
        </div>

        {/* STEP 1: PROJECT INFORMATION */}
        {currentStep === 1 && (
          <Card className="border shadow-sm">
            <CardHeader className="pb-4">
              <div className="flex items-center gap-2">
                <FolderPlusIcon className="size-5 text-primary" />
                <CardTitle className="text-base font-semibold">Step 1: Project Information</CardTitle>
              </div>
              <CardDescription>
                Provide the high-level identity, purpose, and metadata for this AI dataset workspace.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div className="sm:col-span-2 space-y-1.5">
                  <Label htmlFor="proj-name" className="text-xs font-medium">
                    Project Name <span className="text-destructive">*</span>
                  </Label>
                  <Input
                    id="proj-name"
                    placeholder="e.g. Autonomous Vehicle Perception"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    required
                    autoFocus
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="proj-code" className="text-xs font-medium">
                    Project Code (ID)
                  </Label>
                  <Input
                    id="proj-code"
                    placeholder="e.g. PRJ-AUTO-101"
                    value={projectCode}
                    onChange={(e) => setProjectCode(e.target.value)}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div className="space-y-1.5">
                  <Label htmlFor="proj-target" className="text-xs font-medium">
                    Target Curated Images Goal <span className="text-muted-foreground font-normal">(Optional)</span>
                  </Label>
                  <Input
                    id="proj-target"
                    type="number"
                    min={1}
                    placeholder="e.g. 10, 50, 100, 1000 (Default: 100)"
                    value={targetCount}
                    onChange={(e) => setTargetCount(e.target.value)}
                  />
                  <p className="text-[11px] text-muted-foreground">The overall curated images quota for this project (default: 100).</p>
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="proj-labels" className="text-xs font-medium">
                  Target Labels / Class Taxonomy <span className="text-muted-foreground font-normal">(Multi-Label)</span>
                </Label>
                <div className="flex gap-2">
                  <Input
                    id="proj-labels"
                    placeholder="e.g. Fire, Smoke (press Enter or Add)"
                    value={labelInput}
                    onChange={(e) => setLabelInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        addLabelsFromInput()
                      }
                    }}
                  />
                  <Button type="button" variant="outline" onClick={addLabelsFromInput}>
                    Add
                  </Button>
                </div>
                {targetLabels.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {targetLabels.map((lbl, idx) => (
                      <Badge
                        key={lbl}
                        variant="secondary"
                        className="flex items-center gap-1.5 px-2.5 py-1 text-xs"
                      >
                        <span
                          className="size-2 rounded-full"
                          style={{ backgroundColor: DEFAULT_COLORS[idx % DEFAULT_COLORS.length] }}
                        />
                        {lbl}
                        <button
                          type="button"
                          onClick={() => removeTargetLabel(idx)}
                          className="ml-0.5 text-muted-foreground hover:text-destructive"
                          aria-label={`Remove ${lbl}`}
                        >
                          ×
                        </button>
                      </Badge>
                    ))}
                  </div>
                )}
                <p className="text-[11px] text-muted-foreground">
                  Add each object/region class separately (e.g. <code>Fire</code>, <code>Smoke</code>). Used for SAM 3.1 filtering, auto-annotation, X-AnyLabeling, and export.
                </p>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="proj-desc" className="text-xs font-medium">
                  Description <span className="text-muted-foreground font-normal">(Optional)</span>
                </Label>
                <Textarea
                  id="proj-desc"
                  placeholder="Optional description of dataset scope, lighting conditions, or target use case..."
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={3}
                />
              </div>
            </CardContent>
          </Card>
        )}

        {/* STEP 2: SELECT ANNOTATION TASK (TASK CONTRACT) */}
        {currentStep === 2 && (
          <Card className="border shadow-sm">
            <CardHeader className="pb-4">
              <div className="flex items-center gap-2">
                <SparklesIcon className="size-5 text-primary" />
                <CardTitle className="text-base font-semibold">Step 2: Select Annotation Task (Output Contract)</CardTitle>
              </div>
              <CardDescription>
                The annotation task selected here acts as the single source of truth across collection runs, AI filtering, and final label files.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {TASK_OPTIONS.map((t) => {
                  const isSelected = taskType === t.id
                  return (
                    <div
                      key={t.id}
                      onClick={() => setTaskType(t.id)}
                      className={`p-4 rounded-xl border text-left cursor-pointer transition-all ${
                        isSelected
                          ? 'border-primary bg-primary/5 ring-2 ring-primary shadow-sm'
                          : 'border-border hover:border-primary/50 hover:bg-muted/40'
                      }`}
                    >
                      <div className="flex items-start justify-between">
                        <div className="flex items-center gap-2">
                          <span className="text-xl">{t.icon}</span>
                          <div>
                            <h4 className="font-semibold text-sm">{t.name}</h4>
                            <p className="text-[11px] text-primary font-medium mt-0.5">
                              Output: {t.outputContract}
                            </p>
                          </div>
                        </div>
                        {isSelected ? (
                          <Badge variant="default" className="text-[10px]">
                            Selected
                          </Badge>
                        ) : (
                          <Badge variant="outline" className="text-[10px] text-muted-foreground">
                            {t.badge}
                          </Badge>
                        )}
                      </div>
                      <p className="text-xs text-muted-foreground mt-2.5 leading-relaxed">{t.desc}</p>
                    </div>
                  )
                })}
              </div>

              <div className="bg-muted/40 rounded-lg p-3 text-xs text-muted-foreground flex items-center gap-2">
                <CheckCircle2Icon className="size-4 text-green-text shrink-0" />
                <span>
                  <strong>Output Guarantee:</strong> All automated SAM 3 annotations and collection exports in this project will conform strictly to{' '}
                  <strong className="text-foreground">{TASK_OPTIONS.find((t) => t.id === taskType)?.outputContract}</strong>.
                </span>
              </div>
            </CardContent>
          </Card>
        )}

        {/* STEP 5: STORAGE CONFIGURATION & NAS */}
        {currentStep === 3 && (
          <Card className="border shadow-sm">
            <CardHeader className="pb-4">
              <div className="flex items-center gap-2">
                <HardDriveIcon className="size-5 text-primary" />
                <CardTitle className="text-base font-semibold">Step 3: Storage Destination & NAS Provisioning</CardTitle>
              </div>
              <CardDescription>
                Choose where images and annotations reside. Network Attached Storage automatically provisions the project directory.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div
                  onClick={() => setStorageDestination('nas')}
                  className={`p-4 rounded-xl border cursor-pointer text-left transition-all ${
                    storageDestination === 'nas'
                      ? 'border-primary bg-primary/5 ring-2 ring-primary shadow-sm'
                      : 'border-border hover:border-primary/50'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-semibold text-xs flex items-center gap-2">
                      <HardDriveIcon className="size-4 text-primary" /> Network Attached Storage (NAS)
                    </span>
                    {storageDestination === 'nas' && <Badge variant="default" className="text-[10px]">Selected</Badge>}
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Recommended for production. Automatically provisions project folder and maintains centralized storage.
                  </p>
                </div>

                <div
                  onClick={() => setStorageDestination('local')}
                  className={`p-4 rounded-xl border cursor-pointer text-left transition-all ${
                    storageDestination === 'local'
                      ? 'border-primary bg-primary/5 ring-2 ring-primary shadow-sm'
                      : 'border-border hover:border-primary/50'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-semibold text-xs flex items-center gap-2">
                      <ServerIcon className="size-4 text-muted-foreground" /> Local Server Staging
                    </span>
                    {storageDestination === 'local' && <Badge variant="default" className="text-[10px]">Selected</Badge>}
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    Stores files locally on the unified server staging volume (`/data/datasets`).
                  </p>
                </div>
              </div>

              {storageDestination === 'nas' && (
                <div className="space-y-4 pt-2">
                  {/* Part 1: Main Directory Selection via Interactive Browser */}
                  <div className="space-y-2 p-3.5 rounded-xl border bg-muted/20">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <FolderIcon className="size-4 text-primary" />
                        <span className="text-xs font-semibold">1. Select Target Main Directory on NAS</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => setShowCreateParentModal(!showCreateParentModal)}
                          className="h-7 text-[11px] px-2.5"
                        >
                          <FolderPlusIcon className="size-3 mr-1" /> New Folder
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => loadDirectory(currentBrowsePath)}
                          disabled={loadingFolders}
                          className="h-7 text-[11px] px-2"
                        >
                          <RefreshCwIcon className={`size-3 ${loadingFolders ? 'animate-spin' : ''}`} />
                        </Button>
                      </div>
                    </div>

                    <p className="text-[11px] text-muted-foreground">
                      Click a directory below to navigate into it, or click <strong>"Select as Main Directory"</strong> to store your project data inside it.
                    </p>

                    {/* New Directory Inline Form */}
                    {showCreateParentModal && (
                      <form onSubmit={handleCreateParentFolder} className="flex items-center gap-2 p-2 rounded-lg bg-background border my-2">
                        <FolderPlusIcon className="size-4 text-muted-foreground ml-1 shrink-0" />
                        <Input
                          type="text"
                          placeholder="New folder name..."
                          value={newParentName}
                          onChange={(e) => setNewParentName(e.target.value)}
                          className="h-8 text-xs font-mono"
                          autoFocus
                        />
                        <Button type="submit" size="sm" className="h-8 text-xs shrink-0" disabled={creatingParent || !newParentName.trim()}>
                          {creatingParent ? 'Creating...' : 'Create Directory'}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setShowCreateParentModal(false)}
                          className="h-8 text-xs shrink-0"
                        >
                          Cancel
                        </Button>
                      </form>
                    )}

                    {/* Breadcrumbs */}
                    <div className="flex items-center gap-1 text-[11px] font-mono bg-background p-2 rounded-lg border overflow-x-auto">
                      <span className="text-muted-foreground font-sans text-xs flex items-center gap-1 shrink-0">
                        <HardDriveIcon className="size-3.5" /> NAS:
                      </span>
                      <button
                        type="button"
                        onClick={() => loadDirectory('')}
                        className="hover:underline font-semibold text-primary px-1"
                      >
                        / (root)
                      </button>
                      {currentBrowsePath &&
                        currentBrowsePath.split('/').filter(Boolean).map((part, idx, arr) => {
                          const subPath = arr.slice(0, idx + 1).join('/')
                          return (
                            <React.Fragment key={subPath}>
                              <ChevronRightIcon className="size-3 text-muted-foreground shrink-0" />
                              <button
                                type="button"
                                onClick={() => loadDirectory(subPath)}
                                className={`hover:underline px-1 shrink-0 ${
                                  idx === arr.length - 1 ? 'font-bold text-foreground' : 'text-primary'
                                }`}
                              >
                                {part}
                              </button>
                            </React.Fragment>
                          )
                        })}
                    </div>

                    {/* Directory listing container */}
                    <div className="border rounded-lg bg-background max-h-52 overflow-y-auto divide-y">
                      {parentBrowsePath !== null && (
                        <div
                          onClick={handleNavigateUp}
                          className="flex items-center gap-2 p-2 px-3 text-xs text-muted-foreground hover:bg-muted/50 cursor-pointer font-medium select-none"
                        >
                          <ArrowUpIcon className="size-3.5 text-muted-foreground" />
                          <span>.. (Go Up One Directory)</span>
                        </div>
                      )}

                      {loadingFolders ? (
                        <div className="flex flex-col items-center justify-center p-6 text-muted-foreground gap-2">
                          <Loader2Icon className="size-5 animate-spin text-primary" />
                          <span className="text-xs">Loading NAS directory listing...</span>
                        </div>
                      ) : dirFolders.length === 0 ? (
                        <div className="flex flex-col items-center justify-center p-6 text-muted-foreground gap-1">
                          <FolderOpenIcon className="size-6 text-muted-foreground/40" />
                          <span className="text-xs font-medium">No subdirectories in this folder</span>
                          <span className="text-[11px] text-muted-foreground/70">
                            You can select this directory directly as your main project home.
                          </span>
                        </div>
                      ) : (
                        dirFolders.map((fName) => {
                          const isCurrentMain = selectedParentDir === `/${currentBrowsePath ? `${currentBrowsePath}/${fName}` : fName}`
                          return (
                            <div
                              key={fName}
                              className={`flex items-center justify-between p-2 px-3 text-xs hover:bg-muted/50 transition-colors ${
                                isCurrentMain ? 'bg-primary/5 border-l-2 border-primary' : ''
                              }`}
                            >
                              <div
                                onClick={() => handleNavigateFolder(fName)}
                                className="flex items-center gap-2 cursor-pointer min-w-0 flex-1 py-0.5 group"
                              >
                                <FolderIcon className="size-4 text-primary-text shrink-0" />
                                <span className="font-medium truncate group-hover:text-primary transition-colors">
                                  {fName}
                                </span>
                              </div>

                              <div className="flex items-center gap-1.5 shrink-0">
                                <Button
                                  type="button"
                                  variant={isCurrentMain ? 'default' : 'outline'}
                                  size="sm"
                                  onClick={() => handleSelectMainDirectory(fName)}
                                  className="h-6 text-[10px] px-2"
                                >
                                  {isCurrentMain ? '✓ Main Selected' : 'Select Main Directory'}
                                </Button>
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleNavigateFolder(fName)}
                                  className="h-6 text-[10px] px-1.5 text-muted-foreground"
                                  title="Enter folder"
                                >
                                  <ChevronRightIcon className="size-3" />
                                </Button>
                              </div>
                            </div>
                          )
                        })
                      )}
                    </div>

                    {/* Button to confirm current directory as main */}
                    <div className="flex items-center justify-between pt-1 text-xs">
                      <div className="flex items-center gap-1.5 truncate">
                        <span className="text-muted-foreground shrink-0 text-[11px]">Active Main Directory:</span>
                        <code className="bg-primary/10 text-primary font-mono font-semibold px-2 py-0.5 rounded text-[11px] truncate">
                          {selectedParentDir || '/ (root)'}
                        </code>
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        variant="secondary"
                        onClick={() => handleSelectMainDirectory()}
                        className="h-7 text-xs shrink-0"
                      >
                        Use Current Folder (/{currentBrowsePath || 'root'})
                      </Button>
                    </div>
                  </div>

                  {/* Part 2: Project Destination Folder Name (Manual or Suggested) */}
                  <div className="space-y-2 p-3.5 rounded-xl border bg-card">
                    <div className="flex items-center justify-between">
                      <Label htmlFor="proj-folder-name" className="text-xs font-semibold flex items-center gap-1.5">
                        <PencilIcon className="size-3.5 text-primary" />
                        2. Project Dump Directory Name
                      </Label>
                      {name.trim() && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            const suggested = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 30)
                            setProjectFolderName(suggested)
                            setIsCustomFolderName(false)
                            toast.info(`Reset to suggested folder: ${suggested}`)
                          }}
                          className="h-6 text-[11px] text-primary hover:text-primary/80 gap-1 px-1.5"
                        >
                          <SparklesIcon className="size-3" /> Reset to Suggested Name
                        </Button>
                      )}
                    </div>

                    <p className="text-[11px] text-muted-foreground">
                      Data Nexus will automatically provision this subfolder inside your selected main directory to dump all collected images and annotations.
                    </p>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                      <div className="space-y-1">
                        <span className="text-[11px] text-muted-foreground">Directory Name (Editable):</span>
                        <Input
                          id="proj-folder-name"
                          value={projectFolderName}
                          onChange={(e) => {
                            setProjectFolderName(e.target.value)
                            setIsCustomFolderName(true)
                          }}
                          placeholder="e.g., Cat_dataset or project_name"
                          className="text-xs font-mono font-medium"
                        />
                      </div>

                      <div className="space-y-1">
                        <span className="text-[11px] text-muted-foreground">Quick Suggestion from Project Name:</span>
                        <div className="flex items-center gap-2">
                          <code className="text-xs font-mono bg-muted p-1.5 px-2.5 rounded border block truncate flex-1">
                            {name.trim() ? name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 30) : 'project_name'}
                          </code>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              if (name.trim()) {
                                const slug = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 30)
                                setProjectFolderName(slug)
                                setIsCustomFolderName(false)
                              }
                            }}
                            className="h-8 text-xs shrink-0"
                          >
                            Use Suggested
                          </Button>
                        </div>
                      </div>
                    </div>

                    {/* Part 3: Resulting Full NAS Path & Live Access Test */}
                    <div className="mt-3 p-3 rounded-lg bg-muted/40 border space-y-2">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <span className="text-[11px] text-muted-foreground block">
                            Final Generated Storage Destination:
                          </span>
                          <code className="text-xs font-mono font-bold text-foreground">
                            {finalNasPath || '/'}
                          </code>
                        </div>

                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={handleTestNasAccess}
                          disabled={testingAccess || !selectedParentDir}
                          className="shrink-0 self-start sm:self-auto h-8 text-xs"
                        >
                          {testingAccess ? (
                            <RefreshCwIcon className="size-3.5 animate-spin mr-1.5" />
                          ) : (
                            <ShieldCheckIcon className="size-3.5 mr-1.5" />
                          )}
                          Test Directory Access
                        </Button>
                      </div>

                      {accessResult && (
                        <div
                          className={`p-2.5 rounded-md border text-xs flex items-start gap-2 ${
                            accessResult.write
                              ? 'bg-green-lightest border-line-green text-green-text'
                              : 'bg-yellow-lightest border-line-yellow text-yellow-text'
                          }`}
                        >
                          <CheckCircle2Icon className="size-4 shrink-0 mt-0.5" />
                          <div>
                            <p className="font-semibold">{accessResult.message}</p>
                            <p className="text-[11px] mt-0.5">
                              Read: {accessResult.read ? 'Verified' : 'Failed'} | Write:{' '}
                              {accessResult.write ? 'Verified' : 'Failed'}
                            </p>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        )}

        {/* Wizard Footer Controls */}
        <div className="flex items-center justify-between pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={handlePrev}
            disabled={currentStep === 1 || submitting}
          >
            Previous
          </Button>

          <div className="flex items-center gap-3">
            <Button asChild variant="ghost" type="button">
              <Link to="/projects">Cancel</Link>
            </Button>

            {currentStep < 3 ? (
              <Button type="button" onClick={handleNext} disabled={!canProceedToNext()}>
                Next <ArrowRightIcon className="size-4 ml-1.5" />
              </Button>
            ) : (
              <Button type="button" onClick={() => handleSubmit()} disabled={submitting}>
                {submitting ? 'Creating Project...' : 'Complete & Launch Project Workspace'}
              </Button>
            )}
          </div>
        </div>
      </div>
    </>
  )
}
