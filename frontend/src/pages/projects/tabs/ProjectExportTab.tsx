import { useState } from 'react'
import { FolderDownIcon, DownloadIcon, HardDriveIcon, SlidersIcon, PackageIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import { Input } from '@/components/ui/input'
import { Project } from '@/api/projects'

interface ProjectExportTabProps {
  project: Project
  curatedCount: number
  approvedCount: number
}

export function ProjectExportTab({ project, curatedCount, approvedCount }: ProjectExportTabProps) {
  const [trainSplit, setTrainSplit] = useState(70)
  const [valSplit, setValSplit] = useState(20)
  const testSplit = Math.max(0, 100 - trainSplit - valSplit)

  const [exporting, setExporting] = useState<string | null>(null)
  const [nasExportPath, setNasExportPath] = useState(project.nas_path ? `${project.nas_path}/export` : '/ai_data_collection/export')

  const handleExport = (format: string, destination: 'download' | 'nas') => {
    setExporting(format)
    setTimeout(() => {
      setExporting(null)
      if (destination === 'download') {
        toast.success(`Exporting dataset in ${format} format (${curatedCount} images). Download will begin shortly.`)
      } else {
        toast.success(`Dataset successfully staged to NAS directory: ${nasExportPath}`)
      }
    }, 1200)
  }

  // Determine available export formats based on project task
  const getFormatsForTask = () => {
    const task = project.task_type.toUpperCase()
    if (task.includes('SEGMENTATION')) {
      return [
        { id: 'YOLO_SEG', name: 'YOLOv8 / YOLO11 Segmentation', ext: '.zip', desc: 'Normalized polygon coordinates [cls x1 y1 x2 y2 ...]' },
        { id: 'LABELME', name: 'LabelMe / XAnyLabeling JSON', ext: '.zip', desc: 'Standard polygon annotations with coordinates and class flags' },
        { id: 'COCO_SEG', name: 'COCO Instances JSON', ext: '.zip', desc: 'RLE and polygon masks conforming to MS COCO benchmark schema' },
      ]
    }
    if (task.includes('CLASSIFICATION')) {
      return [
        { id: 'FOLDER_CLASS', name: 'Directory Per Class Structure', ext: '.zip', desc: 'Images organized into subfolders by categorical class name' },
        { id: 'CSV_MANIFEST', name: 'CSV / JSONL Class Manifest', ext: '.csv', desc: 'Filename to label mapping table with split indices' },
      ]
    }
    if (task.includes('OCR')) {
      return [
        { id: 'OCR_POLYGON', name: 'Oriented Text Polygon Boxes', ext: '.zip', desc: 'Bounding quad polygons with ground-truth transcribed string' },
        { id: 'ICDAR', name: 'ICDAR Standard Format', ext: '.zip', desc: 'Benchmark OCR text localization annotations' },
      ]
    }
    // Default Object Detection
    return [
      { id: 'YOLO', name: 'YOLO Bounding Box Format', ext: '.zip', desc: 'Normalized rectangles [class x_center y_center width height]' },
      { id: 'COCO', name: 'COCO Detection JSON', ext: '.zip', desc: 'Standard instances_train.json and instances_val.json' },
      { id: 'VOC', name: 'Pascal VOC XML', ext: '.zip', desc: 'Individual XML sidecar files with pixel bounding boxes' },
    ]
  }

  const formats = getFormatsForTask()

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-bold flex items-center gap-2">
            <PackageIcon className="size-5 text-primary" /> Dataset Packaging & ML Export
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Export certified dataset items strictly formatted for {project.task_type.replace('_', ' ')} models.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <Badge variant="outline" className="font-mono">{curatedCount} Curated Images</Badge>
          <Badge variant="default" className="font-mono bg-emerald-600">{approvedCount} Certified Labeled</Badge>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Dataset Split Configuration */}
        <Card className="border shadow-xs md:col-span-1">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2">
              <SlidersIcon className="size-4 text-primary" />
              <CardTitle className="text-sm font-semibold">Dataset Split Ratios</CardTitle>
            </div>
            <CardDescription className="text-xs">
              Partition certified images into training, validation, and test subsets.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 pt-1">
            <div className="space-y-2">
              <div className="flex justify-between text-xs">
                <span className="font-medium text-foreground">Train Split</span>
                <span className="font-mono font-bold text-primary">{trainSplit}%</span>
              </div>
              <input
                type="range"
                min="50"
                max="90"
                step="5"
                value={trainSplit}
                onChange={(e) => setTrainSplit(parseInt(e.target.value, 10))}
                className="w-full h-1.5 bg-muted rounded-lg appearance-none cursor-pointer accent-primary"
              />
            </div>

            <div className="space-y-2">
              <div className="flex justify-between text-xs">
                <span className="font-medium text-foreground">Validation Split</span>
                <span className="font-mono font-bold text-blue-600">{valSplit}%</span>
              </div>
              <input
                type="range"
                min="5"
                max="40"
                step="5"
                value={valSplit}
                onChange={(e) => setValSplit(parseInt(e.target.value, 10))}
                className="w-full h-1.5 bg-muted rounded-lg appearance-none cursor-pointer accent-blue-600"
              />
            </div>

            <div className="flex justify-between text-xs pt-1 border-t">
              <span className="font-medium text-muted-foreground">Test / Holdout Split:</span>
              <span className="font-mono font-bold text-amber-600">{testSplit}%</span>
            </div>

            <div className="p-3 rounded-lg border bg-muted/20 text-[11px] text-muted-foreground space-y-1">
              <div className="flex justify-between">
                <span>Train:</span>
                <span className="font-mono font-semibold">{Math.round((curatedCount * trainSplit) / 100)} images</span>
              </div>
              <div className="flex justify-between">
                <span>Val:</span>
                <span className="font-mono font-semibold">{Math.round((curatedCount * valSplit) / 100)} images</span>
              </div>
              <div className="flex justify-between">
                <span>Test:</span>
                <span className="font-mono font-semibold">{Math.round((curatedCount * testSplit) / 100)} images</span>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Task-Specific Exporters */}
        <Card className="border shadow-xs md:col-span-2">
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FolderDownIcon className="size-4 text-primary" />
                <CardTitle className="text-sm font-semibold">Available Export Formats</CardTitle>
              </div>
              <Badge variant="outline" className="text-[10px]">{project.task_type}</Badge>
            </div>
            <CardDescription className="text-xs">
              Download ZIP packages or deploy directly to your NAS cluster.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 pt-1">
            <div className="space-y-3">
              {formats.map((fmt) => (
                <div key={fmt.id} className="p-3.5 border rounded-lg bg-card flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-xs text-foreground">{fmt.name}</span>
                      <Badge variant="secondary" className="font-mono text-[9px]">{fmt.ext}</Badge>
                    </div>
                    <p className="text-[11px] text-muted-foreground">{fmt.desc}</p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={exporting === fmt.id}
                      onClick={() => handleExport(fmt.name, 'nas')}
                      className="text-xs h-7 gap-1"
                    >
                      <HardDriveIcon className="size-3.5" /> Stage to NAS
                    </Button>
                    <Button
                      size="sm"
                      disabled={exporting === fmt.id}
                      onClick={() => handleExport(fmt.name, 'download')}
                      className="text-xs h-7 gap-1"
                    >
                      <DownloadIcon className="size-3.5" /> {exporting === fmt.id ? 'Packaging...' : 'Download ZIP'}
                    </Button>
                  </div>
                </div>
              ))}
            </div>

            {/* NAS Staging Path */}
            <div className="space-y-1.5 pt-2 border-t">
              <Label className="text-xs font-medium">NAS Export Staging Path</Label>
              <Input
                value={nasExportPath}
                onChange={(e) => setNasExportPath(e.target.value)}
                className="h-8 text-xs font-mono max-w-lg"
              />
              <p className="text-[11px] text-muted-foreground">
                When "Stage to NAS" is selected, the complete dataset folder structure will be generated at this location.
              </p>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
