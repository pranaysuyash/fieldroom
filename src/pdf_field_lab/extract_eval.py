"""Extraction evaluation contract and controlled seed benchmark.

Metrics follow docs/extraction-evaluation.md: per-entity-type precision,
recall, and F1; raw and normalized exact match; page/bbox validity; and
grounding against the source line that contains each gold value. The seed
documents are generated synthetically, so no personal document values enter
the repository. External or local documents can be evaluated with the same
contract once their gold manifest is supplied through the CLI.
"""

from __future__ import annotations

import hashlib
import io
import re
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .extraction import extract_document

EVALUATION_SCHEMA = "pdf-field-lab.extraction-evaluation.v1"


def build_invoice_case(path: Path) -> None:
    from reportlab.pdfgen import canvas

    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(
        72, 760,
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
    )
    drawing.drawString(72, 732, "Invoice No: INV-2026-0042")
    drawing.drawString(72, 714, "Invoice Date: 05/12/2026")
    drawing.drawString(72, 696, "GSTIN: 27ABCDE1234F1Z5")
    drawing.drawString(72, 678, "Email: accounts@example.com")
    drawing.drawString(72, 660, "Phone: +91 98765 43210")
    drawing.drawString(72, 642, "Total Amount: INR 1,250.50")
    drawing.drawString(72, 624, "Receipt No: RCPT-7781")
    drawing.save()


def build_report_case(path: Path) -> None:
    from reportlab.pdfgen import canvas

    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(
        72, 760,
        "Synthetic summary report for evaluation only. No real person, specimen, or clinical advice is included.",
    )
    drawing.drawString(72, 732, "Report Date: 7 December 2026")
    drawing.drawString(72, 714, "Reference No: LAB-2026-118")
    drawing.drawString(72, 696, "Email: reports@example.org")
    drawing.drawString(72, 678, "Phone: +91 98111 22333")
    drawing.drawString(72, 660, "Total Charges: INR 2,400")
    drawing.save()


SEED_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "seed-invoice-01",
        "family": "invoice",
        "split": "development",
        "builder": build_invoice_case,
        "gold": [
            {"entity_type": "invoice_number", "raw_text": "INV-2026-0042",
             "normalized_value": "INV-2026-0042", "page": 1},
            {"entity_type": "date", "raw_text": "05/12/2026",
             "normalized_value": "2026-12-05", "page": 1},
            {"entity_type": "tax_id", "raw_text": "27ABCDE1234F1Z5",
             "normalized_value": "27ABCDE1234F1Z5", "page": 1},
            {"entity_type": "email", "raw_text": "accounts@example.com",
             "normalized_value": "accounts@example.com", "page": 1},
            {"entity_type": "phone", "raw_text": "+91 98765 43210",
             "normalized_value": "+919876543210", "page": 1},
            {"entity_type": "amount", "raw_text": "INR 1,250.50",
             "normalized_value": "INR 1250.50", "page": 1},
            {"entity_type": "receipt_number", "raw_text": "RCPT-7781",
             "normalized_value": "RCPT-7781", "page": 1},
        ],
    },
    {
        "id": "seed-report-01",
        "family": "report",
        "split": "held_out",
        "builder": build_report_case,
        "gold": [
            {"entity_type": "date", "raw_text": "7 December 2026",
             "normalized_value": "2026-12-07", "page": 1},
            {"entity_type": "reference_id", "raw_text": "LAB-2026-118",
             "normalized_value": "LAB-2026-118", "page": 1},
            {"entity_type": "email", "raw_text": "reports@example.org",
             "normalized_value": "reports@example.org", "page": 1},
            {"entity_type": "phone", "raw_text": "+91 98111 22333",
             "normalized_value": "+919811122333", "page": 1},
            {"entity_type": "amount", "raw_text": "INR 2,400",
             "normalized_value": "INR 2400.00", "page": 1},
        ],
    },
)


def _page_sizes(path: Path) -> list[tuple[float, float]]:
    """Return displayed page sizes (width, height), accounting for /Rotate."""
    from pypdf import PdfReader

    reader = PdfReader(str(path), strict=False)
    sizes: list[tuple[float, float]] = []
    for page in reader.pages:
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        if int(page.get("/Rotate", 0) or 0) % 360 in (90, 270):
            width, height = height, width
        sizes.append((width, height))
    return sizes


