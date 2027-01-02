from pathlib import Path

from pdf_field_lab import extraction
from pdf_field_lab.extract_eval import evaluate_case, evaluate_local_document, evaluate_seed


def _draw(path: Path, lines: list[str]) -> None:
    from reportlab.pdfgen import canvas

    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    y = 760
    for line in lines:
        drawing.drawString(72, y, line)
        y -= 18
    drawing.save()


def test_extraction_seed_evaluation_reports_perfect_controlled_baseline(tmp_path):
    report = evaluate_seed(tmp_path)

    assert report["schema"] == "pdf-field-lab.extraction-evaluation.v1"
    assert report["seed"] == "synthetic-controlled-v1"
    assert len(report["cases"]) == 2
    assert {case["family"] for case in report["cases"]} == {"invoice", "report"}
    assert {case["split"] for case in report["cases"]} == {"development", "held_out"}

    aggregate = report["aggregate"]
    assert aggregate["true_positive"] == aggregate["expected_count"] == 12
    assert aggregate["false_positive"] == 0
    assert aggregate["false_negative"] == 0
    assert aggregate["precision"] == 1.0
    assert aggregate["recall"] == 1.0
    assert aggregate["grounding_rate"] == 1.0
    assert aggregate["bbox_valid_rate"] == 1.0
    assert aggregate["not_found_accuracy"] is None
    assert aggregate["review_burden"] is None

    for case in report["cases"]:
        assert case["precision"] == 1.0
        assert case["recall"] == 1.0
        assert case["raw_exact_rate"] == 1.0
        assert case["normalized_exact_rate"] == 1.0
        assert case["grounding_rate"] == 1.0
        assert case["bbox_valid_rate"] == 1.0
        assert case["association_accuracy"] == 1.0
        assert case["document_source"] == "native_text"
        assert case["page_statuses"] == ["extracted"]
        assert case["false_positive_types"] == []
        assert case["missed_types"] == []
        assert case["latency_ms"] >= 0

    invoice = next(case for case in report["cases"] if case["family"] == "invoice")
    assert invoice["per_type"]["amount"]["f1"] == 1.0
    assert invoice["per_type"]["invoice_number"]["true_positive"] == 1
    report_case = next(case for case in report["cases"] if case["family"] == "report")
    assert report_case["per_type"]["date"]["true_positive"] == 1
    assert report_case["per_type"]["reference_id"]["true_positive"] == 1
    assert "not real-world accuracy" in report["limitations"][0]

    by_split = aggregate["by_split"]
    assert set(by_split) == {"development", "held_out"}
    assert by_split["development"]["cases"] == 1
    assert by_split["held_out"]["cases"] == 1
    assert by_split["development"]["precision"] == 1.0
    assert by_split["held_out"]["recall"] == 1.0
    assert by_split["development"]["true_positive"] + by_split["held_out"]["true_positive"] == 12


