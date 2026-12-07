import { useState } from 'react'
import { ChevronRightIcon } from 'lucide-react'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'

export interface SourceAdvancedConfig {
  roboflow?: { max_projects?: number; format?: string; projects?: string[] }
  kaggle?: { max_datasets?: number; dataset_slugs?: string[] }
  youtube?: { max_videos?: number; frame_mode?: string; frames_per_video?: number; fps?: number; creative_commons_only?: boolean; video_urls?: string[] }
  web?: { max_results?: number; safesearch?: string }
  coco?: { max_images?: number; categories?: string[] }
  open_images?: { max_samples?: number; classes?: string[] }
  pascal_voc?: { max_images?: number; categories?: string[] }
  visual_genome?: { max_images?: number; categories?: string[] }
  davis?: { max_images?: number; sequences?: string[] }
  sun_rgbd?: { max_images?: number; categories?: string[] }
  nuscenes?: { max_samples?: number; categories?: string[] }
  kitti?: { max_images?: number; categories?: string[] }
  general?: { min_width?: number; min_height?: number; relevance_threshold?: number; dedup_hamming_threshold?: number; dedup_cosine_threshold?: number }
}

interface ProjectSourcesAdvancedSectionProps {
  activeSources: string[]
  config: SourceAdvancedConfig
  onChange: (cfg: SourceAdvancedConfig) => void
  defaultOpen?: boolean
}