def _gold_line_bbox(path: Path, page_number: int, raw_text: str) -> dict[str, float] | None:
    """Locate the visual line that contains a gold raw value in the source."""
    import pdfplumber

    from .semantic_detect import _word_lines

    with pdfplumber.open(str(path)) as pdf:
        page = pdf.pages[page_number - 1]
        words = page.extract_words() or []
    for line in _word_lines(words):
        ordered = sorted(line, key=lambda word: word["x0"])
        text = " ".join(str(word["text"]) for word in ordered)
        start = text.find(raw_text)
        if start < 0:
            continue
        end = start + len(raw_text)
        chosen: list[dict[str, Any]] = []
        cursor = 0
        for word in ordered:
            token = str(word["text"])
            word_start, word_end = cursor, cursor + len(token)
            cursor = word_end + 1
            if word_end > start and word_start < end:
                chosen.append(word)
        if not chosen:
            continue
        x0 = min(float(word["x0"]) for word in chosen)
        top = min(float(word["top"]) for word in chosen)
        x1 = max(float(word["x1"]) for word in chosen)
        bottom = max(float(word["bottom"]) for word in chosen)
        return {"x": x0, "y": top, "width": x1 - x0, "height": bottom - top}
    return None


def _contains_box(outer: dict[str, float], inner: dict[str, float], tol: float = 1.5) -> bool:
    return (
        inner["x"] >= outer["x"] - tol
        and inner["y"] >= outer["y"] - tol
        and inner["x"] + inner["width"] <= outer["x"] + outer["width"] + tol
        and inner["y"] + inner["height"] <= outer["y"] + outer["height"] + tol
    )


