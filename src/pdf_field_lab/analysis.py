"""Pipeline orchestration and capability reporting."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from .capabilities import capability_status
from .inspect_pdf import inspect_pdf
from .models import AnalysisReport, BBox
from .native_detect import detect_native_targets
from .profiles.form6 import form6_fields, matches_form6
from .semantic_detect import detect_semantic_targets
from .static_detect import detect_vector_candidates
from .signature_detect import detect_signature_observations


def _overlap_ratio(first, second) -> float:
    """Return intersection over the smaller target area."""
    if first.page != second.page:
        return 0.0
    x0 = max(first.bbox.x, second.bbox.x)
    y0 = max(first.bbox.y, second.bbox.y)
    x1 = min(first.bbox.x + first.bbox.width, second.bbox.x + second.bbox.width)
    y1 = min(first.bbox.y + first.bbox.height, second.bbox.y + second.bbox.height)
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    smaller_area = min(
        first.bbox.width * first.bbox.height,
        second.bbox.width * second.bbox.height,
    )
    return intersection / smaller_area if smaller_area else 0.0


def _merge_page_lanes(native, generic, raster):
    """Compose page-local evidence without letting one PDF lane hide another.

    Native widgets are authoritative when an inferred target overlaps them.
    Generic vector proposals outrank raster proposals for the same region.
    Non-overlapping candidates from every page-local lane remain available for
    review because a single PDF can mix representations across pages.
    """
    merged = []
    for candidate in [*native, *generic, *raster]:
        if any(_overlap_ratio(candidate, existing) >= 0.65 for existing in merged):
            continue
        if _choice_group_is_duplicate(candidate, merged):
            continue
        if _choice_is_inside_native_radio_group(candidate, merged):
            continue
        if _line_is_native_underline_duplicate(candidate, merged):
            continue
        merged.append(candidate)
    return sorted(merged, key=lambda item: (item.page, item.bbox.y, item.bbox.x, item.id))


def _bbox_overlap_ratio(first: BBox, second: BBox) -> float:
    x0 = max(first.x, second.x)
    y0 = max(first.y, second.y)
    x1 = min(first.x + first.width, second.x + second.width)
    y1 = min(first.y + first.height, second.y + second.height)
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    smaller_area = min(first.width * first.height, second.width * second.height)
    return intersection / smaller_area if smaller_area else 0.0


def _choice_group_is_duplicate(candidate, existing) -> bool:
    """Drop a synthesized group when every option already has a native widget."""
    if not candidate.options:
        return False
    option_boxes: list[BBox] = []
    for option in candidate.options:
        bbox = option.get("bbox") if isinstance(option, dict) else None
        if not isinstance(bbox, dict):
            return False
        option_boxes.append(BBox(
            float(bbox["x"]), float(bbox["y"]),
            float(bbox["width"]), float(bbox["height"]),
        ))
    if len(option_boxes) < 2:
        return False
    page_targets = [item for item in existing if item.page == candidate.page]
    return all(
        any(_bbox_overlap_ratio(box, item.bbox) >= 0.5 for item in page_targets)
        for box in option_boxes
    )


def _choice_is_inside_native_radio_group(candidate, existing) -> bool:
    """Drop an inferred choice that sits inside an existing native radio group."""
    if candidate.kind != "choice" or not candidate.evidence:
        return False
    if candidate.evidence[0].source == "native":
        return False
    groups: dict[tuple[int, str], list] = {}
    for item in existing:
        if (item.page != candidate.page or item.editable_strategy != "native-radio"
                or not item.evidence or item.evidence[0].source != "native"):
            continue
        groups.setdefault((item.page, item.label), []).append(item.bbox)
    center_x = candidate.bbox.x + candidate.bbox.width / 2.0
    center_y = candidate.bbox.y + candidate.bbox.height / 2.0
    for boxes in groups.values():
        if len(boxes) < 2:
            continue
        x0 = min(box.x for box in boxes)
        y0 = min(box.y for box in boxes)
        x1 = max(box.x + box.width for box in boxes)
        y1 = max(box.y + box.height for box in boxes)
        if x0 <= center_x <= x1 and y0 <= center_y <= y1:
            return True
    return False


def _line_is_native_underline_duplicate(candidate, existing) -> bool:
    """Drop a thin inferred rule that duplicates a native field's underline."""
    if candidate.bbox.height > 8.0 or not candidate.evidence:
        return False
    if candidate.evidence[0].source == "native":
        return False
    for item in existing:
        if item.page != candidate.page or not item.evidence:
            continue
        if item.evidence[0].source != "native":
            continue
        horizontal_overlap = max(
            0.0,
            min(candidate.bbox.x + candidate.bbox.width, item.bbox.x + item.bbox.width)
            - max(candidate.bbox.x, item.bbox.x),
        )
        smaller_width = min(candidate.bbox.width, item.bbox.width)
        if smaller_width <= 0 or horizontal_overlap / smaller_width < 0.65:
            continue
        vertical_gap = max(
            item.bbox.y - (candidate.bbox.y + candidate.bbox.height),
            candidate.bbox.y - (item.bbox.y + item.bbox.height),
            0.0,
        )
        if vertical_gap <= max(6.0, min(12.0, item.bbox.height * 0.75)):
            return True
    return False


