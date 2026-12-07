import React, { useEffect, useState, useMemo } from 'react'
import { useParams, Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  ArrowLeftIcon,
  PlusIcon,
  LayersIcon,
  ImageIcon,
  UserCheckIcon,
  HardDriveIcon,
  DatabaseIcon,
  FileTextIcon,
  CheckIcon,
  XIcon,
  RefreshCwIcon,
  SearchIcon,
  PlayIcon,
  PauseIcon,
  EyeIcon,
  SlidersIcon,
  SparklesIcon,
  SettingsIcon,
  Trash2Icon,
  DownloadIcon,
} from 'lucide-react'
import { toast } from 'sonner'

import { Topbar } from '@/components/layout/Topbar'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogDescription } from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'

import {
  getProject,
  getProjectStatistics,
  getProjectImages,
  listProjectJobs,
  listProjectAssignments,
  listProjectReviews,
  reviewProjectItem,
  createProjectJob,
  startProjectJob,
  pauseProjectJob,
  resumeProjectJob,
  cancelProjectJob,
  getProjectAssetEligibility,
  createDynamicProjectBatches,
  listProjectVersions,
  createProjectVersion,
  updateProject,
  deleteProject,
  Project,
  ProjectStatistics,
  ProjectImageItem,
  ProjectJobItem,
  ProjectAssignmentItem,
  ProjectReviewItem,
  ProjectAssetEligibilitySummary,
  DatasetVersion,
} from '@/api/projects'
import { listUsers, UserRecord } from '@/api/annotation'
import {
  ProjectSourcesAdvancedSection,
  SourceAdvancedConfig,
} from '@/components/jobs/ProjectSourcesAdvancedSection'

const CONNECTOR_GROUPS = [
  {
    category: 'Public Benchmark Datasets',
    items: [
      { id: 'coco', name: 'COCO Dataset', desc: '80 standard object detection classes' },
      { id: 'open_images', name: 'Open Images V7', desc: 'Millions of real-world annotations' },
      { id: 'pascal_voc', name: 'Pascal VOC', desc: 'Standard 20-class object detection benchmark' },
      { id: 'visual_genome', name: 'Visual Genome', desc: 'Detailed scenes with bounding relationships' },
      { id: 'davis', name: 'DAVIS', desc: 'High-definition video object masks' },
      { id: 'sun_rgbd', name: 'SUN RGB-D', desc: 'Indoor scene RGB-D and depth frames' },
      { id: 'nuscenes', name: 'nuScenes', desc: 'Autonomous mobility camera sensors' },
      { id: 'kitti', name: 'KITTI Vision', desc: 'Autonomous driving stereoscopic vision' },
    ],
  },
  {
    category: 'ML Platforms & Hubs',
    items: [
      { id: 'kaggle', name: 'Kaggle Datasets', desc: 'Kaggle API dataset ingestion' },
      { id: 'roboflow', name: 'Roboflow Universe', desc: 'Pre-annotated computer vision datasets' },
    ],
  },
  {
    category: 'Web & Video Frame Acquisition',
    items: [
      { id: 'web', name: 'Web Image Search', desc: 'Targeted web crawler with relevance filter' },
      { id: 'youtube', name: 'YouTube Video Frames', desc: 'Frame extraction with scene detection' },
    ],
  },
  {
    category: 'Enterprise Storage',
    items: [
      { id: 'nas_share', name: 'NAS Network Share', desc: 'NFS/SMB directory scan and intake' },
    ],
  },
]

const TASK_OUTPUT_MAP: Record<string, { output: string; format: string; description: string }> = {
  OBJECT_DETECTION: {
    output: 'Bounding Boxes',
    format: 'YOLO (class x y w h) & Pascal VOC XML',
    description: 'Rectangular coordinates identifying object spatial boundaries and classes.',
  },
  INSTANCE_SEGMENTATION: {
    output: 'Instance Segmentation Masks',
    format: 'YOLO Polygons & LabelMe JSON',
    description: 'Precise individual object contour coordinates extracted from Meta SAM 3.1.',
  },
  SEMANTIC_SEGMENTATION: {
    output: 'Class Pixel Masks',
    format: 'PNG Class Masks & Polygons',
    description: 'Per-pixel categorization mapping every pixel in the image to a class.',
  },
  CLASSIFICATION: {
    output: 'Image Class Labels',
    format: 'Categorical Label per Image',
    description: 'Single or multi-label categorical tags assigned to the entire image.',
  },
  OCR: {
    output: 'Text & Text Regions',
    format: 'Oriented Text Polygons & String',
    description: 'Bounding text polygons paired with transcribed character text.',
  },
  KEYPOINT: {
    output: 'Keypoint Coordinates',
    format: 'Coordinate Tuples (x, y, v)',
    description: 'Landmark vertices, joints, and articulated skeletal coordinates.',
  },
}

