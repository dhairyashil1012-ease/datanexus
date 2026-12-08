"""X-AnyLabeling JSON Schema Validation, Portable Verification Packaging, and Batch Repair.

This module enforces strict X-AnyLabeling compatibility for image + JSON pairs:
- Verifies image existence, non-zero byte size, and full Pillow decodability.
- Verifies JSON syntax, required fields, data types, and finite numeric coordinates.
- Verifies relative ``imagePath`` resolution from the JSON location to the target image.
- Verifies ``imageWidth`` and ``imageHeight`` match the actual EXIF-transposed image dimensions.
- Validates shape types, geometry point counts, coordinate bounds, and optional label allowlists.
- Repairs / normalizes broken legacy local or NAS batches non-destructively into portable
  co-located verification bundles (image + JSON side-by-side + ``validation_report.json``).
"""

from __future__ import annotations

import json
import math
import os
import posixpath
import shutil
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from PIL import Image, ImageOps

DEFAULT_XANYLABELING_VERSION = "2.4.0"

SUPPORTED_IMAGE_EXTENSIONS: Set[str] = {
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".webp",
    ".tif",
    ".tiff",
}

WEB_SAFE_IMAGE_EXTENSIONS: Set[str] = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

VALID_SHAPE_TYPES: Set[str] = {
    "rectangle",
    "polygon",
    "circle",
    "line",
    "point",
    "linestrip",
    "rotation",
}

SHAPE_MIN_POINTS: Dict[str, int] = {
    "rectangle": 2,
    "polygon": 3,
    "circle": 2,
    "line": 2,
    "point": 1,
    "linestrip": 2,
    "rotation": 4,
}

REQUIRED_JSON_FIELDS: Tuple[str, ...] = (
    "version",
    "flags",
    "shapes",
    "imagePath",
    "imageHeight",
    "imageWidth",
)

IGNORED_BATCH_FILES: Set[str] = {
    "validation_report.json",
    "classes.txt",
    "manifest.json",
    "notes.json",
}