@lru_cache(maxsize=2)
def _load_advisory_model(model_path: str):
    from .target_model import load_target_model
    return load_target_model(Path(model_path))


def analyze(path: Path, *, run_cv: bool = False, run_ocr: bool = False,
            run_raster: bool = True) -> AnalysisReport:
    inspection = inspect_pdf(path)
    vector = detect_vector_candidates(path)
    model_path = Path(os.environ.get(
        "PDF_FIELD_LAB_MODEL",
        str(Path(__file__).resolve().parents[2] / "artifacts" / "model" / "target-classifier.joblib")))
    # RANK-007 park decision (2026-10-14): the advisory model is parked — its
    # holdout is near-noise and flywheel supply is insufficient. It stays
    # opt-in via PDF_FIELD_LAB_ADVISORY_MODEL=on so the mechanism and its
    # receipts remain exercisable, but no run loads it by default.
    advisory_requested = os.environ.get("PDF_FIELD_LAB_ADVISORY_MODEL", "off").strip().lower() \
        not in {"off", "0", "false", "no"}
    model = None
    if advisory_requested and model_path.is_file():
        model = _load_advisory_model(str(model_path))
    warnings = []
    try:
        generic = detect_semantic_targets(path, model=model, warnings_out=warnings)
    except TypeError:
        generic = detect_semantic_targets(path, model=model)
    native = detect_native_targets(inspection)
    raster = []
    raster_attempted = False
    signature_observations = []
    text_poor_pages = {
        page_num for page_num, chars in enumerate(inspection.text_chars_by_page, 1)
        if chars < 100
    }
    profile_matched = matches_form6(path)
    if profile_matched:
        logical = form6_fields()
    else:
        if run_raster and text_poor_pages:
            try:
                from .raster_cv import detect_raster_targets
                raster_attempted = True
                try:
                    raster = detect_raster_targets(
                        path,
                        pages=text_poor_pages,
                        warnings_out=warnings,
                    )
                except TypeError:
                    raster = detect_raster_targets(path)
            except (ImportError, OSError, RuntimeError) as exc:
                warnings.append(f"Raster semantic detection unavailable: {type(exc).__name__}")
        logical = _merge_page_lanes(native, generic, raster)
        warnings.append("No reviewed semantic profile matched this PDF fingerprint; generic targets require review.")
        if native and (generic or raster):
            warnings.append("Detection lanes were merged per page; native widgets take precedence only for overlapping regions.")
    if not inspection.native_fields:
        warnings.append("No native AcroForm fields found; logical fields are reconstructed candidates.")
    if text_poor_pages:
        warnings.append("At least one page is text-poor; OCR/CV should be enabled for scanned inputs.")
    try:
        signature_observations = detect_signature_observations(path)
    except (ImportError, OSError, RuntimeError) as exc:
        warnings.append(f"Signature observation lane unavailable: {type(exc).__name__}")
    backend_status = capability_status()
    backend_status.update({
        "template_profile": "matched" if profile_matched else "not-matched",
        "generic_semantic_detection": "executed",
        "native_target_detection": "executed" if native else "none-found",
        "target_model": ("loaded-advisory" if model is not None else "not-loaded")
        if advisory_requested else "disabled-by-operator",
        "raster_semantic_detection": "executed" if raster_attempted else "not-needed-or-no-candidates",
        "raster_routed_pages": (
            ",".join(str(p) for p in sorted(text_poor_pages))
            if (raster_attempted and text_poor_pages)
            else "none"
        ),
        "raster_target_count": str(len(raster)),
        "ocr_selection": "page-routed-by-text-density",
        "cv_execution": "not-requested",
        "ocr_execution": "not-requested",
        "signature_observation_detection": "executed" if signature_observations else "no-multi-signer-block-found",
        "signature_observation_count": str(len(signature_observations)),
    })
    if run_cv:
        from .raster_cv import run_cv_probe
        backend_status["cv_execution"] = "executed"
        backend_status["cv_probe"] = str(run_cv_probe(path))
    if run_ocr:
        from .raster_cv import run_ocr_probe
        backend_status["ocr_execution"] = "executed"
        backend_status["ocr_probe"] = str(run_ocr_probe(path))
    audit_log = [{
        "event": "signature_slot_inspected",
        "observation_id": item.id,
        "page": item.page,
        "signer": item.signer,
        "role": item.role,
        "status": item.status,
        "confidence": round(item.confidence, 3),
        "source_sha256": inspection.sha256,
        "detector": "signature-observation.v1",
    } for item in signature_observations]
    return AnalysisReport(
        schema="pdf-form-field-lab.analysis.v1",
        input=inspection,
        logical_fields=logical,
        vector_candidates=vector,
        backend_status=backend_status,
        warnings=warnings,
        signature_observations=signature_observations,
        audit_log=audit_log,
    )
