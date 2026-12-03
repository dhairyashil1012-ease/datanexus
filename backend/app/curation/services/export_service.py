"""ExportService — packages a job's accepted assets into a downloadable zip,
optionally converting annotations to a consistent YOLO or COCO format across
sources whose annotations arrived in different formats.
"""

import dataclasses
import json
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.curation.domain.enums import AnnotationFormat, ExportFormat
from app.curation.services.format_conversion import (
    ClassRegistry,
    boxes_to_coco_annotations,
    boxes_to_yolo_lines,
    parse_coco_boxes_for_image,
    parse_voc_xml,
    parse_yolo_txt,
)
from app.curation.storage import asset_files
from app.utils.xanylabeling_validator import (
    inspect_image_file,
    normalize_xanylabeling_payload,
    validate_batch,
)


@dataclass
class ExportAssetView:
    """Plain, session-independent snapshot of the Asset fields export needs.

    Built from the ORM row while its session is still open (see
    app/tasks/export_tasks.py) so the export build — which can run for a
    while over many assets — never touches a detached SQLAlchemy instance.
    """

    id: str
    source_type: str
    source_url: str | None
    dataset_identifier: str | None
    license: str | None
    nas_path: str | None
    annotation_format: str
    annotation_nas_path: str | None
    width: int | None
    height: int | None
    classes: list = field(default_factory=list)
    asset_metadata: dict = field(default_factory=dict)


def _localize(asset: ExportAssetView) -> ExportAssetView:
    """For an asset whose files live on the UI-connected NAS, fetch them into the
    local cache and return a view pointing at the local copies, so the builders
    below (which read paths from disk) work unchanged. Local assets are returned
    as-is — the same object, so nothing changes when no NAS is involved."""
    if not (asset_files.is_remote(asset.nas_path) or asset_files.is_remote(asset.annotation_nas_path)):
        return asset
    changes: dict = {}
    for attr in ("nas_path", "annotation_nas_path"):
        value = getattr(asset, attr)
        if asset_files.is_remote(value):
            try:
                changes[attr] = str(asset_files.materialize(value))
            except FileNotFoundError:
                changes[attr] = None  # gone from the NAS: skipped like a missing local file
    return dataclasses.replace(asset, **changes)