def _is_finite_number(val: Any) -> bool:
    """Return True if *val* is a real int/float (excluding bool) and finite."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return math.isfinite(float(val))


def is_absolute_or_remote_path(raw_path: str) -> bool:
    """Return True if *raw_path* looks like an absolute Posix, Windows, UNC, or URL/NAS path."""
    if not raw_path:
        return True
    s = raw_path.strip()
    if not s:
        return True
    if "://" in s:
        return True
    if s.startswith("/") or s.startswith("\\"):
        return True
    if PureWindowsPath(s).drive:
        return True
    return False


def inspect_image_file(image_path: Path) -> Tuple[Optional[int], Optional[int], Optional[str]]:
    """Verify *image_path* exists, is non-zero, and decodes cleanly via Pillow.

    Returns ``(width, height, error_message)``. When valid, ``error_message`` is ``None``.
    """
    if not image_path.exists():
        return None, None, "Referenced image does not exist"
    if not image_path.is_file():
        return None, None, "Referenced image path is not a regular file"
    try:
        size = image_path.stat().st_size
    except OSError as exc:
        return None, None, f"Could not stat image file: {exc}"
    if size <= 0:
        return None, None, "Image file is zero bytes"
    if image_path.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        return None, None, f"Unsupported image extension: '{image_path.suffix}'"

    try:
        with Image.open(image_path) as im:
            im.verify()
        with Image.open(image_path) as im:
            transposed = ImageOps.exif_transpose(im)
            if transposed is not im:
                im = transposed
            im.load()
            w, h = im.size
    except Exception as exc:
        return None, None, f"Corrupt or unreadable image ({image_path.name}): {exc}"

    if not isinstance(w, int) or not isinstance(h, int) or w <= 0 or h <= 0:
        return None, None, f"Invalid decoded image dimensions: {w}x{h}"

    return w, h, None


def _validate_shapes(
    shapes: Any,
    img_w: Optional[int],
    img_h: Optional[int],
    allowed_labels: Optional[Set[str]] = None,
    check_bounds: bool = True,
) -> List[str]:
    """Validate every shape entry in an X-AnyLabeling JSON ``shapes`` list."""
    errors: List[str] = []
    if not isinstance(shapes, list):
        return ["'shapes' must be a JSON array"]

    for idx, shape in enumerate(shapes):
        prefix = f"shapes[{idx}]"
        if not isinstance(shape, dict):
            errors.append(f"{prefix} must be an object")
            continue

        label = shape.get("label")
        if not isinstance(label, str) or not label.strip():
            errors.append(f"{prefix}.label must be a non-empty string")
        elif allowed_labels is not None and label not in allowed_labels:
            errors.append(f"{prefix}.label '{label}' is not in allowed labels {sorted(allowed_labels)}")

        shape_type = shape.get("shape_type")
        if not isinstance(shape_type, str) or shape_type not in VALID_SHAPE_TYPES:
            errors.append(f"{prefix}.shape_type '{shape_type}' is not valid")
            continue

        if "score" in shape and shape["score"] is not None:
            if not _is_finite_number(shape["score"]):
                errors.append(f"{prefix}.score must be a finite number or null")

        if "difficult" in shape and not isinstance(shape["difficult"], bool):
            errors.append(f"{prefix}.difficult must be a boolean")

        pts = shape.get("points")
        min_pts = SHAPE_MIN_POINTS.get(shape_type, 1)
        if not isinstance(pts, list) or len(pts) < min_pts:
            errors.append(
                f"{prefix}.points must have at least {min_pts} points for shape_type '{shape_type}'"
            )
            continue

        for pt_idx, pt in enumerate(pts):
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                errors.append(f"{prefix}.points[{pt_idx}] must be [x, y]")
                break
            x, y = pt[0], pt[1]
            if not (_is_finite_number(x) and _is_finite_number(y)):
                errors.append(f"{prefix}.points[{pt_idx}] contains non-numeric or non-finite coordinate")
                break
            fx, fy = float(x), float(y)
            if check_bounds and img_w is not None and img_h is not None:
                # Allow 1px tolerance for subpixel rounding at edges
                if fx < -1.0 or fx > float(img_w) + 1.0 or fy < -1.0 or fy > float(img_h) + 1.0:
                    errors.append(
                        f"{prefix}.points[{pt_idx}] ({fx}, {fy}) is outside image bounds {img_w}x{img_h}"
                    )
                    break

    return errors


def validate_pair(
    image_path: Path,
    json_path: Path,
    allowed_labels: Optional[Sequence[str]] = None,
    check_bounds: bool = True,
) -> List[str]:
    """Validate an image file and its corresponding X-AnyLabeling JSON sidecar.

    Returns a list of error strings (empty list means all checks passed).
    """
    errors: List[str] = []
    allowed_set = {str(lbl) for lbl in allowed_labels} if allowed_labels else None

    actual_w, actual_h, img_err = inspect_image_file(image_path)
    if img_err:
        errors.append(img_err)

    if not json_path.exists():
        errors.append("Annotation JSON file does not exist")
        return errors
    if not json_path.is_file():
        errors.append("Annotation JSON path is not a regular file")
        return errors
    if json_path.stat().st_size <= 0:
        errors.append("Annotation JSON file is zero bytes")
        return errors

    try:
        raw_text = json_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except Exception as exc:
        errors.append(f"Invalid JSON syntax: {exc}")
        return errors

    if not isinstance(data, dict):
        errors.append("JSON root must be an object")
        return errors

    missing = [f for f in REQUIRED_JSON_FIELDS if f not in data]
    if missing:
        errors.append(f"Missing required JSON fields: {', '.join(missing)}")

    version = data.get("version")
    if "version" in data and (not isinstance(version, str) or not version.strip()):
        errors.append("'version' must be a non-empty string")

    if "flags" in data and not isinstance(data.get("flags"), dict):
        errors.append("'flags' must be a JSON object")

    if "imageData" in data and data["imageData"] is not None and not isinstance(data["imageData"], str):
        errors.append("'imageData' must be null or a base64 string")

    raw_img_ref = data.get("imagePath")
    if not isinstance(raw_img_ref, str) or not raw_img_ref.strip():
        errors.append("'imagePath' must be a non-empty string")
    else:
        if is_absolute_or_remote_path(raw_img_ref):
            errors.append(
                f"'imagePath' must be relative, not an absolute/remote path: '{raw_img_ref}'"
            )
        else:
            norm_ref = raw_img_ref.replace("\\", "/")
            resolved_ref = (json_path.parent / norm_ref).resolve()
            expected_img = image_path.resolve()
            if not resolved_ref.exists():
                errors.append(
                    f"Referenced image '{raw_img_ref}' does not exist relative to '{json_path.name}'"
                )
            elif resolved_ref != expected_img:
                errors.append(
                    f"Filename/path mismatch: JSON imagePath '{raw_img_ref}' resolves to "
                    f"'{resolved_ref.name}', expected '{expected_img.name}'"
                )

    jw = data.get("imageWidth")
    jh = data.get("imageHeight")
    if isinstance(jw, bool) or not isinstance(jw, int) or jw <= 0:
        errors.append(f"'imageWidth' must be a positive integer, got {jw!r}")
    if isinstance(jh, bool) or not isinstance(jh, int) or jh <= 0:
        errors.append(f"'imageHeight' must be a positive integer, got {jh!r}")

    if actual_w is not None and actual_h is not None and isinstance(jw, int) and isinstance(jh, int):
        if jw != actual_w or jh != actual_h:
            errors.append(
                f"Dimension mismatch: JSON specifies {jw}x{jh}, actual image is {actual_w}x{actual_h}"
            )

    shape_errors = _validate_shapes(
        data.get("shapes"),
        img_w=actual_w if actual_w is not None else (jw if isinstance(jw, int) else None),
        img_h=actual_h if actual_h is not None else (jh if isinstance(jh, int) else None),
        allowed_labels=allowed_set,
        check_bounds=check_bounds,
    )
    errors.extend(shape_errors)
    return errors


def validate_batch(
    batch_dir: Path,
    batch_id: Optional[str] = None,
    allowed_labels: Optional[Sequence[str]] = None,
    require_non_empty: bool = True,
) -> Dict[str, Any]:
    """Validate all image/JSON pairs inside a co-located verification *batch_dir*.

    Returns a structured validation report dict matching::

        {
            "batch_id": "...",
            "total_images": int,
            "valid_pairs": int,
            "invalid_pairs": int,
            "status": "READY_FOR_VERIFICATION" | "PARTIALLY_VALID" | "INVALID",
            "errors": [{"image": str | None, "json": str | None, "error": str}],
        }
    """
    resolved_batch_id = batch_id or batch_dir.name
    if not batch_dir.exists() or not batch_dir.is_dir():
        return {
            "batch_id": resolved_batch_id,
            "total_images": 0,
            "valid_pairs": 0,
            "invalid_pairs": 0,
            "status": "INVALID",
            "errors": [{"image": None, "json": None, "error": f"Batch directory not found: {batch_dir}"}],
        }

    images_by_stem: Dict[str, List[Path]] = {}
    jsons_by_stem: Dict[str, Path] = {}

    for entry in sorted(batch_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_file():
            continue
        if entry.name in IGNORED_BATCH_FILES or entry.name.startswith("."):
            continue
        ext = entry.suffix.lower()
        if ext == ".json":
            jsons_by_stem[entry.stem] = entry
        elif ext in SUPPORTED_IMAGE_EXTENSIONS:
            images_by_stem.setdefault(entry.stem, []).append(entry)

    all_stems = sorted(set(images_by_stem.keys()) | set(jsons_by_stem.keys()))
    errors: List[Dict[str, Any]] = []
    valid_pairs = 0
    invalid_pairs = 0
    total_images = sum(len(v) for v in images_by_stem.values())

    for stem in all_stems:
        imgs = images_by_stem.get(stem, [])
        json_file = jsons_by_stem.get(stem)

        if len(imgs) > 1:
            invalid_pairs += len(imgs)
            errors.append({
                "image": ", ".join(p.name for p in imgs),
                "json": json_file.name if json_file else None,
                "error": f"Multiple images share stem '{stem}': {[p.name for p in imgs]}",
            })
            continue

        if not imgs and json_file is not None:
            # JSON references an image that wasn't found under image stems
            ref_name: Optional[str] = None
            try:
                ref_data = json.loads(json_file.read_text(encoding="utf-8"))
                if isinstance(ref_data, dict) and isinstance(ref_data.get("imagePath"), str):
                    ref_name = Path(ref_data["imagePath"].replace("\\", "/")).name
            except Exception:
                pass
            invalid_pairs += 1
            errors.append({
                "image": ref_name or f"{stem}.*",
                "json": json_file.name,
                "error": "Referenced image does not exist",
            })
            continue

        img_file = imgs[0]
        if json_file is None:
            invalid_pairs += 1
            errors.append({
                "image": img_file.name,
                "json": f"{stem}.json",
                "error": "Annotation JSON does not exist",
            })
            continue

        pair_errs = validate_pair(img_file, json_file, allowed_labels=allowed_labels)
        if pair_errs:
            invalid_pairs += 1
            for err_msg in pair_errs:
                errors.append({
                    "image": img_file.name,
                    "json": json_file.name,
                    "error": err_msg,
                })
        else:
            valid_pairs += 1

    # Account for stray JSON-only counts in total_images? Keep total_images as actual image files
    # plus missing referenced images if there were orphan JSONs.
    effective_total = max(total_images, valid_pairs + invalid_pairs)

    if effective_total == 0:
        status = "INVALID" if require_non_empty else "READY_FOR_VERIFICATION"
        if require_non_empty:
            errors.append({"image": None, "json": None, "error": "No image/JSON pairs found in batch"})
    elif invalid_pairs == 0 and valid_pairs == effective_total:
        status = "READY_FOR_VERIFICATION"
    elif valid_pairs > 0:
        status = "PARTIALLY_VALID"
    else:
        status = "INVALID"

    return {
        "batch_id": resolved_batch_id,
        "total_images": effective_total,
        "valid_pairs": valid_pairs,
        "invalid_pairs": invalid_pairs,
        "status": status,
        "errors": errors,
    }


def normalize_xanylabeling_payload(
    raw_data: Optional[Dict[str, Any]],
    relative_image_path: str,
    width: int,
    height: int,
) -> Dict[str, Any]:
    """Normalize an X-AnyLabeling JSON dict without modifying prediction coordinates or labels."""
    src = raw_data if isinstance(raw_data, dict) else {}

    flags = src.get("flags")
    norm_flags: Dict[str, Any] = dict(flags) if isinstance(flags, dict) else {}

    raw_shapes = src.get("shapes")
    norm_shapes: List[Dict[str, Any]] = []
    if isinstance(raw_shapes, list):
        for shape in raw_shapes:
            if not isinstance(shape, dict):
                continue
            pts = shape.get("points")
            clean_pts: List[List[float]] = []
            if isinstance(pts, list):
                for pt in pts:
                    if (
                        isinstance(pt, (list, tuple))
                        and len(pt) >= 2
                        and _is_finite_number(pt[0])
                        and _is_finite_number(pt[1])
                    ):
                        clean_pts.append([float(pt[0]), float(pt[1])])
            shape_flags = shape.get("flags")
            shape_attrs = shape.get("attributes")
            norm_shape: Dict[str, Any] = {
                "label": str(shape.get("label") or ""),
                "score": float(shape["score"]) if _is_finite_number(shape.get("score")) else None,
                "points": clean_pts,
                "group_id": shape.get("group_id"),
                "difficult": bool(shape.get("difficult", False)),
                "shape_type": str(shape.get("shape_type") or "rectangle"),
                "flags": dict(shape_flags) if isinstance(shape_flags, dict) else {},
                "attributes": dict(shape_attrs) if isinstance(shape_attrs, dict) else {},
            }
            if shape.get("description"):
                norm_shape["description"] = shape.get("description")
            norm_shapes.append(norm_shape)

    version = src.get("version")
    norm_version = str(version).strip() if isinstance(version, str) and version.strip() else DEFAULT_XANYLABELING_VERSION

    payload: Dict[str, Any] = {
        "version": norm_version,
        "flags": norm_flags,
        "shapes": norm_shapes,
        "imagePath": relative_image_path,
        "imageData": None,
        "imageHeight": int(height),
        "imageWidth": int(width),
    }
    if src.get("description"):
        payload["description"] = src.get("description")
    return payload


def _find_matching_image(
    stem: str,
    images_by_stem: Dict[str, List[Path]],
    hint_image_path: Optional[str] = None,
) -> Optional[Path]:
    """Find the actual image matching *stem* (handling .jpg/.png/.jpeg mismatch & case differences)."""
    candidates = images_by_stem.get(stem) or images_by_stem.get(stem.lower(), [])
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    if hint_image_path:
        hint_name = Path(hint_image_path.replace("\\", "/")).name.lower()
        for c in candidates:
            if c.name.lower() == hint_name:
                return c
    return sorted(candidates, key=lambda p: p.name)[0]


def repair_batch_directory(
    source_dir: Path,
    output_dir: Path,
    batch_id: str = "batch_001",
    images_subdir: Optional[str] = "images",
    annotations_subdir: Optional[str] = "annotations",
    allowed_labels: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Non-destructively repair a local or downloaded NAS batch into a portable verification folder.

    Supports both:
    - Split layout (``source_dir/images/`` + ``source_dir/annotations/`` or ``source_dir/labels/``)
    - Co-located layout (images and JSONs directly inside ``source_dir``)

    Original files under *source_dir* are never modified or deleted. Corrected copies are written
    to ``output_dir / batch_id /`` alongside ``classes.txt`` and ``validation_report.json``.
    """
    src_images_dir = source_dir / images_subdir if images_subdir and (source_dir / images_subdir).is_dir() else source_dir
    src_annos_dir = (
        source_dir / annotations_subdir
        if annotations_subdir and (source_dir / annotations_subdir).is_dir()
        else source_dir
    )

    dest_batch_dir = output_dir / batch_id
    dest_batch_dir.mkdir(parents=True, exist_ok=True)

    # Index source images by exact stem and lowercase stem
    images_by_stem: Dict[str, List[Path]] = {}
    all_image_files: List[Path] = []
    for p in sorted(src_images_dir.iterdir(), key=lambda x: x.name):
        if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS:
            all_image_files.append(p)
            images_by_stem.setdefault(p.stem, []).append(p)
            if p.stem.lower() != p.stem:
                images_by_stem.setdefault(p.stem.lower(), []).append(p)

    # Index JSON files (preferring annotations_subdir, falling back to src_images_dir)
    jsons_by_stem: Dict[str, Path] = {}
    search_json_dirs = [src_annos_dir]
    if src_images_dir != src_annos_dir:
        search_json_dirs.append(src_images_dir)
    for jdir in search_json_dirs:
        if not jdir.is_dir():
            continue
        for p in sorted(jdir.iterdir(), key=lambda x: x.name):
            if p.is_file() and p.suffix.lower() == ".json" and p.name not in IGNORED_BATCH_FILES:
                jsons_by_stem.setdefault(p.stem, p)
                if p.stem.lower() != p.stem:
                    jsons_by_stem.setdefault(p.stem.lower(), p)

    used_dest_stems: Set[str] = set()
    discovered_labels: Set[str] = set()
    repaired_count = 0
    pre_validation_errors: List[Dict[str, Any]] = []

    for img_path in all_image_files:
        w, h, img_err = inspect_image_file(img_path)
        if img_err or w is None or h is None:
            pre_validation_errors.append({
                "image": img_path.name,
                "json": f"{img_path.stem}.json",
                "error": img_err or "Image unreadable",
            })
            continue

        # Handle duplicate stems cleanly without overwriting
        dest_stem = img_path.stem
        if dest_stem in used_dest_stems:
            suffix_idx = 1
            while f"{img_path.stem}_{suffix_idx}" in used_dest_stems:
                suffix_idx += 1
            dest_stem = f"{img_path.stem}_{suffix_idx}"
        used_dest_stems.add(dest_stem)

        dest_img_name = f"{dest_stem}{img_path.suffix}"
        dest_img_path = dest_batch_dir / dest_img_name
        shutil.copy2(img_path, dest_img_path)

        src_json = jsons_by_stem.get(img_path.stem) or jsons_by_stem.get(img_path.stem.lower())
        raw_payload: Optional[Dict[str, Any]] = None
        if src_json and src_json.exists():
            try:
                loaded = json.loads(src_json.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    raw_payload = loaded
                else:
                    pre_validation_errors.append({
                        "image": dest_img_name,
                        "json": f"{dest_stem}.json",
                        "error": f"Source JSON root is not an object: {src_json.name}",
                    })
                    continue
            except Exception as exc:
                pre_validation_errors.append({
                    "image": dest_img_name,
                    "json": f"{dest_stem}.json",
                    "error": f"Source JSON unreadable ({src_json.name}): {exc}",
                })
                continue

        normalized = normalize_xanylabeling_payload(
            raw_payload,
            relative_image_path=dest_img_name,
            width=w,
            height=h,
        )
        for sh in normalized.get("shapes", []):
            lbl = sh.get("label")
            if isinstance(lbl, str) and lbl.strip():
                discovered_labels.add(lbl.strip())

        dest_json_path = dest_batch_dir / f"{dest_stem}.json"
        dest_json_path.write_text(
            json.dumps(normalized, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        repaired_count += 1

    # Detect orphan JSONs whose image did not exist in source
    matched_stems = {p.stem for p in all_image_files} | {p.stem.lower() for p in all_image_files}
    seen_orphan_paths: Set[Path] = set()
    for _, jpath in jsons_by_stem.items():
        if jpath in seen_orphan_paths:
            continue
        seen_orphan_paths.add(jpath)
        if jpath.stem not in matched_stems and jpath.stem.lower() not in matched_stems:
            ref_name = f"{jpath.stem}.*"
            try:
                jdata = json.loads(jpath.read_text(encoding="utf-8"))
                if isinstance(jdata, dict) and isinstance(jdata.get("imagePath"), str):
                    ref_name = Path(jdata["imagePath"].replace("\\", "/")).name
            except Exception:
                pass
            pre_validation_errors.append({
                "image": ref_name,
                "json": jpath.name,
                "error": "Referenced image does not exist",
            })

    if discovered_labels:
        (dest_batch_dir / "classes.txt").write_text(
            "\n".join(sorted(discovered_labels)) + "\n",
            encoding="utf-8",
        )

    report = validate_batch(
        dest_batch_dir,
        batch_id=batch_id,
        allowed_labels=allowed_labels,
        require_non_empty=True,
    )
    if pre_validation_errors:
        report["errors"].extend(pre_validation_errors)
        report["invalid_pairs"] += len(pre_validation_errors)
        report["total_images"] = max(
            report["total_images"],
            report["valid_pairs"] + report["invalid_pairs"],
        )
        report["status"] = "PARTIALLY_VALID" if report["valid_pairs"] > 0 else "INVALID"

    report["repaired_pairs"] = repaired_count
    (dest_batch_dir / "validation_report.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )
    return report


def repair_nas_batch(
    nas_client: Any,
    remote_dataset_dir: str,
    output_dir: Path,
    batch_id: Optional[str] = None,
    allowed_labels: Optional[Sequence[str]] = None,
    update_remote_annotations: bool = False,
) -> Dict[str, Any]:
    """Retrieve a NAS-stored dataset directory (``images/`` + ``annotations/``),
    build a verified portable co-located export under ``output_dir / batch_id /``,
    and optionally normalize the remote ``annotations/*.json`` ``imagePath`` to
    ``../images/<actual_nas_image_filename>`` without altering remote images or predictions.

    ``nas_client`` may be any object exposing ``list_dir(path)``, ``download_file(remote, local)``,
    and optionally ``upload_file(local, remote)`` (such as ``NASClient`` or ``_SharedNasSession``).
    """
    clean_root = remote_dataset_dir.strip("/")
    resolved_batch_id = batch_id or PurePosixPath(clean_root).name or "batch_001"
    remote_images_dir = f"{clean_root}/images"
    remote_annos_dir = f"{clean_root}/annotations"

    stage_dir = output_dir / f".stage_{resolved_batch_id}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_images = stage_dir / "images"
    stage_annos = stage_dir / "annotations"
    stage_images.mkdir(parents=True, exist_ok=True)
    stage_annos.mkdir(parents=True, exist_ok=True)

    remote_img_entries = nas_client.list_dir(remote_images_dir) or []
    remote_ann_entries = nas_client.list_dir(remote_annos_dir) or []

    def _entry_name(item: Any) -> Optional[str]:
        if isinstance(item, dict):
            return item.get("name") or item.get("filename")
        return getattr(item, "name", None) or (str(item) if isinstance(item, str) else None)

    def _is_dir(item: Any) -> bool:
        if isinstance(item, dict):
            return bool(item.get("is_dir", False))
        return bool(getattr(item, "is_dir", False))

    remote_img_by_stem: Dict[str, str] = {}
    for entry in remote_img_entries:
        if _is_dir(entry):
            continue
        name = _entry_name(entry)
        if not name:
            continue
        ext = PurePosixPath(name).suffix.lower()
        if ext in SUPPORTED_IMAGE_EXTENSIONS:
            nas_client.download_file(f"{remote_images_dir}/{name}", stage_images / name)
            remote_img_by_stem[PurePosixPath(name).stem] = name

    for entry in remote_ann_entries:
        if _is_dir(entry):
            continue
        name = _entry_name(entry)
        if not name or PurePosixPath(name).suffix.lower() != ".json":
            continue
        if name in IGNORED_BATCH_FILES:
            continue
        nas_client.download_file(f"{remote_annos_dir}/{name}", stage_annos / name)

    report = repair_batch_directory(
        source_dir=stage_dir,
        output_dir=output_dir,
        batch_id=resolved_batch_id,
        images_subdir="images",
        annotations_subdir="annotations",
        allowed_labels=allowed_labels,
    )

    remote_updated = 0
    if update_remote_annotations and hasattr(nas_client, "upload_file"):
        dest_batch_dir = output_dir / resolved_batch_id
        for stem, remote_img_name in remote_img_by_stem.items():
            local_fixed_json = dest_batch_dir / f"{stem}.json"
            if not local_fixed_json.exists():
                continue
            try:
                data = json.loads(local_fixed_json.read_text(encoding="utf-8"))
                # Remote JSON sits in annotations/, pointing relatively to ../images/<name>
                data["imagePath"] = posixpath.join("..", "images", remote_img_name)
                remote_stage_json = stage_dir / f"remote_{stem}.json"
                remote_stage_json.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
                nas_client.upload_file(remote_stage_json, f"{remote_annos_dir}/{stem}.json")
                remote_updated += 1
            except Exception:
                pass

    report["remote_annotations_updated"] = remote_updated
    # Persist final report with remote count
    report_path = output_dir / resolved_batch_id / "validation_report.json"
    if report_path.parent.exists():
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    shutil.rmtree(stage_dir, ignore_errors=True)
    return report
