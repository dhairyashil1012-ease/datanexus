import {
  LayersIcon,
  HardDriveIcon,
  ShieldCheckIcon,
  PlusIcon,
  FolderDownIcon,
  TagIcon,
} from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Label } from '@/components/ui/label'
import { Project, ProjectStatistics } from '@/api/projects'

interface ProjectOverviewTabProps {
  project: Project
  stats: ProjectStatistics | null
  jobCount: number
  assignmentCount: number
  onTabChange: (tab: string) => void
  onLaunchJobClick: () => void
  onBatchModalClick: () => void
}

export function ProjectOverviewTab({
  project,
  stats,
  jobCount,
  assignmentCount,
  onTabChange,
  onLaunchJobClick,
  onBatchModalClick,
}: ProjectOverviewTabProps) {
  const collectionPct = stats?.collection_progress_pct || 0
  const annotationPct = stats?.annotation_progress_pct || 0

  const getContractDetails = () => {
    const task = project.task_type.toUpperCase()
    if (task.includes('SEGMENTATION')) {
      return {
        output: 'Individual Instance Masks & Polygons',
        format: 'YOLO Polygons (.txt) & LabelMe (.json)',
        model: 'Meta SAM 3.1 Multiplex Mask Predictor',
      }
    }
    if (task.includes('CLASSIFICATION')) {
      return {
        output: 'Image-level Category Labels',
        format: 'Class Directories & JSONL Manifest',
        model: 'VLM Zero-shot Semantic Classifier',
      }
    }
    if (task.includes('OCR')) {
      return {
        output: 'Bounding Text Regions & Transcriptions',
        format: 'ICDAR Oriented Bounding Polygons',
        model: 'OCR Text Localization & Recognition',
      }
    }
    return {
      output: 'Standard Rectangular Bounding Boxes [x, y, w, h]',
      format: 'YOLO Detection (.txt) & Pascal VOC (.xml)',
      model: 'SAM 3.1 Open-Vocabulary Box Proposal',
    }
  }

  const contract = getContractDetails()

  return (
    <div className="space-y-6">
      {/* 4 High-Level Metric KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="p-4 space-y-1">
          <span className="text-xs text-muted-foreground font-medium">Collection Runs</span>
          <p className="text-2xl font-bold">{jobCount}</p>
          <p className="text-[11px] text-muted-foreground">{stats?.active_jobs || 0} currently active</p>
        </Card>

        <Card className="p-4 space-y-1">
          <span className="text-xs text-muted-foreground font-medium">Curated Images</span>
          <p className="text-2xl font-bold text-green-text">{stats?.total_curated || 0}</p>
          <div className="space-y-1 pt-1">
            <div className="flex justify-between text-[11px]">
              <span className="text-muted-foreground">Target Goal ({project.target_count})</span>
              <span className="font-semibold">{collectionPct}%</span>
            </div>
            <Progress value={collectionPct} className="h-1.5" />
          </div>
        </Card>

        <Card className="p-4 space-y-1">
          <span className="text-xs text-muted-foreground font-medium">Annotation Batches</span>
          <p className="text-2xl font-bold text-primary-text">{assignmentCount}</p>
          <p className="text-[11px] text-muted-foreground">{stats?.total_datasets || 0} datasets registered</p>
        </Card>

        <Card className="p-4 space-y-1">
          <span className="text-xs text-muted-foreground font-medium">Certified Labels</span>
          <p className="text-2xl font-bold text-primary">{stats?.items_approved || 0}</p>
          <div className="space-y-1 pt-1">
            <div className="flex justify-between text-[11px]">
              <span className="text-muted-foreground">Annotation Goal</span>
              <span className="font-semibold">{annotationPct}%</span>
            </div>
            <Progress value={annotationPct} className="h-1.5" />
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Task-Based Output Contract (Source of Truth) */}
        <Card className="border shadow-xs md:col-span-2">
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldCheckIcon className="size-4 text-primary" />
                <CardTitle className="text-sm font-semibold">Single Task-Based Output Contract</CardTitle>
              </div>
              <Badge variant="default" className="text-[10px]">{project.task_type.replace('_', ' ')}</Badge>
            </div>
            <CardDescription className="text-xs">
              The project's annotation task type strictly defines outputs throughout the entire collection, filtering, and export pipeline.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 pt-1">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div className="p-3 border rounded-lg bg-card">
                <span className="text-[11px] text-muted-foreground block">Required Final Output</span>
                <span className="font-bold text-foreground text-xs mt-1 block">{contract.output}</span>
              </div>
              <div className="p-3 border rounded-lg bg-card">
                <span className="text-[11px] text-muted-foreground block">Native Label Formats</span>
                <span className="font-bold text-foreground text-xs mt-1 block">{contract.format}</span>
              </div>
              <div className="p-3 border rounded-lg bg-card">
                <span className="text-[11px] text-muted-foreground block">Inference Engine</span>
                <span className="font-bold text-foreground text-xs mt-1 block">{contract.model}</span>
              </div>
            </div>

            {/* Label Taxonomy Preview */}
            <div className="space-y-2 pt-2 border-t">
              <div className="flex items-center justify-between">
                <Label className="text-xs font-medium">Target Label Taxonomy ({project.target_labels?.length || 0} classes)</Label>
                <Button variant="ghost" size="sm" onClick={() => onTabChange('settings')} className="text-xs h-6 px-1.5 text-primary">
                  Edit Taxonomy &rarr;
                </Button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(project.target_labels || []).map((lbl, idx) => (
                  <Badge key={idx} variant="secondary" className="gap-1 text-xs">
                    <TagIcon className="size-3" /> {lbl}
                  </Badge>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Storage Destination & Quick Actions */}
        <Card className="border shadow-xs md:col-span-1 space-y-4 p-5">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <HardDriveIcon className="size-4 text-primary" />
              <h4 className="font-semibold text-sm">Storage Destination</h4>
            </div>
            <p className="text-xs text-muted-foreground">
              Storage medium and target path for raw & curated images.
            </p>
          </div>

          <div className="p-3 rounded-lg border bg-muted/20 space-y-2 text-xs">
            <div className="flex justify-between items-center">
              <span className="text-muted-foreground">Destination:</span>
              <Badge variant="outline" className="font-semibold uppercase">{project.storage_destination || 'NAS'}</Badge>
            </div>
            <div className="space-y-1">
              <span className="text-muted-foreground block">Target Directory Path:</span>
              <span className="font-mono text-[11px] text-foreground font-semibold block break-all">
                {project.nas_path || 'Auto-Provisioned NAS Folder'}
              </span>
            </div>
          </div>

          <div className="space-y-2 pt-2 border-t">
            <Label className="text-xs font-medium block">Quick Actions</Label>
            <Button size="sm" onClick={onLaunchJobClick} className="w-full text-xs gap-1.5 justify-start">
              <PlusIcon className="size-3.5" /> Launch Collection Run
            </Button>
            <Button variant="outline" size="sm" onClick={onBatchModalClick} className="w-full text-xs gap-1.5 justify-start">
              <LayersIcon className="size-3.5" /> Dynamic Annotation Batching
            </Button>
            <Button variant="outline" size="sm" onClick={() => onTabChange('versions')} className="w-full text-xs gap-1.5 justify-start">
              <FolderDownIcon className="size-3.5" /> Freeze Version Snapshot
            </Button>
          </div>
        </Card>
      </div>
    </div>
  )
}