export function ProjectDetailPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [project, setProject] = useState<Project | null>(null)
  const [stats, setStats] = useState<ProjectStatistics | null>(null)
  const [jobs, setJobs] = useState<ProjectJobItem[]>([])
  const [assignments, setAssignments] = useState<ProjectAssignmentItem[]>([])
  const [reviews, setReviews] = useState<ProjectReviewItem[]>([])
  const [versions, setVersions] = useState<DatasetVersion[]>([])
  const [images, setImages] = useState<ProjectImageItem[]>([])
  const [imageTotal, setImageTotal] = useState(0)
  const [users, setUsers] = useState<UserRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const activeTab = searchParams.get('tab') || 'overview'
  const setActiveTab = (tab: string) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('tab', tab)
      return next
    }, { replace: true })
  }

  // Asset Library State
  const [assetSearch, setAssetSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('ALL')
  const [sourceFilter] = useState('ALL')
  const [previewAsset, setPreviewAsset] = useState<ProjectImageItem | null>(null)
  const [currentPage] = useState(1)
  const [pageSize] = useState(48)
  const [selectedAssetIds, setSelectedAssetIds] = useState<string[]>([])
  const [isAllMatchingSelected, setIsAllMatchingSelected] = useState(false)
  const [eligibilitySummary, setEligibilitySummary] = useState<ProjectAssetEligibilitySummary | null>(null)

  // Dynamic Batch Creation Modal State
  const [showBatchModal, setShowBatchModal] = useState(false)
  const [batchTitlePrefix, setBatchTitlePrefix] = useState('Batch')
  const [imagesPerBatch, setImagesPerBatch] = useState(50)
  const [selectedUser, setSelectedUser] = useState<number | 'unassigned'>('unassigned')
  const [submittingBatches, setSubmittingBatches] = useState(false)

  // Collect Data modal state
  const [showJobModal, setShowJobModal] = useState(false)
  const [jobQuery, setJobQuery] = useState('')
  const [useAutoSources, setUseAutoSources] = useState(true)
  const [jobSources, setJobSources] = useState<string[]>([])
  const [jobAdvancedConfig, setJobAdvancedConfig] = useState<SourceAdvancedConfig>({})
  const [jobTarget, setJobTarget] = useState<string>('')
  const [storageDestinationMode, setStorageDestinationMode] = useState<'local' | 'nas'>('nas')
  const [selectedNasPath, setSelectedNasPath] = useState<string>('')
  const [submittingJob, setSubmittingJob] = useState(false)

  // Review state
  const [reviewingItemId, setReviewingItemId] = useState<number | null>(null)

  // AI Configuration State
  const [sam3Confidence, setSam3Confidence] = useState(0.5)
  const [sam3MaskThreshold, setSam3MaskThreshold] = useState(0.5)
  const [sam3MaskFineness, setSam3MaskFineness] = useState(0.001)
  const [dedupEnabled, setDedupEnabled] = useState(true)
  const [dedupThreshold, setDedupThreshold] = useState(0.95)
  const [minBlurScore, setMinBlurScore] = useState(100.0)
  const [savingAiConfig, setSavingAiConfig] = useState(false)

  // Versions State
  const [showVersionModal, setShowVersionModal] = useState(false)
  const [versionTag, setVersionTag] = useState('')
  const [versionFormat, setVersionFormat] = useState('YOLO')
  const [versionDesc, setVersionDesc] = useState('')
  const [submittingVersion, setSubmittingVersion] = useState(false)
  const [selectedManifest, setSelectedManifest] = useState<any | null>(null)

  // Settings State
  const [settingsName, setSettingsName] = useState('')
  const [settingsDesc, setSettingsDesc] = useState('')
  const [settingsNasPath, setSettingsNasPath] = useState('')
  const [settingsTargetCount, setSettingsTargetCount] = useState<string>('')
  const [syncProjectGoal, setSyncProjectGoal] = useState<boolean>(true)
  const [taxonomyList, setTaxonomyList] = useState<any[]>([])
  const [newClassName, setNewClassName] = useState('')
  const [newClassSynonyms, setNewClassSynonyms] = useState('')
  const [savingSettings, setSavingSettings] = useState(false)
  const [showDeleteModal, setShowDeleteModal] = useState(false)

  const token = localStorage.getItem('nas_token') || ''

  const loadProjectData = async () => {
    if (!projectId) return
    setError(null)
    try {
      const [projData, statsData, jobsData, assignmentsData, reviewsData, usersData, eligData, versData] =
        await Promise.all([
          getProject(projectId),
          getProjectStatistics(projectId).catch(() => null),
          listProjectJobs(projectId).catch(() => []),
          listProjectAssignments(projectId).catch(() => []),
          listProjectReviews(projectId).catch(() => []),
          listUsers().catch(() => []),
          getProjectAssetEligibility(projectId, {
            status: statusFilter === 'ALL' ? undefined : statusFilter,
            source_type: sourceFilter === 'ALL' ? undefined : sourceFilter,
            search: assetSearch.trim() || undefined,
          }).catch(() => null),
          listProjectVersions(projectId).catch(() => []),
        ])

      setProject(projData)
      setStats(statsData)
      setJobs(jobsData)
      setAssignments(assignmentsData)
      setReviews(reviewsData)
      setUsers(usersData)
      setEligibilitySummary(eligData)
      setVersions(versData)

      if (projData) {
        setSettingsName(projData.name || '')
        setSettingsDesc(projData.description || '')
        setSettingsNasPath(projData.nas_path || '')
        setSettingsTargetCount(String(projData.target_count || 100))
        setTaxonomyList(projData.label_taxonomy || [])
        setSelectedNasPath(projData.nas_path || '')
        setStorageDestinationMode(projData.storage_destination === 'local' ? 'local' : 'nas')

        const ai = projData.ai_config || {}
        setSam3Confidence(ai.sam3?.confidence_threshold ?? 0.5)
        setSam3MaskThreshold(ai.sam3?.mask_threshold ?? 0.5)
        setSam3MaskFineness(ai.sam3?.mask_fineness ?? 0.001)
        setDedupEnabled(ai.dedup?.enabled ?? true)
        setDedupThreshold(ai.dedup?.threshold ?? 0.95)
        setMinBlurScore(ai.quality_filter?.min_blur_score ?? 100.0)
      }

      // Load images with current pagination and filters
      const imgRes = await getProjectImages(projectId, {
        page: currentPage,
        page_size: pageSize,
        status: statusFilter === 'ALL' ? undefined : statusFilter,
        source_type: sourceFilter === 'ALL' ? undefined : sourceFilter,
        search: assetSearch.trim() || undefined,
      }).catch(() => ({ items: [], total: 0, page: 1, page_size: pageSize, total_pages: 1 }))

      setImages(imgRes.items || [])
      setImageTotal(imgRes.total || 0)
    } catch (err: any) {
      setError(err?.message || 'Failed to load project details')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadProjectData()
  }, [projectId, statusFilter, sourceFilter, currentPage, pageSize, assetSearch])

  // Job Controls
  const handleJobAction = async (jobId: string, action: 'start' | 'pause' | 'resume' | 'cancel') => {
    if (!projectId) return
    try {
      if (action === 'start') await startProjectJob(projectId, jobId)
      else if (action === 'pause') await pauseProjectJob(projectId, jobId)
      else if (action === 'resume') await resumeProjectJob(projectId, jobId)
      else if (action === 'cancel') await cancelProjectJob(projectId, jobId)

      toast.success(`Job action "${action}" executed`)
      loadProjectData()
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${action} job`)
    }
  }

  // Handle Sourcing Job Launch (Inheriting Project Config)
  const handleCreateJob = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!projectId) return
    if (!useAutoSources && jobSources.length === 0) {
      toast.error('Please select at least one data source connector or use Auto')
      return
    }

    setSubmittingJob(true)
    try {
      const advRel = jobAdvancedConfig?.general?.relevance_threshold
      const baseAiConfig = project?.ai_config ? { ...project.ai_config } : undefined
      if (advRel !== undefined && advRel !== null && !Number.isNaN(Number(advRel))) {
        const normRel = Number(advRel) > 1 && Number(advRel) <= 100 ? Number(advRel) / 100 : Number(advRel)
        if (baseAiConfig) {
          baseAiConfig.sam3 = {
            ...(baseAiConfig.sam3 || {}),
            confidence_threshold: normRel,
          }
        }
      }

      const config: Record<string, any> = {
        task_type: project?.task_type,
        storage_destination: storageDestinationMode,
        nas_path: storageDestinationMode === 'nas' ? selectedNasPath || project?.nas_path : undefined,
        ai_config: baseAiConfig ?? project?.ai_config,
        ...(jobAdvancedConfig || {}),
      }
      if (advRel !== undefined && advRel !== null && !Number.isNaN(Number(advRel))) {
        const normRel = Number(advRel) > 1 && Number(advRel) <= 100 ? Number(advRel) / 100 : Number(advRel)
        config.relevance_threshold = normRel
      }

      const parsedTarget = jobTarget ? parseInt(jobTarget, 10) : undefined
      const queryPayload = jobQuery.trim() || undefined

      // If user specified a target for this run and either syncProjectGoal is checked or project is at legacy default 1000
      if (parsedTarget && !isNaN(parsedTarget) && parsedTarget > 0) {
        if (syncProjectGoal || project?.target_count === 1000) {
          try {
            await updateProject(projectId, { target_count: parsedTarget })
          } catch (e) {
            console.error('Failed to sync project target count:', e)
          }
        }
      }

      await createProjectJob(projectId, {
        name: queryPayload ? `${project?.name} - ${queryPayload.slice(0, 24)}` : `${project?.name} Collection Run`,
        query: queryPayload,
        sources: useAutoSources ? undefined : jobSources,
        target_count: parsedTarget && !isNaN(parsedTarget) ? parsedTarget : (project?.target_count || 100),
        config,
      })

      toast.success('Collection run dispatched with project taxonomy & storage inheritance!')
      setShowJobModal(false)
      setJobQuery('')
      setJobTarget('')
      setUseAutoSources(true)
      setJobSources([])
      setJobAdvancedConfig({})
      loadProjectData()
      setActiveTab('runs')
    } catch (err: any) {
      toast.error(err?.message || 'Failed to launch sourcing job')
    } finally {
      setSubmittingJob(false)
    }
  }

  // Dynamic Batch Sizing Calculation
  const totalEligibleCount = eligibilitySummary?.eligible_assets || 0
  const selectedCount = isAllMatchingSelected ? totalEligibleCount : selectedAssetIds.length

  const calculatedBatches = useMemo(() => {
    const count = selectedCount
    const size = Math.max(1, imagesPerBatch)
    if (count <= 0) return []
    const numBatches = Math.ceil(count / size)
    const list: Array<{ index: number; name: string; count: number }> = []
    let remaining = count
    for (let i = 1; i <= numBatches; i++) {
      const take = Math.min(size, remaining)
      list.push({
        index: i,
        name: `${batchTitlePrefix} ${i}`,
        count: take,
      })
      remaining -= take
    }
    return list
  }, [selectedCount, imagesPerBatch, batchTitlePrefix])

  // Handle Dynamic Batch Creation
  const handleCreateDynamicBatches = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!projectId) return
    if (imagesPerBatch < 1) {
      toast.error('Images per batch must be at least 1')
      return
    }
    if (selectedCount === 0) {
      toast.error('No eligible images selected for batching')
      return
    }

    setSubmittingBatches(true)
    try {
      const resp = await createDynamicProjectBatches(projectId, {
        images_per_batch: imagesPerBatch,
        batch_title_prefix: batchTitlePrefix.trim() || 'Batch',
        annotator_user_id: selectedUser === 'unassigned' ? null : selectedUser,
        select_all_matching: isAllMatchingSelected,
        asset_ids: isAllMatchingSelected ? undefined : selectedAssetIds,
        status: statusFilter === 'ALL' ? undefined : statusFilter,
        source_type: sourceFilter === 'ALL' ? undefined : sourceFilter,
        search: assetSearch.trim() || undefined,
      })

      toast.success(
        `Created ${resp.total_batches_created} dynamic batches containing ${resp.total_images_batched} images!`
      )
      setShowBatchModal(false)
      setSelectedAssetIds([])
      setIsAllMatchingSelected(false)
      loadProjectData()
      setActiveTab('annotation_review')
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create batches')
    } finally {
      setSubmittingBatches(false)
    }
  }

  // Review Item Actions
  const handleReviewAction = async (itemId: number, action: 'APPROVE' | 'REJECT', reason?: string) => {
    if (!projectId) return
    setReviewingItemId(itemId)
    try {
      await reviewProjectItem(projectId, itemId, { action, reason })
      toast.success(`Annotation ${action === 'APPROVE' ? 'Approved & Certified' : 'Rejected'}`)
      loadProjectData()
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${action.toLowerCase()} item`)
    } finally {
      setReviewingItemId(null)
    }
  }

  // Save AI Configuration
  const handleSaveAiConfig = async () => {
    if (!projectId) return
    setSavingAiConfig(true)
    try {
      const updatedAiConfig = {
        sam3: {
          enabled: true,
          confidence_threshold: sam3Confidence,
          mask_threshold: sam3MaskThreshold,
          mask_fineness: sam3MaskFineness,
        },
        dedup: {
          enabled: dedupEnabled,
          threshold: dedupThreshold,
        },
        quality_filter: {
          enabled: true,
          min_blur_score: minBlurScore,
        },
      }
      await updateProject(projectId, { ai_config: updatedAiConfig })
      toast.success('AI processing pipeline configuration saved successfully!')
      loadProjectData()
    } catch (err: any) {
      toast.error(err?.message || 'Failed to update AI configuration')
    } finally {
      setSavingAiConfig(false)
    }
  }

  // Create Dataset Version Snapshot
  const handleCreateVersion = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!projectId) return
    if (!versionTag.trim()) {
      toast.error('Version tag is required (e.g. v1.0)')
      return
    }
    setSubmittingVersion(true)
    try {
      const newV = await createProjectVersion(projectId, {
        version_tag: versionTag.trim(),
        export_format: versionFormat,
        description: versionDesc.trim() || undefined,
      })
      toast.success(`Dataset Version "${newV.version_tag}" frozen and certified!`)
      setShowVersionModal(false)
      setVersionTag('')
      setVersionDesc('')
      loadProjectData()
      setActiveTab('versions')
    } catch (err: any) {
      toast.error(err?.message || 'Failed to freeze version snapshot')
    } finally {
      setSubmittingVersion(false)
    }
  }

  // Save Settings & Taxonomy
  const handleSaveSettings = async () => {
    if (!projectId) return
    setSavingSettings(true)
    try {
      const parsedGoal = settingsTargetCount.trim() ? parseInt(settingsTargetCount.trim(), 10) : undefined
      await updateProject(projectId, {
        name: settingsName.trim(),
        description: settingsDesc.trim(),
        nas_path: settingsNasPath.trim() || undefined,
        target_count: parsedGoal && !isNaN(parsedGoal) && parsedGoal > 0 ? parsedGoal : project?.target_count,
        label_taxonomy: taxonomyList,
        target_labels: taxonomyList.map((t) => t.name),
      })
      toast.success('Project settings and label taxonomy updated!')
      loadProjectData()
    } catch (err: any) {
      toast.error(err?.message || 'Failed to update settings')
    } finally {
      setSavingSettings(false)
    }
  }

  const handleAddTaxonomyClass = () => {
    const cName = newClassName.trim().toLowerCase()
    if (!cName) return
    if (taxonomyList.some((t) => t.name.toLowerCase() === cName)) {
      toast.error('Class already exists in taxonomy')
      return
    }
    const syns = newClassSynonyms.split(',').map((s) => s.trim()).filter(Boolean)
    const newItem = {
      id: taxonomyList.length,
      name: cName,
      synonyms: syns,
      prompts: [cName, ...syns],
    }
    setTaxonomyList([...taxonomyList, newItem])
    setNewClassName('')
    setNewClassSynonyms('')
  }

  const handleRemoveTaxonomyClass = (index: number) => {
    setTaxonomyList(taxonomyList.filter((_, i) => i !== index).map((item, i) => ({ ...item, id: i })))
  }

  const handleDeleteProject = async () => {
    if (!projectId) return
    try {
      await deleteProject(projectId)
      toast.success('Project deleted successfully')
      navigate('/projects')
    } catch (err: any) {
      toast.error(err?.message || 'Failed to delete project')
    }
  }

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <RefreshCwIcon className="size-6 animate-spin text-muted-foreground" />
      </div>
    )
  }

  if (error || !project) {
    return (
      <div className="p-8 text-center space-y-4">
        <h2 className="text-xl font-bold text-destructive">Failed to Load Project</h2>
        <p className="text-sm text-muted-foreground">{error || 'Project not found.'}</p>
        <Button asChild variant="outline">
          <Link to="/projects">Return to Projects</Link>
        </Button>
      </div>
    )
  }

  const collectionPct = stats?.target_count
    ? Math.min(100, Math.round(((stats.total_curated || 0) / stats.target_count) * 100))
    : 0

  const annotationPct = stats?.total_curated
    ? Math.min(100, Math.round(((stats.items_approved || 0) / Math.max(1, stats.total_curated)) * 100))
    : 0

  const taskInfo = TASK_OUTPUT_MAP[project.task_type] || TASK_OUTPUT_MAP['OBJECT_DETECTION']

  return (
    <>
      <Topbar
        title={project.name}
        left={
          <Button asChild variant="ghost" size="sm">
            <Link to="/projects">
              <ArrowLeftIcon className="size-4 mr-1.5" /> Projects
            </Link>
          </Button>
        }
      />

      <div className="p-6 space-y-6 max-w-7xl mx-auto">
        {/* Project Header Banner with Single Task Contract */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 p-5 rounded-xl border bg-card/60 backdrop-blur-xs shadow-xs">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2.5">
              <span className="font-mono text-xs px-2 py-0.5 rounded-md bg-muted font-bold text-muted-foreground">
                {project.project_code}
              </span>
              <h1 className="text-xl font-bold text-foreground tracking-tight">{project.name}</h1>
              <Badge variant="outline" className="text-xs uppercase font-semibold">
                {project.status}
              </Badge>
              <Badge className="bg-primary-lightest text-primary-text border-line-primary text-xs font-semibold">
                Task: {project.task_type.replace(/_/g, ' ')}
              </Badge>
            </div>
            <p className="text-xs text-muted-foreground max-w-2xl">
              {project.description || 'Project-centric AI workspace for data collection, filtering, and annotation.'}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="default"
              onClick={() => {
                setJobQuery('')
                setShowJobModal(true)
              }}
              className="gap-1.5 text-xs shadow-xs"
            >
              <PlayIcon className="size-3.5 fill-current" /> Launch Collection Run
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setShowBatchModal(true)}
              disabled={totalEligibleCount === 0}
              className="gap-1.5 text-xs"
            >
              <PlusIcon className="size-3.5" /> Batch for Annotation ({totalEligibleCount})
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setVersionTag(`v1.${versions.length}`)
                setShowVersionModal(true)
              }}
              className="gap-1.5 text-xs"
            >
              <DatabaseIcon className="size-3.5" /> Freeze Version
            </Button>
          </div>
        </div>

        {/* 9 Integrated Project-Centric Workspace Tabs */}
        <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
          <TabsList className="mb-5 grid grid-cols-3 sm:grid-cols-5 md:grid-cols-9 h-auto p-1 bg-muted/60">
            <TabsTrigger value="overview" className="flex items-center gap-1.5 py-2 text-xs">
              <LayersIcon className="size-3.5" /> Overview
            </TabsTrigger>
            <TabsTrigger value="sources" className="flex items-center gap-1.5 py-2 text-xs">
              <HardDriveIcon className="size-3.5" /> Sources
            </TabsTrigger>
            <TabsTrigger value="runs" className="flex items-center gap-1.5 py-2 text-xs">
              <PlayIcon className="size-3.5" /> Runs ({jobs.length})
            </TabsTrigger>
            <TabsTrigger value="ai_processing" className="flex items-center gap-1.5 py-2 text-xs">
              <SparklesIcon className="size-3.5" /> AI Config
            </TabsTrigger>
            <TabsTrigger value="annotation_review" className="flex items-center gap-1.5 py-2 text-xs">
              <UserCheckIcon className="size-3.5" /> Review ({reviews.length})
            </TabsTrigger>
            <TabsTrigger value="dataset" className="flex items-center gap-1.5 py-2 text-xs">
              <ImageIcon className="size-3.5" /> Dataset ({imageTotal})
            </TabsTrigger>
            <TabsTrigger value="versions" className="flex items-center gap-1.5 py-2 text-xs">
              <DatabaseIcon className="size-3.5" /> Versions ({versions.length})
            </TabsTrigger>
            <TabsTrigger value="export" className="flex items-center gap-1.5 py-2 text-xs">
              <FileTextIcon className="size-3.5" /> Export
            </TabsTrigger>
            <TabsTrigger value="settings" className="flex items-center gap-1.5 py-2 text-xs">
              <SettingsIcon className="size-3.5" /> Settings
            </TabsTrigger>
          </TabsList>

          {/* TAB 1: OVERVIEW */}
          <TabsContent value="overview" className="space-y-6">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <Card className="p-4 space-y-1">
                <span className="text-xs text-muted-foreground font-medium">Collection Runs</span>
                <p className="text-2xl font-bold">{jobs.length}</p>
                <p className="text-[11px] text-muted-foreground">{stats?.active_jobs || 0} currently active</p>
              </Card>

              <Card className="p-4 space-y-1">
                <span className="text-xs text-muted-foreground font-medium">Curated Images</span>
                <p className="text-2xl font-bold text-green-text">{stats?.total_curated || 0}</p>
                <div className="space-y-1 pt-1">
                  <div className="flex justify-between text-[11px]">
                    <span className="text-muted-foreground">Goal: {project.target_count}</span>
                    <span className="font-semibold">{collectionPct}%</span>
                  </div>
                  <Progress value={collectionPct} className="h-1.5" />
                </div>
              </Card>

              <Card className="p-4 space-y-1">
                <span className="text-xs text-muted-foreground font-medium">Annotation Batches</span>
                <p className="text-2xl font-bold text-primary-text">{assignments.length}</p>
                <p className="text-[11px] text-muted-foreground">{stats?.total_datasets || 0} datasets registered</p>
              </Card>

              <Card className="p-4 space-y-1">
                <span className="text-xs text-muted-foreground font-medium">Certified Annotations</span>
                <p className="text-2xl font-bold text-primary">{stats?.items_approved || 0}</p>
                <div className="space-y-1 pt-1">
                  <div className="flex justify-between text-[11px]">
                    <span className="text-muted-foreground">Cert. Progress</span>
                    <span className="font-semibold">{annotationPct}%</span>
                  </div>
                  <Progress value={annotationPct} className="h-1.5" />
                </div>
              </Card>
            </div>

            {/* Task-Based Output Contract Card */}
            <Card className="p-5 border-line-primary bg-primary-lightest/40 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <SparklesIcon className="size-4 text-primary-text" />
                  <h3 className="font-semibold text-sm text-foreground">Task-Based Output Contract (Single Source of Truth)</h3>
                </div>
                <Badge variant="outline" className="font-mono text-xs">Strict Mode Active</Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                All data sourcing runs, SAM 3.1 AI inference, and export formats in this project automatically inherit this contract:
              </p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs pt-1">
                <div className="p-3 bg-background rounded-lg border space-y-1">
                  <span className="text-[11px] text-muted-foreground uppercase font-bold">Selected Task</span>
                  <p className="font-semibold text-foreground text-sm">{project.task_type.replace(/_/g, ' ')}</p>
                </div>
                <div className="p-3 bg-background rounded-lg border space-y-1">
                  <span className="text-[11px] text-muted-foreground uppercase font-bold">Required Output</span>
                  <p className="font-semibold text-primary-text text-sm">{taskInfo.output}</p>
                </div>
                <div className="p-3 bg-background rounded-lg border space-y-1">
                  <span className="text-[11px] text-muted-foreground uppercase font-bold">Canonical Storage Format</span>
                  <p className="font-semibold text-foreground text-sm">{taskInfo.format}</p>
                </div>
              </div>
            </Card>

            {/* Storage & Taxonomy Details */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Card className="p-5 space-y-3">
                <h3 className="font-semibold text-sm flex items-center gap-2">
                  <HardDriveIcon className="size-4 text-primary" /> Project Storage Destination
                </h3>
                <div className="space-y-2 text-xs">
                  <div className="flex justify-between py-1 border-b">
                    <span className="text-muted-foreground">Storage Type:</span>
                    <span className="font-semibold uppercase">{project.storage_destination || 'NAS'}</span>
                  </div>
                  <div className="flex justify-between py-1 border-b">
                    <span className="text-muted-foreground">Ingestion Folder:</span>
                    <span className="font-mono font-semibold text-foreground">{project.nas_path || '/ai_data_collection/test'}</span>
                  </div>
                  <div className="flex justify-between py-1">
                    <span className="text-muted-foreground">Status:</span>
                    <Badge variant="secondary" className="text-[10px]">Auto-Provisioned & Verified</Badge>
                  </div>
                </div>
              </Card>

              <Card className="p-5 space-y-3">
                <h3 className="font-semibold text-sm flex items-center gap-2">
                  <DatabaseIcon className="size-4 text-primary" /> Label Taxonomy ({taxonomyList.length || project.target_labels?.length || 0} classes)
                </h3>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {taxonomyList.length > 0 ? (
                    taxonomyList.map((t) => (
                      <Badge key={t.name} variant="secondary" className="text-xs px-2 py-0.5">
                        <span className="font-mono text-[10px] mr-1 opacity-70">#{t.id}</span>
                        {t.name}
                        {t.synonyms && t.synonyms.length > 0 && (
                          <span className="text-[10px] text-muted-foreground ml-1">({t.synonyms.join(', ')})</span>
                        )}
                      </Badge>
                    ))
                  ) : (
                    (project.target_labels || []).map((lbl) => (
                      <Badge key={lbl} variant="secondary" className="text-xs">
                        {lbl}
                      </Badge>
                    ))
                  )}
                </div>
              </Card>
            </div>
          </TabsContent>

          {/* TAB 2: DATA SOURCES */}
          <TabsContent value="sources" className="space-y-4">
            <Card className="p-5 space-y-3 border-line-primary bg-primary-lightest/40">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <SparklesIcon className="size-4 text-primary-text" />
                  <h3 className="font-semibold text-sm">Automated Data Sourcing Pipeline</h3>
                </div>
                <Badge className="bg-primary-lightest text-primary-text border-line-primary">Active Mode: AUTO</Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                In Auto mode, collection runs automatically discover, verify relevance, deduplicate, and balance data extraction across public benchmarks, ML platforms, and web sources.
              </p>
            </Card>

            <div className="space-y-4">
              {CONNECTOR_GROUPS.map((grp) => (
                <div key={grp.category} className="space-y-2">
                  <h4 className="text-xs font-bold text-muted-foreground uppercase tracking-wider">{grp.category}</h4>
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3">
                    {grp.items.map((item) => (
                      <Card key={item.id} className="p-3.5 space-y-1.5 bg-card/50">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-xs text-foreground">{item.name}</span>
                          <span className="size-2 rounded-full bg-green" title="Online" />
                        </div>
                        <p className="text-[11px] text-muted-foreground line-clamp-2">{item.desc}</p>
                      </Card>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </TabsContent>

          {/* TAB 3: COLLECTION RUNS */}
          <TabsContent value="runs" className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold">Project Collection Runs</h3>
                <p className="text-xs text-muted-foreground">
                  Executed data collection jobs inheriting this project's task type and NAS destination.
                </p>
              </div>
              <Button
                size="sm"
                onClick={() => {
                  setJobQuery((project.target_labels || []).join(', ') || project.name)
                  setShowJobModal(true)
                }}
                className="gap-1.5 text-xs"
              >
                <PlusIcon className="size-3.5" /> Launch Collection Run
              </Button>
            </div>

            <Card className="overflow-hidden">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/30">
                    <TableHead className="text-xs">Run Name</TableHead>
                    <TableHead className="text-xs">Concept Query</TableHead>
                    <TableHead className="text-xs">Status</TableHead>
                    <TableHead className="text-xs">Discovered</TableHead>
                    <TableHead className="text-xs">Downloaded</TableHead>
                    <TableHead className="text-xs">Accepted</TableHead>
                    <TableHead className="text-xs">Target</TableHead>
                    <TableHead className="text-xs text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {jobs.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={8} className="text-center py-8 text-xs text-muted-foreground">
                        No collection runs launched for this project yet.
                      </TableCell>
                    </TableRow>
                  ) : (
                    jobs.map((j) => (
                      <TableRow key={j.id} className="text-xs">
                        <TableCell className="font-semibold">
                          <Link
                            to={`/jobs/${j.id}?projectId=${project.id}`}
                            state={{ fromProjectId: project.id }}
                            className="text-primary hover:underline"
                          >
                            {j.name}
                          </Link>
                        </TableCell>
                        <TableCell className="font-mono">{j.query}</TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              j.status === 'COMPLETED'
                                ? 'default'
                                : j.status === 'RUNNING'
                                ? 'secondary'
                                : 'outline'
                            }
                            className="text-[10px]"
                          >
                            {j.status}
                          </Badge>
                        </TableCell>
                        <TableCell>{j.total_discovered}</TableCell>
                        <TableCell>{j.total_downloaded}</TableCell>
                        <TableCell className="font-bold text-green-text">{j.total_accepted}</TableCell>
                        <TableCell>{j.target_count}</TableCell>
                        <TableCell className="text-right space-x-1">
                          {j.status === 'RUNNING' && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-7 px-2 text-yellow-text"
                              onClick={() => handleJobAction(j.id, 'pause')}
                            >
                              <PauseIcon className="size-3" />
                            </Button>
                          )}
                          {j.status === 'PAUSED' && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-7 px-2 text-green-text"
                              onClick={() => handleJobAction(j.id, 'resume')}
                            >
                              <PlayIcon className="size-3" />
                            </Button>
                          )}
                          <Button asChild size="sm" variant="outline" className="h-7 text-[11px]">
                            <Link to={`/jobs/${j.id}/assets`}>Assets</Link>
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </Card>
          </TabsContent>

          {/* TAB 4: AI PROCESSING CONFIG */}
          <TabsContent value="ai_processing" className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold">AI Inference & Filtering Pipeline Settings</h3>
                <p className="text-xs text-muted-foreground">
                  Configure SAM 3.1 proposal thresholds, mask fineness, and deduplication settings.
                </p>
              </div>
              <Button size="sm" onClick={handleSaveAiConfig} disabled={savingAiConfig} className="text-xs">
                {savingAiConfig ? 'Saving...' : 'Save AI Settings'}
              </Button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* SAM 3.1 Settings */}
              <Card className="p-5 space-y-4">
                <div className="flex items-center gap-2">
                  <SparklesIcon className="size-4 text-primary" />
                  <h4 className="font-semibold text-sm">Meta SAM 3 (SAM 3.1 Multiplex) Settings</h4>
                </div>
                <div className="space-y-3 text-xs">
                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <Label className="text-xs">Detection Confidence Threshold</Label>
                      <span className="font-mono font-bold">
                        {sam3Confidence.toFixed(2)} ({Math.round(sam3Confidence * 100)}%)
                      </span>
                    </div>
                    <Input
                      type="range"
                      min="0.05"
                      max="0.95"
                      step="0.05"
                      value={sam3Confidence}
                      onChange={(e) => setSam3Confidence(parseFloat(e.target.value))}
                    />
                    <p className="text-[11px] text-muted-foreground">
                      Minimum model score required to accept candidate concept proposals.
                    </p>
                  </div>

                  <div className="space-y-1 pt-2">
                    <div className="flex justify-between">
                      <Label className="text-xs">Mask Binarization Threshold</Label>
                      <span className="font-mono font-bold">
                        {sam3MaskThreshold.toFixed(2)} ({Math.round(sam3MaskThreshold * 100)}%)
                      </span>
                    </div>
                    <Input
                      type="range"
                      min="0.10"
                      max="0.90"
                      step="0.05"
                      value={sam3MaskThreshold}
                      onChange={(e) => setSam3MaskThreshold(parseFloat(e.target.value))}
                    />
                    <p className="text-[11px] text-muted-foreground">
                      Probability threshold for polygon contour extraction and mask binarization.
                    </p>
                  </div>

                  <div
                    className="space-y-1 pt-2"
                    title="Adjust mask fineness: lower=finer, higher=coarser [Default: 0.001]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <Label
                        htmlFor="sam3-mask-fineness-slider"
                        className="text-xs"
                        title="Adjust mask fineness: lower=finer, higher=coarser [Default: 0.001]"
                      >
                        Adjust mask fineness: lower=finer, higher=coarser
                      </Label>
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold">{sam3MaskFineness.toFixed(4)}</span>
                        {Math.abs(sam3MaskFineness - 0.001) > 1e-6 && (
                          <button
                            type="button"
                            onClick={() => setSam3MaskFineness(0.001)}
                            className="text-[10px] text-primary hover:underline"
                            title="Reset to default 0.001"
                          >
                            Reset
                          </button>
                        )}
                      </div>
                    </div>
                    <Input
                      id="sam3-mask-fineness-slider"
                      type="range"
                      min="0.0005"
                      max="0.0200"
                      step="0.0005"
                      value={sam3MaskFineness}
                      title="Adjust mask fineness: lower=finer, higher=coarser [Default: 0.001]"
                      onChange={(e) => setSam3MaskFineness(parseFloat(e.target.value))}
                    />
                    <p className="text-[11px] text-muted-foreground">
                      Controls SAM 3 polygon contour simplification. Lower values preserve finer boundary details; higher values produce smoother, coarser contours. Default: 0.001.
                    </p>
                  </div>
                </div>
              </Card>

              {/* Deduplication Settings */}
              <Card className="p-5 space-y-4">
                <div className="flex items-center gap-2">
                  <SlidersIcon className="size-4 text-primary" />
                  <h4 className="font-semibold text-sm">Deduplication Settings</h4>
                </div>
                <div className="space-y-3 text-xs">
                  <div className="space-y-1 pt-1">
                    <div className="flex justify-between">
                      <Label className="text-xs">Deduplication Similarity Threshold</Label>
                      <span className="font-mono font-bold">{dedupThreshold}</span>
                    </div>
                    <Input
                      type="range"
                      min="0.80"
                      max="0.99"
                      step="0.01"
                      value={dedupThreshold}
                      onChange={(e) => setDedupThreshold(parseFloat(e.target.value))}
                    />
                    <p className="text-[11px] text-muted-foreground">
                      Visual similarity cutoff used to filter out duplicate or near-duplicate images across jobs.
                    </p>
                  </div>
                </div>
              </Card>
            </div>
          </TabsContent>

          {/* TAB 5: ANNOTATION REVIEW */}
          <TabsContent value="annotation_review" className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold">Annotation Review & Verification Queue</h3>
                <p className="text-xs text-muted-foreground">
                  Verify auto-annotated instances, certify quality, or dispatch dynamic batches to annotators.
                </p>
              </div>
              <Button size="sm" onClick={() => setShowBatchModal(true)} className="gap-1.5 text-xs">
                <PlusIcon className="size-3.5" /> Create Dynamic Batches ({totalEligibleCount})
              </Button>
            </div>

            {/* Review Items Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-4">
              {reviews.length === 0 ? (
                <div className="col-span-4 p-8 text-center border rounded-lg text-xs text-muted-foreground">
                  No pending annotation items in the verification queue.
                </div>
              ) : (
                reviews.slice(0, 12).map((item) => (
                  <Card key={item.id} className="overflow-hidden p-3 space-y-2">
                    <div className="relative aspect-video rounded-md bg-muted overflow-hidden">
                      <img
                        src={`${item.image_url}${item.image_url.includes('?') ? '&' : '?'}token=${token}`}
                        alt="Annotation item"
                        className="w-full h-full object-cover"
                      />
                      <Badge className="absolute top-1.5 left-1.5 text-[10px] bg-bg-invert text-txt-on-invert">
                        {item.item_state}
                      </Badge>
                    </div>
                    <div className="text-xs space-y-1">
                      <p className="font-mono text-[11px] text-muted-foreground truncate">{item.file_path}</p>
                      <div className="flex items-center gap-1.5 pt-1">
                        <Button
                          size="sm"
                          variant="default"
                          className="flex-1 h-7 text-xs bg-green hover:bg-green-dark text-txt-button-invert"
                          onClick={() => handleReviewAction(item.id, 'APPROVE')}
                          disabled={reviewingItemId === item.id}
                        >
                          <CheckIcon className="size-3 mr-1" /> Approve
                        </Button>
                        <Button
                          size="sm"
                          variant="destructive"
                          className="flex-1 h-7 text-xs"
                          onClick={() => handleReviewAction(item.id, 'REJECT')}
                          disabled={reviewingItemId === item.id}
                        >
                          <XIcon className="size-3 mr-1" /> Reject
                        </Button>
                      </div>
                    </div>
                  </Card>
                ))
              )}
            </div>
          </TabsContent>

          {/* TAB 6: DATASET ASSETS */}
          <TabsContent value="dataset" className="space-y-4">
            <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3">
              <div className="flex items-center gap-2 flex-1 max-w-sm">
                <SearchIcon className="size-4 text-muted-foreground" />
                <Input
                  placeholder="Search assets by filename or ID..."
                  value={assetSearch}
                  onChange={(e) => setAssetSearch(e.target.value)}
                  className="h-8 text-xs"
                />
              </div>

              <div className="flex items-center gap-2">
                <Select value={statusFilter} onValueChange={setStatusFilter}>
                  <SelectTrigger className="h-8 text-xs w-[140px]">
                    <SelectValue placeholder="Status" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="ALL">All Statuses</SelectItem>
                    <SelectItem value="completed">Completed</SelectItem>
                    <SelectItem value="nas_verified">NAS Verified</SelectItem>
                    <SelectItem value="ready_for_upload">Ready Upload</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            {/* Asset Thumbnails Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-6 gap-3">
              {images.map((img) => (
                <div
                  key={img.asset_id}
                  onClick={() => setPreviewAsset(img)}
                  className="group relative aspect-square rounded-lg border bg-muted overflow-hidden cursor-pointer hover:ring-2 hover:ring-primary"
                >
                  <img
                    src={`/api/v1/curation/assets/${img.asset_id}/thumbnail?token=${token}`}
                    alt="Asset thumbnail"
                    className="w-full h-full object-cover group-hover:scale-105 transition-transform"
                    loading="lazy"
                  />
                  {img.has_annotations && (
                    <div className="absolute top-1.5 right-1.5 bg-green text-txt-button-invert text-[9px] px-1.5 py-0.5 rounded font-medium shadow-sm">
                      Annotated
                    </div>
                  )}
                  <div className="absolute inset-x-0 bottom-0 p-1.5 bg-gradient-to-t from-black/80 to-transparent text-white text-[10px]">
                    <p className="truncate font-mono">{img.file_path.split('/').pop()}</p>
                  </div>
                </div>
              ))}
            </div>
          </TabsContent>

          {/* TAB 7: DATASET VERSIONS */}
          <TabsContent value="versions" className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold">Frozen Dataset Versions</h3>
                <p className="text-xs text-muted-foreground">
                  Immutable, reproducible dataset snapshots with complete manifests.
                </p>
              </div>
              <Button
                size="sm"
                onClick={() => {
                  setVersionTag(`v1.${versions.length}`)
                  setShowVersionModal(true)
                }}
                className="gap-1.5 text-xs"
              >
                <PlusIcon className="size-3.5" /> Freeze New Version
              </Button>
            </div>

            <Card className="overflow-hidden">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/30">
                    <TableHead className="text-xs">Version Tag</TableHead>
                    <TableHead className="text-xs">Task Type</TableHead>
                    <TableHead className="text-xs">Total Images</TableHead>
                    <TableHead className="text-xs">Certified Annotations</TableHead>
                    <TableHead className="text-xs">Format</TableHead>
                    <TableHead className="text-xs">Created Date</TableHead>
                    <TableHead className="text-xs text-right">Manifest</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {versions.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={7} className="text-center py-8 text-xs text-muted-foreground">
                        No frozen dataset versions created yet. Click "Freeze New Version" to capture a release snapshot.
                      </TableCell>
                    </TableRow>
                  ) : (
                    versions.map((v) => (
                      <TableRow key={v.id} className="text-xs">
                        <TableCell className="font-bold font-mono">{v.version_tag}</TableCell>
                        <TableCell>{v.task_type}</TableCell>
                        <TableCell>{v.total_images}</TableCell>
                        <TableCell className="font-bold text-primary">{v.total_annotations}</TableCell>
                        <TableCell>
                          <Badge variant="outline" className="text-[10px]">{v.export_format}</Badge>
                        </TableCell>
                        <TableCell>{new Date(v.created_at).toLocaleDateString()}</TableCell>
                        <TableCell className="text-right">
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-7 text-xs"
                            onClick={() => setSelectedManifest(v.manifest)}
                          >
                            <EyeIcon className="size-3.5 mr-1" /> View
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </Card>
          </TabsContent>

          {/* TAB 8: EXPORT */}
          <TabsContent value="export" className="space-y-4">
            <Card className="p-5 space-y-4">
              <div className="space-y-1">
                <h3 className="font-semibold text-sm">Export Certified Dataset</h3>
                <p className="text-xs text-muted-foreground">
                  Generate package archives conforming to the project's task contract ({taskInfo.output}).
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3 pt-2">
                <Card className="p-4 space-y-2 border-primary/20 bg-primary/5">
                  <span className="font-bold text-xs">YOLO Package (.zip)</span>
                  <p className="text-[11px] text-muted-foreground">
                    Includes normalized labels with class mappings.
                  </p>
                  <Button size="sm" variant="default" className="w-full h-8 text-xs">
                    <DownloadIcon className="size-3.5 mr-1.5" /> Download YOLO
                  </Button>
                </Card>

                <Card className="p-4 space-y-2">
                  <span className="font-bold text-xs">COCO JSON (.zip)</span>
                  <p className="text-[11px] text-muted-foreground">
                    Standard MS-COCO instances annotation dictionary.
                  </p>
                  <Button size="sm" variant="outline" className="w-full h-8 text-xs">
                    <DownloadIcon className="size-3.5 mr-1.5" /> Download COCO
                  </Button>
                </Card>

                <Card className="p-4 space-y-2">
                  <span className="font-bold text-xs">Pascal VOC XML (.zip)</span>
                  <p className="text-[11px] text-muted-foreground">
                    XML annotation files with bboxes.
                  </p>
                  <Button size="sm" variant="outline" className="w-full h-8 text-xs">
                    <DownloadIcon className="size-3.5 mr-1.5" /> Download VOC
                  </Button>
                </Card>

                <Card className="p-4 space-y-2">
                  <span className="font-bold text-xs">LabelMe JSON (.zip)</span>
                  <p className="text-[11px] text-muted-foreground">
                    X-AnyLabeling JSON sidecars with polygon contours.
                  </p>
                  <Button size="sm" variant="outline" className="w-full h-8 text-xs">
                    <DownloadIcon className="size-3.5 mr-1.5" /> Download LabelMe
                  </Button>
                </Card>
              </div>
            </Card>
          </TabsContent>

          {/* TAB 9: SETTINGS */}
          <TabsContent value="settings" className="space-y-6">
            <Card className="p-5 space-y-4">
              <h3 className="font-semibold text-sm">General Project Settings</h3>
              <div className="space-y-3 max-w-lg text-xs">
                <div className="space-y-1">
                  <Label className="text-xs">Project Name</Label>
                  <Input value={settingsName} onChange={(e) => setSettingsName(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">Project Target Curated Images Goal</Label>
                  <Input
                    type="number"
                    min={1}
                    value={settingsTargetCount}
                    onChange={(e) => setSettingsTargetCount(e.target.value)}
                    placeholder="e.g. 10, 50, 100, 1000"
                  />
                  <p className="text-[11px] text-muted-foreground">The overall curated images quota for this project workspace.</p>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">Description</Label>
                  <Textarea value={settingsDesc} onChange={(e) => setSettingsDesc(e.target.value)} rows={3} />
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">NAS Storage Path</Label>
                  <Input value={settingsNasPath} onChange={(e) => setSettingsNasPath(e.target.value)} />
                </div>
                <Button size="sm" onClick={handleSaveSettings} disabled={savingSettings} className="text-xs">
                  {savingSettings ? 'Saving...' : 'Save Settings'}
                </Button>
              </div>
            </Card>

            {/* Label Taxonomy Editor */}
            <Card className="p-5 space-y-4">
              <h3 className="font-semibold text-sm">Label Taxonomy Management</h3>
              <div className="space-y-3 max-w-lg text-xs">
                <div className="flex gap-2">
                  <Input
                    placeholder="Class name (e.g. helmet)"
                    value={newClassName}
                    onChange={(e) => setNewClassName(e.target.value)}
                    className="h-8 text-xs"
                  />
                  <Input
                    placeholder="Synonyms (comma separated)"
                    value={newClassSynonyms}
                    onChange={(e) => setNewClassSynonyms(e.target.value)}
                    className="h-8 text-xs"
                  />
                  <Button size="sm" onClick={handleAddTaxonomyClass} className="h-8 text-xs">
                    Add Class
                  </Button>
                </div>

                <div className="space-y-2 pt-2">
                  {taxonomyList.map((t, idx) => (
                    <div key={t.name} className="flex items-center justify-between p-2 rounded-md border text-xs">
                      <div>
                        <span className="font-bold mr-2">#{t.id} {t.name}</span>
                        {t.synonyms && t.synonyms.length > 0 && (
                          <span className="text-muted-foreground text-[11px]">({t.synonyms.join(', ')})</span>
                        )}
                      </div>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-6 w-6 p-0 text-destructive"
                        onClick={() => handleRemoveTaxonomyClass(idx)}
                      >
                        <Trash2Icon className="size-3.5" />
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            </Card>

            {/* Danger Zone */}
            <Card className="p-5 border-line-red space-y-3 bg-red-lightest">
              <h3 className="font-semibold text-sm text-red-text">Danger Zone</h3>
              <p className="text-xs text-muted-foreground">
                Permanently delete this project, collection jobs, predictions, and datasets.
              </p>
              <Button size="sm" variant="destructive" onClick={() => setShowDeleteModal(true)} className="text-xs">
                Delete Project
              </Button>
            </Card>
          </TabsContent>
        </Tabs>
      </div>

      {/* Collect Data Modal */}
      <Dialog open={showJobModal} onOpenChange={setShowJobModal}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-base font-semibold">Launch Collection Run</DialogTitle>
            <DialogDescription className="text-xs">
              Dispatches multi-connector sourcing for this project. Automatically inherits the project's taxonomy contract, AI filtering thresholds, and storage destination.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleCreateJob} className="space-y-4 pt-1">
            {/* Automatic Project Taxonomy Summary */}
            <div className="p-3.5 rounded-xl border bg-muted/20 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold flex items-center gap-1.5 text-foreground">
                  <DatabaseIcon className="size-3.5 text-primary" /> Inherited Project Taxonomy ({taxonomyList.length || project.target_labels?.length || 1} classes)
                </span>
                <Badge variant="outline" className="text-[10px] text-green-text bg-green-lightest border-line-green">
                  Auto-Loaded
                </Badge>
              </div>

              {taxonomyList.length > 0 ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  {taxonomyList.map((t) => (
                    <div key={t.name} className="p-2.5 rounded-lg border bg-card space-y-1 shadow-2xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-foreground flex items-center gap-1.5">
                          <span className="size-2 rounded-full bg-primary shrink-0" />
                          {t.name}
                        </span>
                        <span className="font-mono text-[10px] text-muted-foreground">ID: #{t.id}</span>
                      </div>
                      {t.synonyms && t.synonyms.length > 0 && (
                        <p className="text-[11px] text-muted-foreground truncate">
                          <strong>Synonyms:</strong> {t.synonyms.join(', ')}
                        </p>
                      )}
                      {t.prompts && t.prompts.length > 0 && (
                        <p className="text-[11px] text-muted-foreground truncate">
                          <strong>Search Prompts:</strong> {t.prompts.join(', ')}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {(project.target_labels || [project.name]).map((lbl) => (
                    <Badge key={lbl} variant="secondary" className="text-xs font-medium px-2 py-0.5">
                      {lbl}
                    </Badge>
                  ))}
                </div>
              )}
            </div>

            {/* Optional Search Query Override */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label className="text-xs font-medium">Search Query Override (Optional)</Label>
                <span className="text-[10px] text-muted-foreground">Default: Project Taxonomy Prompts</span>
              </div>
              <Input
                placeholder={`Leave blank to use project taxonomy: "${(project.target_labels || []).join(', ') || project.name}"`}
                value={jobQuery}
                onChange={(e) => setJobQuery(e.target.value)}
                className="h-9 text-xs"
              />
              <p className="text-[11px] text-muted-foreground">
                Optional: Enter a specific search query only if you want to override the default project taxonomy prompts for this specific run.
              </p>
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs font-medium">Target Curated Images Count (Optional)</Label>
              <Input
                type="text"
                inputMode="numeric"
                placeholder={project?.target_count ? `Leave blank for project goal (${project.target_count})` : "Enter any number, e.g. 50"}
                value={jobTarget}
                onChange={(e) => setJobTarget(e.target.value)}
                className="h-9 text-xs max-w-[240px]"
              />
              <p className="text-[11px] text-muted-foreground">
                Enter any number you want to collect, or leave blank to inherit project goal ({project?.target_count || 100}).
              </p>
              {jobTarget && !isNaN(parseInt(jobTarget, 10)) && parseInt(jobTarget, 10) !== project?.target_count && (
                <div className="flex items-center space-x-2 pt-1">
                  <input
                    type="checkbox"
                    id="sync-goal-checkbox"
                    checked={syncProjectGoal}
                    onChange={(e) => setSyncProjectGoal(e.target.checked)}
                    className="rounded border-line-subtle text-primary focus:ring-ring-primary h-3.5 w-3.5 cursor-pointer"
                  />
                  <Label htmlFor="sync-goal-checkbox" className="text-xs cursor-pointer font-normal text-muted-foreground">
                    Also update Project Goal to {jobTarget} images (currently {project?.target_count || 100})
                  </Label>
                </div>
              )}
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label className="text-xs font-medium">Data Sourcing Mode *</Label>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant={useAutoSources ? "default" : "outline"}
                    size="sm"
                    className="h-7 text-xs px-2.5 font-medium"
                    onClick={() => {
                      setUseAutoSources(true)
                      setJobSources([])
                    }}
                  >
                    Auto (Recommended)
                  </Button>
                  <Button
                    type="button"
                    variant={!useAutoSources ? "default" : "outline"}
                    size="sm"
                    className="h-7 text-xs px-2.5 font-medium"
                    onClick={() => setUseAutoSources(false)}
                  >
                    Custom Connectors ({jobSources.length})
                  </Button>
                </div>
              </div>

              {useAutoSources ? (
                <div className="p-3 border rounded-lg bg-primary/5 border-primary/20 space-y-1 text-xs">
                  <span className="font-semibold text-primary">⚡ Auto Sourcing Pipeline Active</span>
                  <p className="text-[11px] text-muted-foreground">
                    Automatically orchestrates discovery and downloading across all available data connectors.
                  </p>
                </div>
              ) : (
                <div className="space-y-3 border rounded-lg p-3 bg-muted/20">
                  {CONNECTOR_GROUPS.map((grp) => (
                    <div key={grp.category} className="space-y-1.5">
                      <span className="text-[11px] font-bold text-muted-foreground uppercase">{grp.category}</span>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {grp.items.map((item) => {
                          const isChecked = jobSources.includes(item.id)
                          return (
                            <label
                              key={item.id}
                              className={`flex items-start gap-2 p-2 rounded border cursor-pointer text-xs ${
                                isChecked ? 'bg-primary/5 border-primary ring-1 ring-primary' : 'bg-background'
                              }`}
                            >
                              <input
                                type="checkbox"
                                checked={isChecked}
                                onChange={(e) => {
                                  if (e.target.checked) setJobSources([...jobSources, item.id])
                                  else setJobSources(jobSources.filter((x) => x !== item.id))
                                }}
                                className="mt-0.5"
                              />
                              <div>
                                <span className="font-semibold block">{item.name}</span>
                                <span className="text-[10px] text-muted-foreground line-clamp-1">{item.desc}</span>
                              </div>
                            </label>
                          )
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Advanced Options for Run Sources */}
              <div className="pt-2">
                <ProjectSourcesAdvancedSection
                  activeSources={jobSources}
                  config={jobAdvancedConfig}
                  onChange={setJobAdvancedConfig}
                  defaultOpen={false}
                />
              </div>
            </div>

            <DialogFooter className="pt-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setShowJobModal(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={submittingJob}>
                {submittingJob ? 'Starting Collection...' : 'Launch Collection Run'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Freeze Dataset Version Modal */}
      <Dialog open={showVersionModal} onOpenChange={setShowVersionModal}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-semibold">Freeze Dataset Version</DialogTitle>
            <DialogDescription className="text-xs">
              Creates an immutable snapshot of all currently curated images and certified annotations.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleCreateVersion} className="space-y-3 pt-2 text-xs">
            <div className="space-y-1">
              <Label className="text-xs font-medium">Version Tag *</Label>
              <Input
                placeholder="e.g. v1.0, 2026.11.v1"
                value={versionTag}
                onChange={(e) => setVersionTag(e.target.value)}
                required
                className="h-8 text-xs font-mono font-bold"
              />
            </div>

            <div className="space-y-1">
              <Label className="text-xs font-medium">Export Format</Label>
              <Select value={versionFormat} onValueChange={setVersionFormat}>
                <SelectTrigger className="h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="YOLO">YOLO Format</SelectItem>
                  <SelectItem value="COCO">COCO JSON</SelectItem>
                  <SelectItem value="VOC">Pascal VOC XML</SelectItem>
                  <SelectItem value="LABELME">LabelMe / X-AnyLabeling</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1">
              <Label className="text-xs font-medium">Version Notes / Description</Label>
              <Textarea
                placeholder="Optional notes describing changes or quality in this release..."
                value={versionDesc}
                onChange={(e) => setVersionDesc(e.target.value)}
                rows={2}
                className="text-xs"
              />
            </div>

            <DialogFooter className="pt-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setShowVersionModal(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={submittingVersion || !versionTag.trim()}>
                {submittingVersion ? 'Freezing...' : 'Freeze Version'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Manifest Viewer Dialog */}
      <Dialog open={Boolean(selectedManifest)} onOpenChange={() => setSelectedManifest(null)}>
        <DialogContent className="max-w-xl max-h-[80vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Dataset Version Manifest</DialogTitle>
          </DialogHeader>
          <pre className="p-3 bg-muted rounded-md text-[11px] font-mono overflow-x-auto">
            {JSON.stringify(selectedManifest, null, 2)}
          </pre>
        </DialogContent>
      </Dialog>

      {/* Dynamic Batch Creation Modal */}
      <Dialog open={showBatchModal} onOpenChange={setShowBatchModal}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-base font-semibold">Create Dynamic Batches</DialogTitle>
            <DialogDescription className="text-xs">
              Distribute {selectedCount} curated images into atomic batches for desktop workstation annotators.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleCreateDynamicBatches} className="space-y-3 pt-2 text-xs">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label className="text-xs">Batch Prefix</Label>
                <Input
                  value={batchTitlePrefix}
                  onChange={(e) => setBatchTitlePrefix(e.target.value)}
                  className="h-8 text-xs"
                />
              </div>
              <div className="space-y-1">
                <Label className="text-xs">Images Per Batch</Label>
                <Input
                  type="text"
                  inputMode="numeric"
                  value={imagesPerBatch}
                  onChange={(e) => setImagesPerBatch(parseInt(e.target.value, 10) || 1)}
                  className="h-8 text-xs font-mono font-bold"
                />
              </div>
            </div>

            <div className="space-y-1">
              <Label className="text-xs">Assign Workstation Annotator (Optional)</Label>
              <Select
                value={String(selectedUser)}
                onValueChange={(val) =>
                  setSelectedUser(val === 'unassigned' ? 'unassigned' : parseInt(val, 10))
                }
              >
                <SelectTrigger className="h-8 text-xs">
                  <SelectValue placeholder="Leave Unassigned" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="unassigned">-- Unassigned (Annotators Claim on Desktop App) --</SelectItem>
                  {users.map((u) => (
                    <SelectItem key={u.id} value={String(u.id)}>
                      {u.username} ({u.role})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="p-2.5 rounded-md border bg-muted/30 text-[11px]">
              Will generate <span className="font-bold text-foreground">{calculatedBatches.length} batches</span> of up to{' '}
              <span className="font-bold text-foreground">{imagesPerBatch} images</span> each.
            </div>

            <DialogFooter className="pt-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setShowBatchModal(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={submittingBatches || selectedCount === 0}>
                {submittingBatches ? 'Creating Batches...' : 'Generate & Dispatch Batches'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Asset Preview Modal */}
      <Dialog open={Boolean(previewAsset)} onOpenChange={(open) => !open && setPreviewAsset(null)}>
        <DialogContent className="max-w-3xl w-[calc(100vw-2rem)] overflow-hidden">
          <DialogHeader className="min-w-0 pr-8">
            <DialogTitle
              className="text-sm font-semibold truncate"
              title={previewAsset?.file_path || 'Asset Inspector'}
            >
              {previewAsset?.file_path || 'Asset Inspector'}
            </DialogTitle>
          </DialogHeader>
          {previewAsset && (
            <div className="space-y-3 min-w-0">
              <div className="rounded-lg border bg-black flex items-center justify-center h-[380px] sm:h-[420px] w-full overflow-hidden">
                <img
                  src={previewAsset.thumbnail_url || `/api/v1/handoff/assets/${previewAsset.asset_id}/file`}
                  alt=""
                  className="max-h-full max-w-full object-contain"
                />
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs min-w-0">
                <div className="p-2 border rounded bg-bg-sunken min-w-0">
                  <span className="text-muted-foreground block text-[10px]">Source:</span>
                  <span className="font-semibold uppercase block truncate">{previewAsset.source_type}</span>
                </div>
                <div className="p-2 border rounded bg-bg-sunken min-w-0">
                  <span className="text-muted-foreground block text-[10px]">Dimensions:</span>
                  <span className="font-mono font-semibold block truncate">{previewAsset.width || '?'} x {previewAsset.height || '?'}</span>
                </div>
                <div className="p-2 border rounded bg-bg-sunken min-w-0">
                  <span className="text-muted-foreground block text-[10px]">Relevance:</span>
                  <span className="font-semibold text-green-text block truncate">
                    {previewAsset.relevance_score ? `${(previewAsset.relevance_score * 100).toFixed(0)}%` : 'Passed'}
                  </span>
                </div>
                <div className="p-2 border rounded bg-bg-sunken min-w-0">
                  <span className="text-muted-foreground block text-[10px]">Status:</span>
                  <Badge variant="outline" className="text-[10px] max-w-full truncate">{previewAsset.status}</Badge>
                </div>
                <div className="p-2 border rounded bg-bg-sunken min-w-0 col-span-2 sm:col-span-1">
                  <span className="text-muted-foreground block text-[10px]">Annotation:</span>
                  <Badge variant={previewAsset.has_annotations ? "default" : "secondary"} className="text-[10px] max-w-full truncate">
                    {previewAsset.has_annotations ? "SAM 3 Annotated" : "Pending"}
                  </Badge>
                </div>
              </div>
            </div>
          )}
          <DialogFooter>
            <Button size="sm" onClick={() => setPreviewAsset(null)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Modal */}
      <Dialog open={showDeleteModal} onOpenChange={setShowDeleteModal}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-destructive font-semibold">Delete Project</DialogTitle>
            <DialogDescription className="text-xs">
              Are you sure you want to permanently delete "{project.name}"? This action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setShowDeleteModal(false)}>
              Cancel
            </Button>
            <Button variant="destructive" size="sm" onClick={handleDeleteProject}>
              Confirm Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