export function ProjectSourcesAdvancedSection({
  activeSources,
  config,
  onChange,
  defaultOpen = false,
}: ProjectSourcesAdvancedSectionProps) {
  const [open, setOpen] = useState(defaultOpen)

  const updateSource = (src: keyof SourceAdvancedConfig, key: string, value: any) => {
    const prevSrc = config[src] || {}
    onChange({
      ...config,
      [src]: {
        ...prevSrc,
        [key]: value,
      },
    })
  }

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="border rounded-xl p-3 bg-muted/10">
      <CollapsibleTrigger className="flex items-center justify-between w-full text-xs font-semibold text-foreground hover:text-primary transition-colors">
        <span className="flex items-center gap-1.5">
          <ChevronRightIcon className={cn('size-4 transition-transform text-muted-foreground', open && 'rotate-90')} />
          <span>Advanced Source & Extraction Options</span>
        </span>
        <span className="text-[11px] text-muted-foreground font-normal">
          {open ? 'Hide source configurations' : 'Configure limits, categories & frame rates'}
        </span>
      </CollapsibleTrigger>

      <CollapsibleContent className="flex flex-col gap-3 pt-3">
        {/* Roboflow */}
        {activeSources.includes('roboflow') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">Roboflow</CardTitle>
            </CardHeader>
            <CardContent className="p-0 space-y-2 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label className="text-[11px]">Max projects to search</Label>
                  <Input
                    type="number"
                    min={1}
                    placeholder="5"
                    value={config.roboflow?.max_projects ?? ''}
                    onChange={(e) => updateSource('roboflow', 'max_projects', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <Label className="text-[11px]">Export format</Label>
                  <Select
                    value={config.roboflow?.format || 'yolov11'}
                    onValueChange={(val) => updateSource('roboflow', 'format', val)}
                  >
                    <SelectTrigger className="h-8 text-xs font-mono">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="yolov11">YOLOv11</SelectItem>
                      <SelectItem value="yolov8">YOLOv8</SelectItem>
                      <SelectItem value="coco">COCO</SelectItem>
                      <SelectItem value="pascal-voc">Pascal VOC</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Kaggle */}
        {activeSources.includes('kaggle') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">Kaggle</CardTitle>
            </CardHeader>
            <CardContent className="p-0 space-y-2 text-xs">
              <div className="space-y-1">
                <Label className="text-[11px]">Max datasets to search</Label>
                <Input
                  type="number"
                  min={1}
                  placeholder="5"
                  value={config.kaggle?.max_datasets ?? ''}
                  onChange={(e) => updateSource('kaggle', 'max_datasets', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                  className="h-8 text-xs font-mono max-w-44"
                />
              </div>
            </CardContent>
          </Card>
        )}

        {/* YouTube */}
        {activeSources.includes('youtube') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">YouTube Video Frames</CardTitle>
            </CardHeader>
            <CardContent className="p-0 space-y-2 text-xs">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div className="space-y-1">
                  <Label className="text-[11px]">Max videos</Label>
                  <Input
                    type="number"
                    min={1}
                    placeholder="5"
                    value={config.youtube?.max_videos ?? ''}
                    onChange={(e) => updateSource('youtube', 'max_videos', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <Label className="text-[11px]">Frame mode</Label>
                  <Select
                    value={config.youtube?.frame_mode || 'fixed'}
                    onValueChange={(val) => updateSource('youtube', 'frame_mode', val)}
                  >
                    <SelectTrigger className="h-8 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="fixed">Fixed interval</SelectItem>
                      <SelectItem value="scene">Scene change</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label className="text-[11px]">Frames per video</Label>
                  <Input
                    type="number"
                    min={1}
                    placeholder="No limit"
                    value={config.youtube?.frames_per_video ?? ''}
                    onChange={(e) => updateSource('youtube', 'frames_per_video', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <Label className="text-[11px]">FPS (Frames/sec)</Label>
                  <Input
                    type="number"
                    min={1}
                    max={30}
                    placeholder="1"
                    value={config.youtube?.fps ?? ''}
                    onChange={(e) => updateSource('youtube', 'fps', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Web Image Search */}
        {activeSources.includes('web') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">Web Image Search</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label className="text-[11px]">Max results</Label>
                  <Input
                    type="number"
                    min={1}
                    placeholder="200"
                    value={config.web?.max_results ?? ''}
                    onChange={(e) => updateSource('web', 'max_results', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                    className="h-8 text-xs font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <Label className="text-[11px]">Safesearch</Label>
                  <Select
                    value={config.web?.safesearch || 'moderate'}
                    onValueChange={(val) => updateSource('web', 'safesearch', val)}
                  >
                    <SelectTrigger className="h-8 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="strict">Strict</SelectItem>
                      <SelectItem value="moderate">Moderate</SelectItem>
                      <SelectItem value="off">Off</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        {/* COCO */}
        {activeSources.includes('coco') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">COCO Dataset</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max images to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.coco?.max_images ?? ''}
                onChange={(e) => updateSource('coco', 'max_images', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* Open Images */}
        {activeSources.includes('open_images') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">Open Images V7</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max samples to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.open_images?.max_samples ?? ''}
                onChange={(e) => updateSource('open_images', 'max_samples', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* Pascal VOC */}
        {activeSources.includes('pascal_voc') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">Pascal VOC</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max images to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.pascal_voc?.max_images ?? ''}
                onChange={(e) => updateSource('pascal_voc', 'max_images', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* Visual Genome */}
        {activeSources.includes('visual_genome') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">Visual Genome</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max images to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.visual_genome?.max_images ?? ''}
                onChange={(e) => updateSource('visual_genome', 'max_images', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* DAVIS */}
        {activeSources.includes('davis') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">DAVIS 2017</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max frames to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.davis?.max_images ?? ''}
                onChange={(e) => updateSource('davis', 'max_images', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* SUN RGB-D */}
        {activeSources.includes('sun_rgbd') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">SUN RGB-D</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max images to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.sun_rgbd?.max_images ?? ''}
                onChange={(e) => updateSource('sun_rgbd', 'max_images', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* nuScenes */}
        {activeSources.includes('nuscenes') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">nuScenes</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max samples to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.nuscenes?.max_samples ?? ''}
                onChange={(e) => updateSource('nuscenes', 'max_samples', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* KITTI */}
        {activeSources.includes('kitti') && (
          <Card className="p-3 bg-background border">
            <CardHeader className="p-0 pb-2">
              <CardTitle className="text-xs font-semibold">KITTI Vision</CardTitle>
            </CardHeader>
            <CardContent className="p-0 text-xs space-y-1">
              <Label className="text-[11px]">Max images to search</Label>
              <Input
                type="number"
                min={1}
                placeholder="200"
                value={config.kitti?.max_images ?? ''}
                onChange={(e) => updateSource('kitti', 'max_images', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                className="h-8 text-xs font-mono max-w-44"
              />
            </CardContent>
          </Card>
        )}

        {/* General Options */}
        <Card className="p-3 bg-background border">
          <CardHeader className="p-0 pb-2">
            <CardTitle className="text-xs font-semibold">General Extraction & Deduplication</CardTitle>
          </CardHeader>
          <CardContent className="p-0 space-y-2 text-xs">
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              <div className="space-y-1">
                <Label className="text-[11px]">Min width (px)</Label>
                <Input
                  type="number"
                  min={1}
                  placeholder="Default"
                  value={config.general?.min_width ?? ''}
                  onChange={(e) => updateSource('general', 'min_width', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                  className="h-8 text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <Label className="text-[11px]">Min height (px)</Label>
                <Input
                  type="number"
                  min={1}
                  placeholder="Default"
                  value={config.general?.min_height ?? ''}
                  onChange={(e) => updateSource('general', 'min_height', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                  className="h-8 text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <Label className="text-[11px]">
                  Relevance thresh{' '}
                  {config.general?.relevance_threshold !== undefined
                    ? `(${Math.round((config.general.relevance_threshold > 1 ? config.general.relevance_threshold / 100 : config.general.relevance_threshold) * 100)}%)`
                    : '(0–1)'}
                </Label>
                <Input
                  type="number"
                  min={0}
                  max={1}
                  step={0.01}
                  placeholder="0.40"
                  value={config.general?.relevance_threshold ?? ''}
                  onChange={(e) => updateSource('general', 'relevance_threshold', e.target.value ? parseFloat(e.target.value) : undefined)}
                  className="h-8 text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <Label className="text-[11px]">Dedup hash</Label>
                <Input
                  type="number"
                  min={0}
                  placeholder="5"
                  value={config.general?.dedup_hamming_threshold ?? ''}
                  onChange={(e) => updateSource('general', 'dedup_hamming_threshold', e.target.value ? parseInt(e.target.value, 10) : undefined)}
                  className="h-8 text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <Label className="text-[11px]">Dedup vector</Label>
                <Input
                  type="number"
                  min={0}
                  max={1}
                  step={0.01}
                  placeholder="0.97"
                  value={config.general?.dedup_cosine_threshold ?? ''}
                  onChange={(e) => updateSource('general', 'dedup_cosine_threshold', e.target.value ? parseFloat(e.target.value) : undefined)}
                  className="h-8 text-xs font-mono"
                />
              </div>
            </div>
            <p className="text-[11px] text-muted-foreground pt-1">
              Perceptual hash and vector cosine similarity ensure deduplication across all incoming sources.
            </p>
          </CardContent>
        </Card>
      </CollapsibleContent>
    </Collapsible>
  )
}