def test_ocr_path_evaluation_reports_ocr_source_and_perfect_matching(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "scan-only.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        words = [
            {"text": "Invoice", "x0": 72.0, "top": 90.0, "x1": 110.0, "bottom": 102.0},
            {"text": "No:", "x0": 114.0, "top": 90.0, "x1": 136.0, "bottom": 102.0},
            {"text": "INV-77", "x0": 140.0, "top": 90.0, "x1": 190.0, "bottom": 102.0},
            {"text": "Email:", "x0": 72.0, "top": 120.0, "x1": 106.0, "bottom": 132.0},
            {"text": "scan@example.org", "x0": 110.0, "top": 120.0, "x1": 220.0, "bottom": 132.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    case = {
        "id": "ocr-split-01", "family": "invoice", "split": "ocr",
        "builder": lambda path_: None,
        "gold": [
            {"entity_type": "invoice_number", "raw_text": "INV-77",
             "normalized_value": "INV-77", "page": 1},
            {"entity_type": "email", "raw_text": "scan@example.org",
             "normalized_value": "scan@example.org", "page": 1},
        ],
    }
    result = evaluate_case(case, path)
    assert result["document_source"] == "ocr"
    assert result["page_statuses"] == ["extracted"]
    assert result["precision"] == 1.0
    assert result["recall"] == 1.0
    assert result["bbox_valid_rate"] == 1.0
    assert result["false_positive"] == 0
    # OCR pages have no native text line to ground against, so grounding is 0.
    assert result["grounding_rate"] == 0.0


def test_rotated_page_evaluation_keeps_values_grounded_and_in_bounds(tmp_path):
    from pypdf import PdfReader, PdfWriter

    source = tmp_path / "upright.pdf"
    _draw(source, [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Invoice No: INV-2026-0042",
        "Email: accounts@example.com",
    ])
    reader = PdfReader(str(source))
    writer = PdfWriter()
    page = reader.pages[0]
    page.rotate(90)
    writer.add_page(page)
    path = tmp_path / "rotated.pdf"
    with path.open("wb") as handle:
        writer.write(handle)

    case = {
        "id": "rotated-01", "family": "invoice", "split": "development",
        "builder": lambda path_: None,
        "gold": [
            {"entity_type": "invoice_number", "raw_text": "INV-2026-0042",
             "normalized_value": "INV-2026-0042", "page": 1},
            {"entity_type": "email", "raw_text": "accounts@example.com",
             "normalized_value": "accounts@example.com", "page": 1},
        ],
    }
    result = evaluate_case(case, path)
    assert result["precision"] == 1.0
    assert result["recall"] == 1.0
    assert result["grounding_rate"] == 1.0
    assert result["bbox_valid_rate"] == 1.0


def test_multiline_label_value_grounding_fixture(tmp_path):
    path = tmp_path / "multiline.pdf"
    _draw(path, [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Invoice No:",
        "INV-2026-0042",
        "Email: accounts@example.com",
    ])
    case = {
        "id": "multiline-01", "family": "invoice", "split": "development",
        "builder": lambda path_: None,
        "gold": [
            {"entity_type": "invoice_number", "raw_text": "INV-2026-0042",
             "normalized_value": "INV-2026-0042", "page": 1},
            {"entity_type": "email", "raw_text": "accounts@example.com",
             "normalized_value": "accounts@example.com", "page": 1},
        ],
    }
    result = evaluate_case(case, path)
    assert result["precision"] == 1.0
    assert result["recall"] == 1.0
    assert result["grounding_rate"] == 1.0
    assert result["bbox_valid_rate"] == 1.0
    assert result["association_accuracy"] == 1.0


def test_local_document_evaluation_emits_aggregate_only_report(tmp_path):
    import json

    path = tmp_path / "local.pdf"
    _draw(path, [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Invoice No: INV-2026-0042",
        "Email: accounts@example.com",
    ])
    gold = [
        {"entity_type": "invoice_number", "raw_text": "INV-2026-0042",
         "normalized_value": "INV-2026-0042", "page": 1},
        {"entity_type": "email", "raw_text": "accounts@example.com",
         "normalized_value": "accounts@example.com", "page": 1},
    ]
    report = evaluate_local_document(
        path, family="local-invoice", split="held_out", gold=gold, evaluate_ocr=False)
    assert report["protocol"] == "permitted-local-document"
    assert report["family"] == "local-invoice"
    assert report["split"] == "held_out"
    assert report["gold_expected_count"] == 2
    assert report["native"]["precision"] == 1.0
    assert report["native"]["recall"] == 1.0
    assert report["ocr"] is None
    serialized = json.dumps(report)
    assert "INV-2026-0042" not in serialized
    assert "accounts@example.com" not in serialized
    assert "raw_text" not in serialized



def test_local_document_evaluation_reports_high_res_ocr_settings(tmp_path, monkeypatch):
    path = tmp_path / "native-summary.pdf"
    _draw(path, [
        "This synthetic summary document has no target invoice values at all. Please review it carefully.",
    ])

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        words = [
            {"text": "Invoice", "x0": 72.0, "top": 90.0, "x1": 110.0, "bottom": 102.0},
            {"text": "No:", "x0": 114.0, "top": 90.0, "x1": 136.0, "bottom": 102.0},
            {"text": "INV-77", "x0": 140.0, "top": 90.0, "x1": 190.0, "bottom": 102.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    report = evaluate_local_document(path, family="invoice", split="held_out", gold=[])

    assert report["native"]["predicted_count"] == 0
    assert report["ocr"]["settings"] == {"dpi": 300, "psm": 4}
    assert report["ocr_high_res"]["settings"] == {"dpi": 300, "psm": 4}
    assert report["ocr"]["predicted_count"] == 1
    assert report["ocr_high_res"]["predicted_count"] == 1
    assert report["ocr_high_res"] == report["ocr"]


def test_negative_vendor_and_locale_fixture_has_no_false_positives(tmp_path):
    path = tmp_path / "negatives.pdf"
    _draw(path, [
        "This document has low quality placeholder text and no real values. Please review it carefully in the browser.",
        "Invoice No: N/A",
        "Date: 31/02/2026",
        "Total: TBD",
        "Phone: 12",
    ])
    case = {"id": "negatives-01", "family": "invoice", "split": "development",
            "builder": lambda path_: None, "gold": []}
    result = evaluate_case(case, path)
    assert result["predicted_count"] == 0
    assert result["false_positive"] == 0
    assert result["false_negative"] == 0
    assert result["precision"] is None
    assert result["recall"] is None