def _safe_ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def evaluate_case(case: dict[str, Any], path: Path, *, extractor=None,
                  extract_kwargs: dict[str, Any] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    if extractor is not None:
        report = extractor(path)
    else:
        report = extract_document(path, **(extract_kwargs or {}))
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    sizes = _page_sizes(path)
    predictions = list(report.values)
    used: set[int] = set()
    matched: list[tuple[dict[str, Any], Any, bool]] = []
    misses: list[dict[str, Any]] = []

    for gold in case["gold"]:
        index = next((
            i for i, value in enumerate(predictions)
            if i not in used
            and value.page == gold["page"]
            and value.entity_type == gold["entity_type"]
            and value.normalized_value == gold["normalized_value"]
        ), None)
        if index is None:
            misses.append({"entity_type": gold["entity_type"], "page": gold["page"]})
            continue
        used.add(index)
        prediction = predictions[index]
        line_bbox = _gold_line_bbox(path, prediction.page, gold["raw_text"])
        grounded = bool(line_bbox and _contains_box(line_bbox, prediction.bbox.as_dict()))
        matched.append((gold, prediction, grounded))

    false_positives = [
        {"entity_type": value.entity_type, "page": value.page, "method": value.method}
        for index, value in enumerate(predictions) if index not in used
    ]

    types = sorted({*[gold["entity_type"] for gold in case["gold"]],
                    *[value.entity_type for value in predictions]})
    per_type: dict[str, dict[str, float | int | None]] = {}
    for entity_type in types:
        expected = sum(1 for gold in case["gold"] if gold["entity_type"] == entity_type)
        predicted = sum(1 for value in predictions if value.entity_type == entity_type)
        true_positive = sum(1 for gold, _, _ in matched if gold["entity_type"] == entity_type)
        per_type[entity_type] = {
            "expected": expected,
            "predicted": predicted,
            "true_positive": true_positive,
            "false_positive": predicted - true_positive,
            "false_negative": expected - true_positive,
            "precision": _safe_ratio(true_positive, predicted),
            "recall": _safe_ratio(true_positive, expected),
            "f1": (round(2 * true_positive / (predicted + expected), 4)
                   if (predicted + expected) else None),
        }

    bbox_valid = 0
    for value in predictions:
        width, height = sizes[value.page - 1]
        box = value.bbox
        if (box.x >= 0 and box.y >= 0 and box.x + box.width <= width + 0.01
                and box.y + box.height <= height + 0.01
                and box.width > 0 and box.height > 0):
            bbox_valid += 1

    raw_exact = sum(1 for gold, prediction, _ in matched if prediction.raw_text == gold["raw_text"])
    normalized_exact = sum(
        1 for gold, prediction, _ in matched if prediction.normalized_value == gold["normalized_value"])
    grounded_count = sum(1 for _, _, grounded in matched if grounded)
    total_tp = len(matched)
    total_fp = len(false_positives)
    total_fn = len(misses)
    total_predicted = len(predictions)
    total_expected = len(case["gold"])

    # Key-value association for label-anchored identifiers: the label mention
    # must belong to the value type family (e.g. "invoice" for invoice_number).
    anchored_types = {"invoice_number", "receipt_number", "reference_id"}
    anchored_matches = [
        (gold, prediction) for gold, prediction, _ in matched
        if gold["entity_type"] in anchored_types
    ]
    association_correct = sum(
        1 for gold, prediction in anchored_matches
        if (prediction.label or "").lower().replace(" ", "").startswith(
            gold["entity_type"].split("_")[0][:5])
    )
    association_accuracy = (
        _safe_ratio(association_correct, len(anchored_matches))
        if anchored_matches else None
    )

    result: dict[str, Any] = {
        "id": case["id"],
        "family": case["family"],
        "split": case.get("split", "development"),
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "expected_count": total_expected,
        "predicted_count": total_predicted,
        "true_positive": total_tp,
        "false_positive": total_fp,
        "false_negative": total_fn,
        "precision": _safe_ratio(total_tp, total_predicted),
        "recall": _safe_ratio(total_tp, total_expected),
        "f1": (round(2 * total_tp / (total_predicted + total_expected), 4)
               if (total_predicted + total_expected) else None),
        "raw_exact_rate": _safe_ratio(raw_exact, total_tp),
        "normalized_exact_rate": _safe_ratio(normalized_exact, total_tp),
        "bbox_valid_rate": _safe_ratio(bbox_valid, total_predicted),
        "grounding_rate": _safe_ratio(grounded_count, total_tp),
        "association_accuracy": association_accuracy,
        "not_found_accuracy": None,
        "per_type": per_type,
        "false_positive_types": [item["entity_type"] for item in false_positives],
        "missed_types": [item["entity_type"] for item in misses],
        "document_source": "native_text" if report.backend_status.get("native_text_pages", "0") != "0" else "ocr",
        "warnings": report.warnings,
        "latency_ms": elapsed_ms,
        "page_statuses": [page["status"] for page in report.pages],
    }
    return result


def _render_image_only_pdf(source: Path, target: Path, dpi: int = 150) -> None:
    """Render every page to an image-only PDF for a real OCR-path run."""
    import fitz
    from PIL import Image

    document = fitz.open(str(source))
    rendered = fitz.open()
    try:
        scale = dpi / 72.0
        for page in document:
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            new_page = rendered.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(new_page.rect, stream=buffer.getvalue())
        rendered.save(str(target))
    finally:
        document.close()
        rendered.close()


def _ocr_word_accuracy(source: Path, dpi: int = 150, psm: int = 6) -> dict[str, Any]:
    """Compare local Tesseract OCR words with the native text layer.

    Only token counts and ratios are returned; no source text or raw values.
    """
    import pdfplumber

    from .extraction import _ocr_page_words

    pages: list[dict[str, Any]] = []
    native_total = matched_total = 0
    with pdfplumber.open(str(source)) as pdf:
        for index, page in enumerate(pdf.pages, 1):
            native_text = page.extract_text() or ""
            native_tokens = re.findall(r"[A-Za-z0-9]+", native_text.lower())
            try:
                words, _, _ = _ocr_page_words(source, index, dpi=dpi, psm=psm)
            except Exception as exc:
                pages.append({"page": index, "native_tokens": len(native_tokens),
                              "word_accuracy": None, "error": type(exc).__name__})
                continue
            ocr_tokens = re.findall(
                r"[A-Za-z0-9]+", " ".join(str(word["text"]) for word in words).lower())
            matcher = SequenceMatcher(None, native_tokens, ocr_tokens)
            matched = sum(block.size for block in matcher.get_matching_blocks())
            native_total += len(native_tokens)
            matched_total += matched
            pages.append({
                "page": index,
                "native_tokens": len(native_tokens),
                "ocr_tokens": len(ocr_tokens),
                "matched_tokens": matched,
                "word_accuracy": _safe_ratio(matched, len(native_tokens)),
            })
    return {"overall_word_accuracy": _safe_ratio(matched_total, native_total), "pages": pages}


def evaluate_local_document(
    path: Path,
    *,
    family: str,
    split: str = "held_out",
    gold: list[dict[str, Any]] | None = None,
    evaluate_ocr: bool = True,
    ocr_dpi: int = 150,
    ocr_psm: int = 6,
) -> dict[str, Any]:
    """Evaluate one permitted local document and emit aggregate metrics only.

    The report never contains raw values or source text. With ``gold`` absent,
    the run is an abstention/no-false-positive probe (expected count 0).
    """
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    case = {
        "id": f"local-{digest[:12]}",
        "family": family,
        "split": split,
        "gold": gold or [],
    }
    native = evaluate_case(case, path)
    result: dict[str, Any] = {
        "schema": EVALUATION_SCHEMA,
        "protocol": "permitted-local-document",
        "id": case["id"],
        "family": family,
        "split": split,
        "source_sha256": digest,
        "gold_expected_count": len(case["gold"]),
        "native": native,
        "ocr": None,
        "limitations": [
            "Local documents and gold manifests stay outside tracked fixtures.",
            "Only aggregate metrics, counts, and hashes are reported; no raw values.",
            "Without a supplied gold manifest this run measures abstention and false positives only.",
        ],
    }
    if evaluate_ocr:
        with tempfile.TemporaryDirectory(prefix="ffl-local-ocr-") as tmp:
            ocr_copy = Path(tmp) / "ocr-copy.pdf"
            _render_image_only_pdf(path, ocr_copy, dpi=ocr_dpi)
            ocr = evaluate_case(
                case, ocr_copy,
                extract_kwargs={"ocr_dpi": ocr_dpi, "ocr_psm": ocr_psm})
            ocr["source_sha256"] = digest
            ocr["settings"] = {"dpi": ocr_dpi, "psm": ocr_psm}
            ocr["word_accuracy"] = _ocr_word_accuracy(path, dpi=ocr_dpi, psm=ocr_psm)
            result["ocr"] = ocr
        result["ocr_high_res"] = _evaluate_high_res_ocr(case, path, digest)
    return result


def _evaluate_high_res_ocr(case: dict[str, Any], path: Path,
                           digest: str) -> dict[str, Any]:
    """Measure the documented 300 dpi, `--psm 11` OCR comparison."""
    with tempfile.TemporaryDirectory(prefix="ffl-local-ocr-hi-") as tmp:
        ocr_copy = Path(tmp) / "ocr-copy.pdf"
        _render_image_only_pdf(path, ocr_copy, dpi=300)
        ocr = evaluate_case(
            case, ocr_copy, extract_kwargs={"ocr_dpi": 300, "ocr_psm": 11})
        ocr["source_sha256"] = digest
        ocr["settings"] = {"dpi": 300, "psm": 11}
        ocr["word_accuracy"] = _ocr_word_accuracy(path, dpi=300, psm=11)
        return ocr


def evaluate_seed(workdir: Path) -> dict[str, Any]:
    """Evaluate the deterministic extractor on the controlled synthetic seed."""
    workdir.mkdir(parents=True, exist_ok=True)
    case_results: list[dict[str, Any]] = []
    for case in SEED_CASES:
        path = workdir / f"{case['id']}.pdf"
        case["builder"](path)
        case_results.append(evaluate_case(case, path))

    total_tp = sum(case["true_positive"] for case in case_results)
    total_fp = sum(case["false_positive"] for case in case_results)
    total_fn = sum(case["false_negative"] for case in case_results)
    total_predicted = sum(case["predicted_count"] for case in case_results)
    total_expected = sum(case["expected_count"] for case in case_results)
    by_family: dict[str, dict[str, float | int | None]] = {}
    for case in case_results:
        by_family[case["family"]] = {
            "cases": 1,
            "precision": case["precision"],
            "recall": case["recall"],
            "grounding_rate": case["grounding_rate"],
            "bbox_valid_rate": case["bbox_valid_rate"],
        }
    by_split: dict[str, dict[str, float | int | None]] = {}
    for split in sorted({case["split"] for case in case_results}):
        split_cases = [case for case in case_results if case["split"] == split]
        split_tp = sum(case["true_positive"] for case in split_cases)
        split_predicted = sum(case["predicted_count"] for case in split_cases)
        split_expected = sum(case["expected_count"] for case in split_cases)
        by_split[split] = {
            "cases": len(split_cases),
            "expected_count": split_expected,
            "predicted_count": split_predicted,
            "true_positive": split_tp,
            "precision": _safe_ratio(split_tp, split_predicted),
            "recall": _safe_ratio(split_tp, split_expected),
        }
    return {
        "schema": EVALUATION_SCHEMA,
        "seed": "synthetic-controlled-v1",
        "cases": case_results,
        "aggregate": {
            "cases": len(case_results),
            "expected_count": total_expected,
            "predicted_count": total_predicted,
            "true_positive": total_tp,
            "false_positive": total_fp,
            "false_negative": total_fn,
            "precision": _safe_ratio(total_tp, total_predicted),
            "recall": _safe_ratio(total_tp, total_expected),
            "f1": (round(2 * total_tp / (total_predicted + total_expected), 4)
                   if (total_predicted + total_expected) else None),
            "grounding_rate": _safe_ratio(
                sum(round((case["grounding_rate"] or 0) * case["true_positive"])
                    for case in case_results),
                total_tp),
            "bbox_valid_rate": _safe_ratio(
                sum(round((case["bbox_valid_rate"] or 0) * case["predicted_count"])
                    for case in case_results),
                total_predicted),
            "by_family": by_family,
            "by_split": by_split,
            "by_source": {"native_text": {
                "precision": _safe_ratio(total_tp, total_predicted),
                "recall": _safe_ratio(total_tp, total_expected),
            }},
            "not_found_accuracy": None,
            "review_burden": None,
        },
        "limitations": [
            "Seed cases are synthetic and text-rich; this is controlled evidence, not real-world accuracy.",
            "OCR-path evaluation needs a separate fixture and is not part of this text-rich seed aggregate.",
            "Held-out split here is one synthetic report family; this is not a real-world generalization claim. Add permitted local documents before claiming generalization.",
            "not_found/ambiguous preset states and review burden are not measured by the seed aggregate.",
        ],
    }
