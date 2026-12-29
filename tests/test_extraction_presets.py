import hashlib
from pathlib import Path

import pytest

from pdf_field_lab import labels_store
from pdf_field_lab.extraction import extract_document


def _draw(path: Path, lines: list[str]) -> None:
    from reportlab.pdfgen import canvas

    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    y = 760
    for line in lines:
        drawing.drawString(72, y, line)
        y -= 18
    drawing.save()


def _invoice_lines(extra: list[str] | None = None) -> list[str]:
    return [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Invoice No:",
        "INV-2026-0042",
        "Invoice Date: 05/12/2026",
        "Seller Name: Acme Supplies",
        "GSTIN: 27ABCDE1234F1Z5",
        "Email: accounts@example.com",
        "Total Amount: INR 1,250.50",
        *(extra or []),
    ]


def test_scalar_preset_reports_found_not_found_and_ambiguous_fields(tmp_path):
    path = tmp_path / "invoice.pdf"
    _draw(path, _invoice_lines())
    report = extract_document(path, preset="invoice_receipt")
    payload = report.as_dict()

    assert payload["backend_status"]["preset"] == "invoice_receipt"
    assert payload["preset"]["name"] == "invoice_receipt"
    fields = {field["field_id"]: field for field in payload["preset"]["fields"]}
    assert set(fields) == {
        "invoice_number", "receipt_number", "invoice_date", "due_date",
        "total_amount", "tax_amount", "tax_id", "seller_name",
        "contact_email", "contact_phone",
    }
    assert fields["invoice_number"]["status"] == "found"
    assert fields["invoice_date"]["status"] == "found"
    assert fields["total_amount"]["status"] == "found"
    assert fields["tax_id"]["status"] == "found"
    assert fields["contact_email"]["status"] == "found"
    assert fields["receipt_number"]["status"] == "not_found"
    assert fields["receipt_number"]["value_ids"] == []
    assert "No matching" in fields["receipt_number"]["reason"]
    assert fields["tax_amount"]["status"] == "not_found"
    assert fields["contact_phone"]["status"] == "not_found"

    # A preset label without a base rule creates a preset value with field_id.
    seller = fields["seller_name"]
    assert seller["status"] == "found"
    seller_value = next(v for v in report.values if v.id == seller["value_ids"][0])
    assert seller_value.id.startswith("preset-1-")
    assert seller_value.entity_type == "name"
    assert seller_value.field_id == "seller_name"
    assert seller_value.method == "preset.invoice_receipt.seller_name"
    assert seller_value.normalized_value == "Acme Supplies"

    # Preset values sharing a base suggestion keep the base value ID.
    email = fields["contact_email"]
    email_value = next(v for v in report.values if v.id == email["value_ids"][0])
    assert email_value.id.startswith("ext-1-")
    assert email_value.entity_type == "email"

    # Two different Total Amount lines make the scalar field ambiguous.
    ambiguous_path = tmp_path / "ambiguous.pdf"
    _draw(ambiguous_path, _invoice_lines([
        "Total Amount: INR 99.00",
    ]))
    ambiguous = extract_document(ambiguous_path, preset="invoice_receipt").as_dict()
    total = next(f for f in ambiguous["preset"]["fields"] if f["field_id"] == "total_amount")
    assert total["status"] == "ambiguous"
    assert len(total["value_ids"]) == 2
    assert "2 candidate values" in total["reason"]

    with pytest.raises(ValueError):
        extract_document(path, preset="unknown")