class ExportService:
    def build(
        self,
        assets: list[ExportAssetView],
        export_format: ExportFormat,
        staging_dir: Path,
        zip_path: Path,
        on_progress: Callable[[int], None] | None = None,
    ) -> int:
        """Writes the export to zip_path. Returns the number of assets included."""
        staging_dir.mkdir(parents=True, exist_ok=True)
        images_dir = staging_dir / "images"
        images_dir.mkdir(exist_ok=True)

        if export_format in (ExportFormat.RAW, "raw"):
            count = self._build_raw(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.YOLO, "yolo"):
            count = self._build_yolo(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.COCO, "coco"):
            count = self._build_coco(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.VOC, "voc"):
            count = self._build_voc(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.COCO_SEG, "coco_seg"):
            count = self._build_coco_seg(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.YOLO_SEG, "yolo_seg"):
            count = self._build_yolo_seg(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.SEMANTIC_MASK, "semantic_mask"):
            count = self._build_semantic_mask(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.CLASSIFICATION, "classification"):
            count = self._build_classification(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.OCR, "ocr"):
            count = self._build_ocr(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.KEYPOINT, "keypoint"):
            count = self._build_keypoint(assets, staging_dir, images_dir, on_progress)
        elif export_format in (ExportFormat.LABELME, "labelme"):
            count = self._build_labelme(assets, staging_dir, images_dir, on_progress)
        elif str(export_format).lower() in ("xanylabeling", "xanylabeling_verification", "verification"):
            count = self._build_xanylabeling_verification(assets, staging_dir, on_progress)
        else:
            raise ValueError(f"Unknown export format: {export_format}")

        self._zip_dir(staging_dir, zip_path)
        shutil.rmtree(staging_dir, ignore_errors=True)
        return count

    # -- raw: images + original annotations, untouched --------------------------

    def _build_raw(self, assets, staging_dir, images_dir, on_progress) -> int:
        annotations_dir = staging_dir / "annotations"
        annotations_dir.mkdir(exist_ok=True)
        manifest = []

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)

            ann_dest_name = None
            if asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                ann_src = Path(asset.annotation_nas_path)
                ann_dest_name = f"{Path(asset.nas_path).stem}{ann_src.suffix}"
                shutil.copy2(ann_src, annotations_dir / ann_dest_name)

            manifest.append(
                {
                    "asset_id": str(asset.id),
                    "source_type": asset.source_type,
                    "source_url": asset.source_url,
                    "dataset_identifier": asset.dataset_identifier,
                    "license": asset.license,
                    "image_file": dest_img.name,
                    "annotation_file": ann_dest_name,
                    "annotation_format": asset.annotation_format,
                    "width": asset.width,
                    "height": asset.height,
                }
            )
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return len(manifest)

    # -- yolo: convert VOC/COCO annotations to YOLO txt, pass through existing --

    def _build_yolo(self, assets, staging_dir, images_dir, on_progress) -> int:
        labels_dir = staging_dir / "labels"
        labels_dir.mkdir(exist_ok=True)
        registry = ClassRegistry()
        coco_cache: dict[str, dict] = {}
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            lines: list[str] = []
            fmt = AnnotationFormat(asset.annotation_format)
            if fmt == AnnotationFormat.YOLO_TXT and asset.annotation_nas_path:
                # Already YOLO — pass through verbatim (class IDs are file-local
                # to its original data.yaml, which we don't have here, so we
                # keep the original numeric IDs rather than remapping them).
                ann_path = Path(asset.annotation_nas_path)
                if ann_path.exists():
                    lines = ann_path.read_text().strip().splitlines()
            elif fmt == AnnotationFormat.VOC_XML and asset.annotation_nas_path:
                width, height, boxes = parse_voc_xml(Path(asset.annotation_nas_path))
                lines = boxes_to_yolo_lines(boxes, width or asset.width or 0, height or asset.height or 0, registry)
            elif fmt == AnnotationFormat.COCO_JSON and asset.annotation_nas_path:
                coco_path = str(asset.annotation_nas_path)
                if coco_path not in coco_cache:
                    coco_cache[coco_path] = json.loads(Path(coco_path).read_text())
                coco_image_id = asset.asset_metadata.get("coco_image_id")
                if coco_image_id is not None:
                    width, height, boxes = parse_coco_boxes_for_image(coco_cache[coco_path], coco_image_id)
                    lines = boxes_to_yolo_lines(boxes, width, height, registry)

            (labels_dir / f"{stem}.txt").write_text("\n".join(lines))
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        return included

    # -- coco: merge every asset's annotation into one instances.json -----------

    def _build_coco(self, assets, staging_dir, images_dir, on_progress) -> int:
        registry = ClassRegistry()
        coco_cache: dict[str, dict] = {}
        images: list[dict] = []
        annotations: list[dict] = []
        next_ann_id = 1
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)

            image_id = i + 1
            width, height = asset.width or 0, asset.height or 0
            images.append({"id": image_id, "file_name": dest_img.name, "width": width, "height": height})

            boxes = []
            fmt = AnnotationFormat(asset.annotation_format)
            if fmt == AnnotationFormat.VOC_XML and asset.annotation_nas_path:
                w, h, boxes = parse_voc_xml(Path(asset.annotation_nas_path))
                width, height = w or width, h or height
            elif fmt == AnnotationFormat.YOLO_TXT and asset.annotation_nas_path:
                class_names = asset.classes or []
                boxes = parse_yolo_txt(Path(asset.annotation_nas_path), width, height, class_names)
            elif fmt == AnnotationFormat.COCO_JSON and asset.annotation_nas_path:
                coco_path = str(asset.annotation_nas_path)
                if coco_path not in coco_cache:
                    coco_cache[coco_path] = json.loads(Path(coco_path).read_text())
                coco_image_id = asset.asset_metadata.get("coco_image_id")
                if coco_image_id is not None:
                    w, h, boxes = parse_coco_boxes_for_image(coco_cache[coco_path], coco_image_id)
                    width, height = w or width, h or height

            new_anns, next_ann_id = boxes_to_coco_annotations(boxes, image_id, next_ann_id, registry)
            annotations.extend(new_anns)
            included += 1
            if on_progress:
                on_progress(i + 1)

        coco_output = {
            "images": images,
            "annotations": annotations,
            "categories": [{"id": idx, "name": name} for idx, name in enumerate(registry.names)],
        }
        (staging_dir / "instances.json").write_text(json.dumps(coco_output, indent=2))
        return included

    # -- voc: Pascal VOC XML format --------------------------------------------

    def _build_voc(self, assets, staging_dir, images_dir, on_progress) -> int:
        annos_dir = staging_dir / "Annotations"
        annos_dir.mkdir(exist_ok=True)
        registry = ClassRegistry()
        coco_cache: dict[str, dict] = {}
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            width, height = asset.width or 640, asset.height or 480
            boxes = []
            fmt = AnnotationFormat(asset.annotation_format) if asset.annotation_format else AnnotationFormat.RAW
            if fmt == AnnotationFormat.VOC_XML and asset.annotation_nas_path:
                w, h, boxes = parse_voc_xml(Path(asset.annotation_nas_path))
                width, height = w or width, h or height
            elif fmt == AnnotationFormat.YOLO_TXT and asset.annotation_nas_path:
                class_names = asset.classes or []
                boxes = parse_yolo_txt(Path(asset.annotation_nas_path), width, height, class_names)
            elif fmt == AnnotationFormat.COCO_JSON and asset.annotation_nas_path:
                coco_path = str(asset.annotation_nas_path)
                if coco_path not in coco_cache:
                    coco_cache[coco_path] = json.loads(Path(coco_path).read_text())
                coco_image_id = asset.asset_metadata.get("coco_image_id")
                if coco_image_id is not None:
                    w, h, boxes = parse_coco_boxes_for_image(coco_cache[coco_path], coco_image_id)
                    width, height = w or width, h or height
            elif asset.annotation_nas_path and Path(asset.annotation_nas_path).suffix.lower() == ".json":
                try:
                    js = json.loads(Path(asset.annotation_nas_path).read_text())
                    width = js.get("imageWidth") or width
                    height = js.get("imageHeight") or height
                    for s in js.get("shapes", []):
                        lbl = s.get("label", "object")
                        pts = s.get("points", [])
                        if len(pts) >= 2:
                            xs = [p[0] for p in pts]
                            ys = [p[1] for p in pts]
                            boxes.append(BBox(class_name=lbl, xmin=min(xs), ymin=min(ys), xmax=max(xs), ymax=max(ys)))
                except Exception:
                    pass

            xml_lines = [
                "<annotation>",
                f"  <folder>images</folder>",
                f"  <filename>{dest_img.name}</filename>",
                f"  <size>",
                f"    <width>{width}</width>",
                f"    <height>{height}</height>",
                f"    <depth>3</depth>",
                f"  </size>",
                f"  <segmented>0</segmented>",
            ]
            for b in boxes:
                registry.id_for(b.class_name)
                xml_lines.extend([
                    "  <object>",
                    f"    <name>{b.class_name}</name>",
                    "    <pose>Unspecified</pose>",
                    "    <truncated>0</truncated>",
                    "    <difficult>0</difficult>",
                    "    <bndbox>",
                    f"      <xmin>{int(round(b.xmin))}</xmin>",
                    f"      <ymin>{int(round(b.ymin))}</ymin>",
                    f"      <xmax>{int(round(b.xmax))}</xmax>",
                    f"      <ymax>{int(round(b.ymax))}</ymax>",
                    "    </bndbox>",
                    "  </object>",
                ])
            xml_lines.append("</annotation>")
            (annos_dir / f"{stem}.xml").write_text("\n".join(xml_lines))
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        return included

    # -- coco_seg: COCO Instance Segmentation -----------------------------------

    def _build_coco_seg(self, assets, staging_dir, images_dir, on_progress) -> int:
        registry = ClassRegistry()
        images: list[dict] = []
        annotations: list[dict] = []
        next_ann_id = 1
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)

            image_id = i + 1
            width, height = asset.width or 640, asset.height or 480
            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None

            if ann_path and ann_path.exists() and ann_path.suffix.lower() == ".json":
                try:
                    js = json.loads(ann_path.read_text())
                    width = js.get("imageWidth") or width
                    height = js.get("imageHeight") or height
                    for s in js.get("shapes", []):
                        lbl = s.get("label", "object")
                        cat_id = registry.id_for(lbl)
                        pts = s.get("points", [])
                        if len(pts) >= 3:
                            flat_poly = [coord for pt in pts for coord in pt]
                            xs = [pt[0] for pt in pts]
                            ys = [pt[1] for pt in pts]
                            xmin, xmax = min(xs), max(xs)
                            ymin, ymax = min(ys), max(ys)
                            w, h = max(0, xmax - xmin), max(0, ymax - ymin)
                            annotations.append({
                                "id": next_ann_id,
                                "image_id": image_id,
                                "category_id": cat_id,
                                "segmentation": [flat_poly],
                                "area": w * h,
                                "bbox": [xmin, ymin, w, h],
                                "iscrowd": 0,
                            })
                            next_ann_id += 1
                except Exception:
                    pass

            images.append({"id": image_id, "file_name": dest_img.name, "width": width, "height": height})
            included += 1
            if on_progress:
                on_progress(i + 1)

        coco_output = {
            "images": images,
            "annotations": annotations,
            "categories": [{"id": idx, "name": name} for idx, name in enumerate(registry.names)],
        }
        (staging_dir / "instances_seg.json").write_text(json.dumps(coco_output, indent=2))
        return included

    # -- yolo_seg: YOLOv8 / YOLO11 Segmentation format --------------------------

    def _build_yolo_seg(self, assets, staging_dir, images_dir, on_progress) -> int:
        labels_dir = staging_dir / "labels"
        labels_dir.mkdir(exist_ok=True)
        registry = ClassRegistry()
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            width, height = asset.width or 640, asset.height or 480
            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
            lines = []

            if ann_path and ann_path.exists():
                if ann_path.suffix.lower() == ".txt":
                    lines = ann_path.read_text().strip().splitlines()
                elif ann_path.suffix.lower() == ".json":
                    try:
                        js = json.loads(ann_path.read_text())
                        width = js.get("imageWidth") or width
                        height = js.get("imageHeight") or height
                        for s in js.get("shapes", []):
                            lbl = s.get("label", "object")
                            cat_id = registry.id_for(lbl)
                            pts = s.get("points", [])
                            if len(pts) >= 3 and width > 0 and height > 0:
                                norm_coords = [f"{pt[0] / width:.6f} {pt[1] / height:.6f}" for pt in pts]
                                lines.append(f"{cat_id} " + " ".join(norm_coords))
                    except Exception:
                        pass

            (labels_dir / f"{stem}.txt").write_text("\n".join(lines))
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        return included

    # -- semantic_mask: Pixel mask PNG + class mapping --------------------------

    def _build_semantic_mask(self, assets, staging_dir, images_dir, on_progress) -> int:
        masks_dir = staging_dir / "masks"
        masks_dir.mkdir(exist_ok=True)
        registry = ClassRegistry()
        registry.id_for("background")  # 0 is always background
        manifest = []
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            width, height = asset.width or 640, asset.height or 480
            mask_dest = masks_dir / f"{stem}.png"

            # Check if mask file already exists in asset's directory or sidecar
            source_mask = None
            if asset.nas_path:
                cand = Path(asset.nas_path).parent.parent / "masks" / f"{stem}.png"
                if cand.exists():
                    source_mask = cand
                else:
                    cand2 = Path(asset.nas_path).with_suffix(".png")
                    if cand2.exists():
                        source_mask = cand2

            if source_mask and source_mask.exists():
                shutil.copy2(source_mask, mask_dest)
            else:
                # Rasterize from annotation json shapes or mask_base64
                import numpy as np
                from PIL import Image
                import cv2
                mask_arr = np.zeros((height, width), dtype=np.uint8)
                ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
                if ann_path and ann_path.exists() and ann_path.suffix.lower() == ".json":
                    try:
                        js = json.loads(ann_path.read_text())
                        width = js.get("imageWidth") or width
                        height = js.get("imageHeight") or height
                        if js.get("mask_base64"):
                            import base64
                            b = base64.b64decode(js["mask_base64"])
                            mask_dest.write_bytes(b)
                        else:
                            for s in js.get("shapes", []):
                                lbl = s.get("label", "region")
                                cat_id = registry.id_for(lbl)
                                pts = s.get("points", [])
                                if len(pts) >= 3:
                                    pts_np = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
                                    cv2.fillPoly(mask_arr, [pts_np], color=cat_id)
                            Image.fromarray(mask_arr, mode="L").save(mask_dest)
                    except Exception:
                        Image.fromarray(mask_arr, mode="L").save(mask_dest)
                else:
                    Image.fromarray(mask_arr, mode="L").save(mask_dest)

            manifest.append({
                "image_file": dest_img.name,
                "mask_file": mask_dest.name,
                "width": width,
                "height": height,
            })
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        (staging_dir / "class_mapping.json").write_text(json.dumps({idx: name for idx, name in enumerate(registry.names)}, indent=2))
        (staging_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return included

    # -- classification: Folder-per-class + CSV manifest -----------------------

    def _build_classification(self, assets, staging_dir, images_dir, on_progress) -> int:
        import csv
        csv_path = staging_dir / "manifest.csv"
        jsonl_path = staging_dir / "manifest.jsonl"
        rows = []
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue

            label = (asset.classes[0] if asset.classes else None) or "unlabeled"
            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
            if ann_path and ann_path.exists() and ann_path.suffix.lower() == ".json":
                try:
                    js = json.loads(ann_path.read_text())
                    flags = js.get("flags", {})
                    for k, v in flags.items():
                        if v is True and k != "task_type":
                            label = k
                            break
                    if label == "unlabeled":
                        for s in js.get("shapes", []):
                            if s.get("label"):
                                label = s["label"]
                                break
                except Exception:
                    pass

            class_folder = staging_dir / label
            class_folder.mkdir(exist_ok=True)
            dest_img = class_folder / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)

            # Also keep copy in images_dir
            shutil.copy2(asset.nas_path, images_dir / dest_img.name)

            rows.append({
                "filename": dest_img.name,
                "class_name": label,
                "width": asset.width or 0,
                "height": asset.height or 0,
            })
            included += 1
            if on_progress:
                on_progress(i + 1)

        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["filename", "class_name", "width", "height"])
            writer.writeheader()
            writer.writerows(rows)

        with open(jsonl_path, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

        return included

    # -- ocr: Text regions and transcriptions ----------------------------------

    def _build_ocr(self, assets, staging_dir, images_dir, on_progress) -> int:
        labels_dir = staging_dir / "labels"
        labels_dir.mkdir(exist_ok=True)
        transcriptions = {}
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
            items = []
            icdar_lines = []

            if ann_path and ann_path.exists() and ann_path.suffix.lower() == ".json":
                try:
                    js = json.loads(ann_path.read_text())
                    for s in js.get("shapes", []):
                        text = s.get("description") or s.get("flags", {}).get("text") or s.get("text") or s.get("label") or ""
                        pts = s.get("points", [])
                        items.append({"text": text, "points": pts})
                        if len(pts) >= 4:
                            flat = [f"{round(float(coord))}" for pt in pts[:4] for coord in pt]
                            icdar_lines.append(",".join(flat) + f",{text}")
                        elif len(pts) >= 2:
                            x0, y0 = pts[0]
                            x1, y1 = pts[1]
                            icdar_lines.append(f"{int(round(x0))},{int(round(y0))},{int(round(x1))},{int(round(y0))},{int(round(x1))},{int(round(y1))},{int(round(x0))},{int(round(y1))},{text}")
                except Exception:
                    pass

            transcriptions[dest_img.name] = items
            (labels_dir / f"{stem}.txt").write_text("\n".join(icdar_lines))
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "transcriptions.json").write_text(json.dumps(transcriptions, indent=2))
        return included

    # -- keypoint: COCO Keypoints format ---------------------------------------

    def _build_keypoint(self, assets, staging_dir, images_dir, on_progress) -> int:
        images: list[dict] = []
        annotations: list[dict] = []
        keypoint_names = ["point_1", "point_2", "point_3", "point_4", "point_5"]
        next_ann_id = 1
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)

            image_id = i + 1
            width, height = asset.width or 640, asset.height or 480
            images.append({"id": image_id, "file_name": dest_img.name, "width": width, "height": height})

            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
            kp_list = []
            if ann_path and ann_path.exists() and ann_path.suffix.lower() == ".json":
                try:
                    js = json.loads(ann_path.read_text())
                    width = js.get("imageWidth") or width
                    height = js.get("imageHeight") or height
                    for s in js.get("shapes", []):
                        lbl = s.get("label", "keypoint")
                        if lbl not in keypoint_names:
                            keypoint_names.append(lbl)
                        pts = s.get("points", [])
                        if pts:
                            x, y = pts[0][0], pts[0][1]
                            v = s.get("flags", {}).get("visibility", 2)
                            kp_list.extend([x, y, v])
                except Exception:
                    pass

            if kp_list:
                annotations.append({
                    "id": next_ann_id,
                    "image_id": image_id,
                    "category_id": 1,
                    "keypoints": kp_list,
                    "num_keypoints": len(kp_list) // 3,
                    "bbox": [0, 0, width, height],
                    "area": width * height,
                    "iscrowd": 0,
                })
                next_ann_id += 1

            included += 1
            if on_progress:
                on_progress(i + 1)

        coco_kp = {
            "images": images,
            "annotations": annotations,
            "categories": [{
                "id": 1,
                "name": "pose",
                "keypoints": keypoint_names,
                "skeleton": [],
            }],
        }
        (staging_dir / "person_keypoints.json").write_text(json.dumps(coco_kp, indent=2))
        return included

    @staticmethod
    def _write_valid_labelme_json(
        ann_path: Path | None,
        out_json_path: Path,
        dest_img_name: str,
        width: int,
        height: int,
        dest_img_path: Path | None = None,
        relative_image_path: str | None = None,
    ) -> None:
        """Write a valid X-AnyLabeling / LabelMe JSON sidecar, normalizing imagePath and schema."""
        payload: dict | None = None
        if ann_path and ann_path.exists():
            try:
                loaded = json.loads(ann_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    payload = loaded
            except Exception:
                payload = None

        actual_w, actual_h = int(width or 640), int(height or 480)
        if dest_img_path is not None:
            iw, ih, ierr = inspect_image_file(dest_img_path)
            if not ierr and iw and ih:
                actual_w, actual_h = iw, ih
        elif payload:
            actual_w = int(width or payload.get("imageWidth") or 640)
            actual_h = int(height or payload.get("imageHeight") or 480)

        rel_img = relative_image_path if relative_image_path is not None else str(dest_img_name)
        normalized = normalize_xanylabeling_payload(
            payload,
            relative_image_path=rel_img,
            width=actual_w,
            height=actual_h,
        )
        out_json_path.write_text(json.dumps(normalized, indent=2, allow_nan=False), encoding="utf-8")

    # -- labelme: Raw LabelMe / XAnyLabeling JSONs ------------------------------

    def _build_labelme(self, assets, staging_dir, images_dir, on_progress) -> int:
        annos_dir = staging_dir / "annotations"
        annos_dir.mkdir(exist_ok=True)
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
            self._write_valid_labelme_json(
                ann_path,
                annos_dir / f"{stem}.json",
                dest_img.name,
                asset.width or 640,
                asset.height or 480,
                dest_img_path=dest_img,
                relative_image_path=f"../images/{dest_img.name}",
            )

            included += 1
            if on_progress:
                on_progress(i + 1)

        return included

    def _build_xanylabeling_verification(self, assets, staging_dir, on_progress, batch_id: str = "batch_001") -> int:
        """Build a portable co-located X-AnyLabeling verification bundle with validation_report.json."""
        default_images_dir = staging_dir / "images"
        if default_images_dir.exists() and not any(default_images_dir.iterdir()):
            default_images_dir.rmdir()

        batch_dir = staging_dir / "xanylabeling_export" / batch_id
        batch_dir.mkdir(parents=True, exist_ok=True)
        used_stems: set[str] = set()
        labels: set[str] = set()
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            src_img = Path(asset.nas_path)
            stem = src_img.stem
            if stem in used_stems:
                suffix_idx = 1
                while f"{src_img.stem}_{suffix_idx}" in used_stems:
                    suffix_idx += 1
                stem = f"{src_img.stem}_{suffix_idx}"
            used_stems.add(stem)

            dest_img = batch_dir / f"{stem}{src_img.suffix}"
            shutil.copy2(src_img, dest_img)

            ann_path = Path(asset.annotation_nas_path) if asset.annotation_nas_path else None
            out_json = batch_dir / f"{stem}.json"
            self._write_valid_labelme_json(
                ann_path,
                out_json,
                dest_img.name,
                asset.width or 640,
                asset.height or 480,
                dest_img_path=dest_img,
                relative_image_path=dest_img.name,
            )
            try:
                written = json.loads(out_json.read_text(encoding="utf-8"))
                for sh in written.get("shapes", []):
                    if isinstance(sh, dict) and sh.get("label"):
                        labels.add(str(sh["label"]))
            except Exception:
                pass

            included += 1
            if on_progress:
                on_progress(i + 1)

        if labels:
            (batch_dir / "classes.txt").write_text("\n".join(sorted(labels)) + "\n", encoding="utf-8")

        report = validate_batch(batch_dir, batch_id=batch_id, require_non_empty=True)
        (batch_dir / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return included

    # -- voc: Pascal VOC XML ----------------------------------------------------

    def _build_voc(self, assets, staging_dir, images_dir, on_progress) -> int:
        ann_dir = staging_dir / "Annotations"
        ann_dir.mkdir(exist_ok=True)
        included = 0
        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem
            w, h = asset.width or 640, asset.height or 480

            boxes = []
            if asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                ann_path = Path(asset.annotation_nas_path)
                if ann_path.suffix.lower() == ".xml":
                    w, h, boxes = parse_voc_xml(ann_path)
                elif ann_path.suffix.lower() == ".json":
                    try:
                        data = json.loads(ann_path.read_text())
                        w = data.get("imageWidth") or w
                        h = data.get("imageHeight") or h
                        for s in data.get("shapes", []):
                            pts = s.get("points", [])
                            if pts and len(pts) >= 2:
                                xs = [p[0] for p in pts]
                                ys = [p[1] for p in pts]
                                boxes.append(BBox(class_name=s.get("label", "object"), xmin=min(xs), ymin=min(ys), xmax=max(xs), ymax=max(ys)))
                    except Exception:
                        pass

            xml_lines = [
                "<annotation>",
                f"  <folder>images</folder>",
                f"  <filename>{dest_img.name}</filename>",
                "  <size>",
                f"    <width>{w}</width>",
                f"    <height>{h}</height>",
                "    <depth>3</depth>",
                "  </size>",
                "  <segmented>0</segmented>",
            ]
            for b in boxes:
                xml_lines.extend([
                    "  <object>",
                    f"    <name>{b.class_name}</name>",
                    "    <pose>Unspecified</pose>",
                    "    <truncated>0</truncated>",
                    "    <difficult>0</difficult>",
                    "    <bndbox>",
                    f"      <xmin>{int(round(b.xmin))}</xmin>",
                    f"      <ymin>{int(round(b.ymin))}</ymin>",
                    f"      <xmax>{int(round(b.xmax))}</xmax>",
                    f"      <ymax>{int(round(b.ymax))}</ymax>",
                    "    </bndbox>",
                    "  </object>",
                ])
            xml_lines.append("</annotation>")
            (ann_dir / f"{stem}.xml").write_text("\n".join(xml_lines), encoding="utf-8")
            included += 1
            if on_progress:
                on_progress(i + 1)
        return included

    # -- coco_seg: COCO Instance Segmentation ----------------------------------

    def _build_coco_seg(self, assets, staging_dir, images_dir, on_progress) -> int:
        registry = ClassRegistry()
        images: list[dict] = []
        annotations: list[dict] = []
        next_ann_id = 1
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            image_id = i + 1
            w, h = asset.width or 640, asset.height or 480
            images.append({"id": image_id, "file_name": dest_img.name, "width": w, "height": h})

            if asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                ann_path = Path(asset.annotation_nas_path)
                try:
                    data = json.loads(ann_path.read_text())
                    for s in data.get("shapes", []):
                        pts = s.get("points", [])
                        if pts and len(pts) >= 3:
                            flat_poly = [coord for pt in pts for coord in pt]
                            xs = [p[0] for p in pts]
                            ys = [p[1] for p in pts]
                            xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
                            bw, bh = xmax - xmin, ymax - ymin
                            cname = s.get("label", "object")
                            annotations.append({
                                "id": next_ann_id,
                                "image_id": image_id,
                                "category_id": registry.id_for(cname),
                                "segmentation": [flat_poly],
                                "bbox": [xmin, ymin, bw, bh],
                                "area": float(bw * bh),
                                "iscrowd": 0,
                            })
                            next_ann_id += 1
                except Exception:
                    pass
            included += 1
            if on_progress:
                on_progress(i + 1)

        coco_out = {
            "images": images,
            "annotations": annotations,
            "categories": [{"id": idx, "name": name} for idx, name in enumerate(registry.names)],
        }
        (staging_dir / "instances_seg.json").write_text(json.dumps(coco_out, indent=2))
        return included

    # -- yolo_seg: YOLOv8 / YOLO11 Polygon Segmentation -------------------------

    def _build_yolo_seg(self, assets, staging_dir, images_dir, on_progress) -> int:
        labels_dir = staging_dir / "labels"
        labels_dir.mkdir(exist_ok=True)
        registry = ClassRegistry()
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem
            w, h = asset.width or 640, asset.height or 480
            lines = []

            if asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                ann_path = Path(asset.annotation_nas_path)
                try:
                    data = json.loads(ann_path.read_text())
                    w = data.get("imageWidth") or w
                    h = data.get("imageHeight") or h
                    for s in data.get("shapes", []):
                        pts = s.get("points", [])
                        if pts and len(pts) >= 3:
                            cname = s.get("label", "object")
                            cid = registry.id_for(cname)
                            norm_pts = []
                            for p in pts:
                                norm_pts.append(f"{max(0.0, min(1.0, p[0] / w)):.6f}")
                                norm_pts.append(f"{max(0.0, min(1.0, p[1] / h)):.6f}")
                            lines.append(f"{cid} " + " ".join(norm_pts))
                except Exception:
                    pass

            (labels_dir / f"{stem}.txt").write_text("\n".join(lines))
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        return included

    # -- semantic_mask: Pixel-Level PNG Masks + Class Mapping -------------------

    def _build_semantic_mask(self, assets, staging_dir, images_dir, on_progress) -> int:
        masks_dir = staging_dir / "masks"
        masks_dir.mkdir(exist_ok=True)
        import cv2
        import numpy as np
        from PIL import Image

        registry = ClassRegistry()
        registry.id_for("background")  # 0 is background
        manifest = []
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem
            w, h = asset.width or 640, asset.height or 480

            mask_arr = np.zeros((h, w), dtype=np.uint8)
            found_mask = False

            # Check if mask file already exists in same dir as image or annotation
            if asset.annotation_nas_path:
                ann_p = Path(asset.annotation_nas_path)
                cand_mask = ann_p.parent / f"{stem}.png"
                if not cand_mask.exists():
                    cand_mask = ann_p.parent.parent / "masks" / f"{stem}.png"
                if cand_mask.exists():
                    try:
                        m_img = Image.open(cand_mask).convert("L")
                        mask_arr = np.array(m_img)
                        found_mask = True
                    except Exception:
                        pass

            if not found_mask and asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                try:
                    data = json.loads(Path(asset.annotation_nas_path).read_text())
                    w = data.get("imageWidth") or w
                    h = data.get("imageHeight") or h
                    mask_arr = np.zeros((h, w), dtype=np.uint8)
                    for s in data.get("shapes", []):
                        pts = s.get("points", [])
                        if pts and len(pts) >= 3:
                            cname = s.get("label", "foreground")
                            cid = registry.id_for(cname)
                            pts_np = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
                            cv2.fillPoly(mask_arr, [pts_np], color=cid)
                except Exception:
                    pass

            out_mask_path = masks_dir / f"{stem}.png"
            Image.fromarray(mask_arr, mode="L").save(out_mask_path, format="PNG")
            non_bg_pixels = int(np.count_nonzero(mask_arr))

            manifest.append({
                "image_file": dest_img.name,
                "mask_file": out_mask_path.name,
                "width": w,
                "height": h,
                "non_background_pixels": non_bg_pixels,
            })
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        (staging_dir / "class_mapping.json").write_text(
            json.dumps({idx: name for idx, name in enumerate(registry.names)}, indent=2)
        )
        (staging_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return included

    # -- classification: Folder per Class + Manifest ---------------------------

    def _build_classification(self, assets, staging_dir, images_dir, on_progress) -> int:
        import csv
        csv_path = staging_dir / "manifest.csv"
        jsonl_path = staging_dir / "manifest.jsonl"
        registry = ClassRegistry()
        rows = []
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            src_img = Path(asset.nas_path)
            cname = "unclassified"

            if asset.classes:
                cname = asset.classes[0]
            elif asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                try:
                    data = json.loads(Path(asset.annotation_nas_path).read_text())
                    flags = data.get("flags", {})
                    for k, v in flags.items():
                        if v is True and k != "task_type":
                            cname = k
                            break
                    if cname == "unclassified":
                        shapes = data.get("shapes", [])
                        if shapes and shapes[0].get("label"):
                            cname = shapes[0]["label"]
                except Exception:
                    pass

            cid = registry.id_for(cname)
            class_folder = staging_dir / cname
            class_folder.mkdir(exist_ok=True)
            shutil.copy2(src_img, class_folder / src_img.name)

            rows.append({"filename": src_img.name, "class_name": cname, "class_id": cid})
            included += 1
            if on_progress:
                on_progress(i + 1)

        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["filename", "class_name", "class_id"])
            writer.writeheader()
            writer.writerows(rows)

        with jsonl_path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

        (staging_dir / "classes.txt").write_text("\n".join(registry.names))
        return included

    # -- ocr: Text Regions & Transcriptions -------------------------------------

    def _build_ocr(self, assets, staging_dir, images_dir, on_progress) -> int:
        labels_dir = staging_dir / "labels"
        labels_dir.mkdir(exist_ok=True)
        transcriptions: dict[str, list] = {}
        included = 0

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            stem = dest_img.stem

            image_transcriptions = []
            icdar_lines = []

            if asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                try:
                    data = json.loads(Path(asset.annotation_nas_path).read_text())
                    for s in data.get("shapes", []):
                        text = s.get("description") or s.get("flags", {}).get("text") or s.get("text") or s.get("label", "")
                        pts = s.get("points", [])
                        if pts:
                            image_transcriptions.append({"text": text, "points": pts})
                            # Format 4 points for ICDAR
                            flat_pts = [str(int(round(coord))) for p in pts[:4] for coord in p]
                            while len(flat_pts) < 8:
                                flat_pts.extend(["0", "0"])
                            icdar_lines.append(",".join(flat_pts[:8]) + f",{text}")
                except Exception:
                    pass

            (labels_dir / f"{stem}.txt").write_text("\n".join(icdar_lines), encoding="utf-8")
            transcriptions[dest_img.name] = image_transcriptions
            included += 1
            if on_progress:
                on_progress(i + 1)

        (staging_dir / "transcriptions.json").write_text(json.dumps(transcriptions, indent=2))
        return included

    # -- keypoint: COCO Keypoints Format ----------------------------------------

    def _build_keypoint(self, assets, staging_dir, images_dir, on_progress) -> int:
        images: list[dict] = []
        annotations: list[dict] = []
        keypoint_names = ["nose", "left_eye", "right_eye", "left_ear", "right_ear", "left_shoulder", "right_shoulder", "mouth_left", "mouth_right", "chin"]
        included = 0
        next_ann_id = 1

        for i, asset in enumerate(assets):
            asset = _localize(asset)
            if not asset.nas_path or not Path(asset.nas_path).exists():
                continue
            dest_img = images_dir / Path(asset.nas_path).name
            shutil.copy2(asset.nas_path, dest_img)
            image_id = i + 1
            w, h = asset.width or 640, asset.height or 480
            images.append({"id": image_id, "file_name": dest_img.name, "width": w, "height": h})

            kp_map = {}
            if asset.annotation_nas_path and Path(asset.annotation_nas_path).exists():
                try:
                    data = json.loads(Path(asset.annotation_nas_path).read_text())
                    for s in data.get("shapes", []):
                        lbl = s.get("label", "")
                        pts = s.get("points", [])
                        if pts:
                            kp_map[lbl] = pts[0]
                except Exception:
                    pass

            flat_kp = []
            num_kp = 0
            for name in keypoint_names:
                if name in kp_map:
                    pt = kp_map[name]
                    flat_kp.extend([round(pt[0], 2), round(pt[1], 2), 2])  # 2 = visible
                    num_kp += 1
                else:
                    flat_kp.extend([0, 0, 0])

            annotations.append({
                "id": next_ann_id,
                "image_id": image_id,
                "category_id": 1,
                "keypoints": flat_kp,
                "num_keypoints": num_kp,
                "bbox": [0, 0, w, h],
                "area": float(w * h),
                "iscrowd": 0,
            })
            next_ann_id += 1
            included += 1
            if on_progress:
                on_progress(i + 1)

        coco_kp = {
            "images": images,
            "annotations": annotations,
            "categories": [{
                "id": 1,
                "name": "person",
                "keypoints": keypoint_names,
                "skeleton": [[1, 2], [1, 3], [2, 4], [3, 5], [1, 6], [1, 7], [8, 9], [9, 10]],
            }],
        }
        (staging_dir / "person_keypoints.json").write_text(json.dumps(coco_kp, indent=2))
        return included

    @staticmethod
    def _zip_dir(source_dir: Path, zip_path: Path) -> None:
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in source_dir.rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(source_dir))