def test_family_rules_apply_from_saved_family_scoped_examples(tmp_path, monkeypatch):
    monkeypatch.setenv("PDF_FIELD_LAB_EXTRACTION_LABEL_STORE", str(tmp_path / "labels"))
    source = tmp_path / "source.pdf"
    _draw(source, _invoice_lines())
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    labels_store.save_example({
        "source_sha256": sha, "document_family": "acme invoices", "scope": "family",
        "entity_type": "reference_id", "label": "Voucher ID", "approved_value": "VCH-9001",
        "page": 1, "source": "native_text", "method": "rule.identifier.v1",
    }, reviewer="tester")
    labels_store.save_example({
        "source_sha256": sha, "document_family": "acme invoices", "scope": "document",
        "entity_type": "reference_id", "label": "Desk Ref", "approved_value": "DSK-1",
        "page": 1, "source": "native_text", "method": "rule.identifier.v1",
    }, reviewer="tester")
    rules = labels_store.family_rules("acme invoices")
    assert rules == [{"label": "Voucher ID", "entity_type": "reference_id"}]

    held_out = tmp_path / "held-out.pdf"
    _draw(held_out, [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Voucher ID: VCH-9001",
        "Desk Ref: DSK-1",
        "Email: accounts@example.com",
    ])
    report = extract_document(held_out, family="acme invoices", family_rules=rules)
    family_values = [v for v in report.values if v.method == "family.rule.v1"]
    assert len(family_values) == 1
    value = family_values[0]
    assert value.id.startswith("family-1-")
    assert value.entity_type == "reference_id"
    assert value.normalized_value == "VCH-9001"
    assert value.label == "Voucher ID"
    assert report.family == "acme invoices"
    assert report.backend_status["family_rule_count"] == "1"
    assert not any(v.normalized_value == "DSK-1" for v in report.values)

    # No family or a different family must not apply the rule.
    plain = extract_document(held_out)
    assert not any(v.method == "family.rule.v1" for v in plain.values)
    other = extract_document(held_out, family="other", family_rules=[])
    assert not any(v.method == "family.rule.v1" for v in other.values)


def test_line_items_group_repeated_rows_after_table_header(tmp_path):
    path = tmp_path / "line-items.pdf"
    _draw(path, [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Invoice No: INV-2026-0042",
        "Description Qty Rate Amount",
        "Widget A 2 INR 100.00 INR 200.00",
        "Widget B 1 INR 50.00 INR 50.00",
        "Total Amount: INR 250.00",
    ])
    payload = extract_document(path, preset="invoice_receipt").as_dict()
    assert payload["backend_status"]["line_item_count"] == "2"
    items = payload["line_items"]
    assert [item["description"] for item in items] == ["Widget A", "Widget B"]
    assert items[0]["quantity"] == "2"
    assert items[0]["unit_price"] == "INR 100.00"
    assert items[0]["amount"] == "INR 200.00"
    assert items[1]["quantity"] == "1"
    assert items[1]["amount"] == "INR 50.00"
    assert all(item["method"] == "relation.line_item.v1" for item in items)
    assert all(item["page"] == 1 and item["source"] == "native_text" for item in items)
    for item in items:
        box = item["bbox"]
        assert box["x"] >= 0 and box["y"] >= 0
        assert box["x"] + box["width"] <= 612.01
        assert box["y"] + box["height"] <= 792.01
    # The invoice total stays a scalar preset field, not a line item.
    assert all(item["description"] != "Total Amount" for item in items)

    # No table header means no line-item grouping.
    no_header = tmp_path / "no-header.pdf"
    _draw(no_header, _invoice_lines())
    assert extract_document(no_header, preset="invoice_receipt").line_items == []
    assert extract_document(path).line_items == []

    from pdf_field_lab.extraction import build_export

    exported = build_export(payload, {}, session_id="s1", generated_at="2026-12-29T00:00:00+00:00")
    assert len(exported["line_items"]) == 2


def test_multiline_label_value_and_negative_fixtures(tmp_path):
    multiline = tmp_path / "multiline.pdf"
    _draw(multiline, [
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
        "Invoice No:",
        "INV-2026-0042",
        "Email: accounts@example.com",
    ])
    report = extract_document(multiline)
    invoices = [v for v in report.values if v.entity_type == "invoice_number"]
    assert [v.normalized_value for v in invoices] == ["INV-2026-0042"]
    assert 0 <= invoices[0].bbox.x and invoices[0].bbox.x + invoices[0].bbox.width <= 612.01

    negatives = tmp_path / "negatives.pdf"
    _draw(negatives, [
        "This document has low quality placeholder text and no real values. Please review it carefully in the browser.",
        "Invoice No: N/A",
        "Date: 31/02/2026",
        "Total: TBD",
        "Phone: 12",
    ])
    assert extract_document(negatives).values == []
