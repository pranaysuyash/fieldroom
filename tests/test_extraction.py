import hashlib
from pathlib import Path

from pdf_field_lab import extraction
from pdf_field_lab.analysis import analyze
from pdf_field_lab.extraction import extract_document


def _invoice_pdf(tmp_path: Path) -> Path:
    from reportlab.pdfgen import canvas

    path = tmp_path / "synthetic-invoice.pdf"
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
    return path


def _by_type(values, entity_type):
    return [value for value in values if value.entity_type == entity_type]


def test_extraction_contract_grounds_values_on_page_text(tmp_path):
    path = _invoice_pdf(tmp_path)
    report = extract_document(path)
    payload = report.as_dict()

    assert payload["schema"] == "pdf-field-lab.extraction.v1"
    assert payload["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert payload["backend_status"]["extraction_lane"] == "deterministic"
    assert payload["backend_status"]["model_used"] == "none"
    assert payload["pages"] == [{
        "page": 1, "text_chars": payload["pages"][0]["text_chars"],
        "strategy": "native_text", "status": "extracted",
        "value_count": len(report.values),
    }]
    assert payload["pages"][0]["text_chars"] >= 40

    by_type = {kind: _by_type(report.values, kind) for kind in extraction.ENTITY_TYPES}
    assert [value.normalized_value for value in by_type["invoice_number"]] == ["INV-2026-0042"]
    assert by_type["invoice_number"][0].label.lower().startswith("invoice")
    assert [value.normalized_value for value in by_type["receipt_number"]] == ["RCPT-7781"]
    assert [value.normalized_value for value in by_type["date"]] == ["2026-12-05"]
    assert [value.normalized_value for value in by_type["email"]] == ["accounts@example.com"]
    assert [value.normalized_value for value in by_type["phone"]] == ["+919876543210"]
    assert [value.normalized_value for value in by_type["amount"]] == ["INR 1250.50"]
    # The standalone GSTIN rule wins once; the label-anchored duplicate is dropped.
    assert [value.normalized_value for value in by_type["tax_id"]] == ["27ABCDE1234F1Z5"]

    ids = [value.id for value in report.values]
    assert len(ids) == len(set(ids))
    for value in report.values:
        assert value.page == 1
        assert value.source == "native_text"
        assert value.method.startswith("rule.")
        assert value.review_state == "suggested"
        assert value.raw_text in {
            "INV-2026-0042", "05/12/2026", "27ABCDE1234F1Z5",
            "accounts@example.com", "+91 98765 43210", "INR 1,250.50", "RCPT-7781",
        }
        assert value.bbox.x >= 0 and value.bbox.y >= 0
        assert value.bbox.x + value.bbox.width <= 612.01
        assert value.bbox.y + value.bbox.height <= 792.01
        assert value.bbox.width > 0 and value.bbox.height > 0
        assert 0.0 < value.confidence <= 1.0


def test_extraction_runs_independently_of_zero_logical_fields(tmp_path):
    path = _invoice_pdf(tmp_path)
    analysis_report = analyze(path, run_raster=False)
    assert analysis_report.logical_fields == []
    assert len(extract_document(path).values) >= 7


def test_text_poor_page_without_ocr_reports_explicit_support_state(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "blank.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()

    def _unavailable(path_, page_number, dpi=150, psm=6):
        raise ImportError("tesseract not installed")

    monkeypatch.setattr(extraction, "_ocr_page_words", _unavailable)
    report = extract_document(path)

    assert report.values == []
    assert report.pages[0]["status"] == "ocr-unavailable"
    assert report.pages[0]["strategy"] == "ocr"
    assert report.backend_status["unsupported_pages"] == "1"
    assert any("OCR is unavailable: ImportError" in warning for warning in report.warnings)


def test_text_poor_page_uses_ocr_fallback_with_ocr_source(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "scan-only.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        words = [
            {"text": "Invoice", "x0": 72.0, "top": 90.0, "x1": 110.0, "bottom": 102.0},
            {"text": "No:", "x0": 114.0, "top": 90.0, "x1": 136.0, "bottom": 102.0},
            {"text": "INV-55", "x0": 140.0, "top": 90.0, "x1": 190.0, "bottom": 102.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    report = extract_document(path)

    assert len(report.values) == 1
    value = report.values[0]
    assert value.entity_type == "invoice_number"
    assert value.normalized_value == "INV-55"
    assert value.source == "ocr"
    assert value.page == 1
    assert report.pages[0]["status"] == "extracted"
    assert report.backend_status["ocr_pages"] == "1"


def test_month_name_dates_and_currency_on_both_sides(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "dates-amounts.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Statement for the period of services and related charges shown below.")
    drawing.drawString(72, 700, "Issued on 7 December 2026")
    drawing.drawString(72, 682, "Opening date 2026-11-01")
    drawing.drawString(72, 664, "Balance due 450.00 USD")
    drawing.drawString(72, 646, "Fee Rs. 1,250")
    drawing.save()

    report = extract_document(path)
    dates = sorted(value.normalized_value for value in _by_type(report.values, "date"))
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))

    assert dates == ["2026-11-01", "2026-12-07"]
    assert amounts == ["INR 1250.00", "USD 450.00"]
    # No broad phone rule fires on plain dates or amounts.
    assert _by_type(report.values, "phone") == []


def test_amount_normalization_parses_european_decimal_commas(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "amounts-comma.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "Total TTC 104,90 EUR")
    drawing.drawString(72, 682, "Total HT 100,00 EUR")
    drawing.drawString(72, 664, "Unit price EUR 0,50")
    drawing.drawString(72, 646, "Fee INR 1,250.50")
    drawing.drawString(72, 628, "Late fee USD 2,400")
    drawing.save()

    report = extract_document(path)
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))

    assert "EUR 104.90" in amounts
    assert "EUR 100.00" in amounts
    assert "EUR 0.50" in amounts
    assert "INR 1250.50" in amounts
    assert "USD 2400.00" in amounts
    assert extraction._normalize_kind("amount", "EUR 104,90") == "EUR 104.90"
    assert extraction._normalize_kind("amount", "USD 1,250.50") == "USD 1250.50"
    assert extraction._normalize_kind("amount", "INR 2,400") == "INR 2400.00"


def test_vat_exemption_codes_are_not_tax_ids_and_vat_numbers_are_extracted(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "vat-siret.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "VATEX-EU-79-C")
    drawing.drawString(72, 682, "VATEX-EU-IC")
    drawing.drawString(72, 664, "N\u00b0 TVA intra : FR 11 123 456 782")
    drawing.drawString(72, 646, "SIRET : 12345678200077")
    drawing.save()

    report = extract_document(path)
    tax_ids = _by_type(report.values, "tax_id")

    assert sorted(value.normalized_value for value in tax_ids) == ["FR11123456782"]
    assert all("VATEX" not in value.raw_text for value in tax_ids)
    assert all("EX-EU" not in value.normalized_value for value in tax_ids)
    assert extraction._normalize_kind("tax_id", "FR 11 123 456 782") == "FR11123456782"


def test_siret_values_are_extracted_as_their_own_type(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "siret-only.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "SIRET : 12345678200077")
    drawing.drawString(72, 682, "SIRET : 98765432100029")
    drawing.drawString(72, 664, "SIRET : 12345678200077")
    drawing.drawString(72, 646, "SIREN : 552 100 554")
    drawing.drawString(72, 628, "SIREN : 552100554")
    drawing.drawString(72, 610, "SIRET : 552 100 554")
    drawing.drawString(72, 592, "VAT No: FR 11 123 456 782")
    drawing.save()

    report = extract_document(path)
    values = report.values
    sirets = _by_type(values, "siret")

    assert [value.normalized_value for value in _by_type(values, "tax_id")] == ["FR11123456782"]
    assert sorted(value.normalized_value for value in sirets) == [
        "12345678200077", "98765432100029"
    ]
    assert all(value.label == "SIRET" for value in sirets)
    assert all(value.method == "rule.siret.v1" for value in sirets)
    assert all(value.method != "rule.siren.v1" for value in values)
    assert all("552100554" not in (value.normalized_value or "") for value in values)
    assert "siret" in extraction.ENTITY_TYPES
    assert all(value.entity_type != "tax_id" for value in sirets)


def test_phone_normalization_keeps_leading_plus_for_international_numbers():
    import re

    match = re.search(r"(?P<value>\+91 98765 43210)", "Phone: +91 98765 43210")
    assert match is not None
    assert extraction._normalize_phone(match) == "+919876543210"
    assert extraction._normalize_kind("phone", "+91 98765 43210") == "+919876543210"
    assert extraction._normalize_kind("phone", "98765 43210") == "9876543210"


def test_french_invoice_number_label_finds_value_in_separate_block(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "invoice-number-blocks.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice document for services shown in this document.")
    drawing.drawString(72, 700, "FACTURE N\u00b0 :")
    drawing.drawString(260, 700, "F20260023")
    drawing.drawString(72, 682, "N\u00b0 DE FACTURE ASSOCI\u00c9E : F20260003")
    drawing.save()

    report = extract_document(path)
    numbers = _by_type(report.values, "invoice_number")

    assert [value.normalized_value for value in numbers] == ["F20260023"]
    assert numbers[0].method == "rule.identifier.invoice_number"

    # The existing VATEX guard keeps the exemption code out of tax_id values.
    assert all("VATEX" not in value.raw_text for value in _by_type(report.values, "tax_id"))


def test_month_name_date_with_space_before_comma_is_extracted(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "month-name-date.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice Date: August 3 , 2014")
    drawing.save()

    report = extract_document(path)
    assert [value.normalized_value for value in _by_type(report.values, "date")] == ["2014-08-03"]


def test_letters_only_tax_id_value_is_rejected(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "vat-sentence.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "** This is not a VAT invoice (Not to be used for payment remittance)")
    drawing.drawString(72, 702, "VAT No: FR 11 123 456 782")
    drawing.save()

    report = extract_document(path)
    assert [value.normalized_value for value in _by_type(report.values, "tax_id")] == ["FR11123456782"]


def test_account_number_reference_is_found_two_lines_below_its_label(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "account-number.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 700, "Account number:")
    drawing.drawString(72, 684, "Invoice Summary")
    drawing.drawString(72, 668, "296664039561")
    drawing.drawString(72, 650, "Invoice Number: 42183017")
    drawing.save()

    report = extract_document(path)
    assert [value.normalized_value for value in _by_type(report.values, "reference_id")] == ["296664039561"]
    assert [value.normalized_value for value in _by_type(report.values, "invoice_number")] == ["42183017"]


def test_tax_total_in_column_without_currency_token_is_extracted(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "column-total.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 740, "Invoice totals for services shown in this document.")
    drawing.drawString(330, 700, "TOTAL HT")
    drawing.drawString(410, 700, "TOTAL TVA")
    drawing.drawString(490, 700, "TOTAL TTC")
    drawing.drawString(330, 682, "100,00")
    drawing.drawString(420, 682, "4,90")
    drawing.drawString(490, 682, "104,90")
    drawing.drawString(72, 682, "Les reglements recus avant escompte.")
    drawing.save()

    report = extract_document(path)
    amounts = _by_type(report.values, "amount")

    assert [value.normalized_value for value in amounts] == ["4.90"]
    assert amounts[0].raw_text == "4,90"
    assert amounts[0].label == "TOTAL TVA"
    assert amounts[0].method == "rule.amount.column_total"


def test_duplicate_date_and_amount_values_are_suggested_once_per_page(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "duplicates.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice summary for services shown on this statement.")
    drawing.drawString(72, 700, "Invoice Date: 05/12/2026")
    drawing.drawString(72, 682, "Due Date: 05/12/2026")
    drawing.drawString(72, 664, "Service fee: USD 10.00")
    drawing.drawString(72, 646, "Total: USD 10.00")
    drawing.drawString(72, 628, "Other fee: USD 20.00")
    drawing.drawString(72, 610, "Email: accounts@example.com")
    drawing.drawString(72, 592, "Copy: accounts@example.com")
    drawing.save()

    report = extract_document(path)
    assert [value.normalized_value for value in _by_type(report.values, "date")] == ["2026-12-05"]
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))
    assert amounts == ["USD 10.00", "USD 20.00"]
    emails = sorted(value.normalized_value for value in _by_type(report.values, "email"))
    assert emails == ["accounts@example.com", "accounts@example.com"]


def test_currency_after_number_does_not_start_new_amount(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "currency-after-number.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "Remise 100,00 EUR 10,00")
    drawing.drawString(72, 682, "Total HT 100,00 EUR")
    drawing.drawString(72, 664, "Unit price EUR 0,50")
    drawing.save()

    report = extract_document(path)
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))

    assert amounts == ["EUR 0.50", "EUR 100.00"]
    assert all(value.raw_text != "EUR 10,00" for value in _by_type(report.values, "amount"))


def test_space_thousands_amounts_are_not_split_into_partial_numbers(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "space-thousands.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "Total HT 50 000 EUR")
    drawing.drawString(72, 682, "Total TTC 1 250 000 EUR")
    drawing.drawString(72, 664, "Remise 12 345,67 EUR")
    drawing.save()

    report = extract_document(path)
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))

    assert amounts == ["EUR 12345.67", "EUR 1250000.00", "EUR 50000.00"]
    assert all(value.raw_text != "000 EUR" for value in _by_type(report.values, "amount"))
    assert extraction._normalize_kind("amount", "EUR 50 000") == "EUR 50000.00"
    assert extraction._normalize_kind("amount", "EUR 1 250 000") == "EUR 1250000.00"


def test_default_ocr_uses_300_dpi_and_psm4(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "blank-scan.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()
    captured = {}

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        captured["dpi"] = dpi
        captured["psm"] = psm
        words = [
            {"text": "Invoice", "x0": 72.0, "top": 90.0, "x1": 110.0, "bottom": 102.0},
            {"text": "No:", "x0": 114.0, "top": 90.0, "x1": 136.0, "bottom": 102.0},
            {"text": "INV-77", "x0": 140.0, "top": 90.0, "x1": 190.0, "bottom": 102.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    report = extract_document(path)

    assert captured == {"dpi": 300, "psm": 4}
    assert [value.normalized_value for value in _by_type(report.values, "invoice_number")] == ["INV-77"]


def test_line_item_rows_skip_unit_prices_and_line_date(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "line-items.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 740, "D\u00e9signation Nombre P.U. HT Montant HT")
    drawing.drawString(72, 720, "le-tout-lyon.fr du 06/12/2022 45,93 \u20ac")
    drawing.drawString(72, 700, "Justificatif PDF 1 0,75 \u20ac 0,75 \u20ac")
    drawing.drawString(72, 680, "Justificatif Papier 0 3,50 \u20ac 0 \u20ac")
    drawing.drawString(72, 660, "Date : 28/11/2022")
    drawing.drawString(72, 640, "Total HT : 46,68 \u20ac")
    drawing.drawString(72, 620, "TVA 20% : 9,34 \u20ac")
    drawing.save()

    report = extract_document(path)
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))
    dates = [value.normalized_value for value in _by_type(report.values, "date")]

    assert amounts == ["EUR 46.68", "EUR 9.34"]
    assert dates == ["2022-11-28"]


def test_repeated_phone_numbers_are_suggested_once_per_page(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "repeated-phone.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Contact : 01 71 17 61 67")
    drawing.drawString(72, 700, "T\u00e9l : 01 71 17 61 67")
    drawing.save()

    report = extract_document(path)
    assert [value.normalized_value for value in _by_type(report.values, "phone")] == ["0171176167"]


def test_repeated_vat_numbers_are_suggested_once_per_page(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "repeated-vat.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "N\u00b0 TVA intra : FR 11 123 456 782")
    drawing.drawString(72, 682, "VAT No: FR 11 123 456 782")
    drawing.drawString(72, 664, "VAT No: FR 05 987 654 321")
    drawing.save()

    report = extract_document(path)
    tax_ids = _by_type(report.values, "tax_id")

    assert sorted(value.normalized_value for value in tax_ids) == [
        "FR05987654321", "FR11123456782"
    ]
    assert [value.normalized_value for value in tax_ids].count("FR11123456782") == 1


def test_amounts_in_deee_and_flat_penalty_context_are_skipped(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "amount-context-skip.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "Total HT 100,00 EUR")
    drawing.drawString(72, 682, "(BLU): DONT 0,50 EUR de DEEE")
    drawing.drawString(
        72, 664,
        "Indemnit\u00e9 forfaitaire pour frais de recouvrement en cas de retard de paiement : 40 \u20ac.",
    )
    drawing.save()

    report = extract_document(path)
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))

    assert amounts == ["EUR 100.00"]
    assert all(value.raw_text not in {"0,50 EUR", "40 \u20ac"} for value in _by_type(report.values, "amount"))


def test_emails_in_electronic_address_and_website_footer_lines_are_skipped(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "email-context-skip.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "CONTACT : M. CONTACT, 01 02 03 54 87, seller@seller.com")
    drawing.drawString(72, 682, "Contact: 01 01 25 45 87, buyer@buyer.com")
    drawing.drawString(72, 664, "Adresse electronique (EM) : other@seller.com")
    drawing.drawString(72, 646, "Adresse de facturation (EM) : billing@buyer.com")
    drawing.drawString(72, 628, "35 rue a moi, Ville Pays - footer@masociete.fr - www.masociete.fr - TVA FR32 123 456 789")
    drawing.save()

    report = extract_document(path)
    emails = sorted(value.normalized_value for value in _by_type(report.values, "email"))

    assert emails == ["buyer@buyer.com", "seller@seller.com"]


def test_vat_number_in_website_footer_line_is_skipped(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "vat-footer-skip.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "VAT No: FR 11 123 456 782")
    drawing.drawString(72, 682, "35 rue a moi, Ville Pays - footer@masociete.fr - www.masociete.fr - TVA : FR32 123 456 789")
    drawing.save()

    report = extract_document(path)
    tax_ids = _by_type(report.values, "tax_id")

    assert [value.normalized_value for value in tax_ids] == ["FR11123456782"]


def test_vat_number_in_legal_footer_line_without_website_is_skipped(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "vat-legal-footer-skip.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "N\u00b0 TVA intra : FR 11 123 456 782 Contact: 01 01 25 45 87, buyer@buyer.com")
    drawing.drawString(72, 700, "35 rue a moi, Ville Pays - footer@masociete.fr - TVA : FR32 123 456 789")
    drawing.save()

    report = extract_document(path)
    tax_ids = _by_type(report.values, "tax_id")

    assert [value.normalized_value for value in tax_ids] == ["FR11123456782"]


def test_amounts_in_share_capital_line_are_skipped(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "capital-skip.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Invoice totals for services shown in this document.")
    drawing.drawString(72, 700, "Total 100,00 EUR")
    drawing.drawString(72, 682, "FOURNISSEUR SARL au capital de 50 000 EUR - RCS 123 456 782")
    drawing.save()

    report = extract_document(path)
    amounts = _by_type(report.values, "amount")

    assert [value.normalized_value for value in amounts] == ["EUR 100.00"]


def test_ocr_bare_total_under_total_header_uses_page_currency(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "ocr-total.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        words = [
            {"text": "EUR", "x0": 72.0, "top": 60.0, "x1": 94.0, "bottom": 72.0},
            {"text": "TOTAL", "x0": 360.0, "top": 200.0, "x1": 390.0, "bottom": 212.0},
            {"text": "HT", "x0": 392.0, "top": 200.0, "x1": 406.0, "bottom": 212.0},
            {"text": "TOTAL", "x0": 411.0, "top": 200.0, "x1": 440.0, "bottom": 212.0},
            {"text": "TVA", "x0": 442.0, "top": 200.0, "x1": 460.0, "bottom": 212.0},
            {"text": "100,00", "x0": 368.0, "top": 218.0, "x1": 390.0, "bottom": 230.0},
            {"text": "4,90", "x0": 420.0, "top": 218.0, "x1": 436.0, "bottom": 230.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    report = extract_document(path)
    amounts = sorted(value.normalized_value for value in _by_type(report.values, "amount"))

    assert amounts == ["4.90", "EUR 100.00"]
    assert {value.method for value in _by_type(report.values, "amount")} == {
        "rule.amount.column_total", "rule.amount.ocr_total",
    }


def test_ocr_misaligned_tax_total_under_header_falls_back(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "ocr-tax-total.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        words = [
            {"text": "EUR", "x0": 72.0, "top": 60.0, "x1": 94.0, "bottom": 72.0},
            {"text": "TOTAL", "x0": 360.0, "top": 200.0, "x1": 390.0, "bottom": 212.0},
            {"text": "HT", "x0": 392.0, "top": 200.0, "x1": 406.0, "bottom": 212.0},
            {"text": "TOTAL", "x0": 411.0, "top": 200.0, "x1": 440.0, "bottom": 212.0},
            {"text": "TVA", "x0": 442.0, "top": 200.0, "x1": 460.0, "bottom": 212.0},
            {"text": "TOTAL", "x0": 520.0, "top": 200.0, "x1": 550.0, "bottom": 212.0},
            {"text": "TTC", "x0": 552.0, "top": 200.0, "x1": 570.0, "bottom": 212.0},
            {"text": "100,00", "x0": 365.0, "top": 218.0, "x1": 390.0, "bottom": 230.0},
            {"text": "4,90", "x0": 480.0, "top": 218.0, "x1": 496.0, "bottom": 230.0},
            {"text": "104,90", "x0": 530.0, "top": 218.0, "x1": 556.0, "bottom": 230.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    report = extract_document(path)
    amounts = sorted(_by_type(report.values, "amount"), key=lambda value: value.normalized_value)
    tax_totals = [value for value in amounts if value.method == "rule.amount.ocr_tax_total"]

    assert [value.normalized_value for value in tax_totals] == ["4.90"]
    assert tax_totals[0].raw_text == "4,90"
    assert tax_totals[0].label == "TOTAL TVA"


def test_page_currency_ignores_mixed_and_attached_currencies():
    def words(*texts):
        return [{"text": text} for text in texts]

    assert extraction._page_currency(words("EUR", "$4.00")) is None
    assert extraction._page_currency(words("EUR", "USD")) is None
    assert extraction._page_currency(words("$4.00", "$2.00")) == "USD"
    assert extraction._page_currency(words("100,00 €")) == "EUR"
    assert extraction._page_currency(words("sales@eur.com")) is None


def test_ocr_bare_total_skips_currency_on_multi_currency_page(tmp_path, monkeypatch):
    from reportlab.pdfgen import canvas

    path = tmp_path / "ocr-multi-currency.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.showPage()
    drawing.save()

    def _fake_ocr(path_, page_number, dpi=150, psm=6):
        words = [
            {"text": "EUR", "x0": 72.0, "top": 60.0, "x1": 94.0, "bottom": 72.0},
            {"text": "$4.00", "x0": 72.0, "top": 80.0, "x1": 110.0, "bottom": 92.0},
            {"text": "TOTAL", "x0": 360.0, "top": 200.0, "x1": 390.0, "bottom": 212.0},
            {"text": "HT", "x0": 392.0, "top": 200.0, "x1": 406.0, "bottom": 212.0},
            {"text": "100,00", "x0": 368.0, "top": 218.0, "x1": 390.0, "bottom": 230.0},
        ]
        return words, 612.0, 792.0

    monkeypatch.setattr(extraction, "_ocr_page_words", _fake_ocr)
    report = extract_document(path)
    fallback = [
        value for value in _by_type(report.values, "amount")
        if value.method == "rule.amount.ocr_total"
    ]

    assert [value.normalized_value for value in fallback] == ["100.00"]


def test_repeated_invoice_numbers_are_suggested_once_per_page(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "invoice-number-duplicates.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Facture n\u00b0 2022089083")
    drawing.drawString(72, 700, "Facture n\u00b0 2022089083 - Page 1/1")
    drawing.save()

    report = extract_document(path)
    numbers = _by_type(report.values, "invoice_number")

    assert [value.normalized_value for value in numbers] == ["2022089083"]
    assert numbers[0].method == "rule.identifier.invoice_number"


def test_french_dossier_number_is_extracted_as_reference_id(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "dossier-number.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Facture n\u00b0 2022089083")
    drawing.drawString(72, 700, "Num\u00e9ro de dossier : 365146 - ALEXINUX")
    drawing.save()

    report = extract_document(path)
    references = _by_type(report.values, "reference_id")

    assert [value.normalized_value for value in references] == ["365146"]
    assert references[0].raw_text == "365146"
    assert references[0].label == "Num\u00e9ro de dossier"
    assert references[0].method == "rule.identifier.reference_id"


def test_german_invoice_labels_extract_number_tax_id_and_buyer_reference(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "german-labels.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Rechnungsnummer RE-2026-1001")
    drawing.drawString(72, 700, "USt-IdNr.: DE123456789")
    drawing.drawString(72, 682, "K\u00e4uferreferenz 4500012345")
    drawing.save()

    report = extract_document(path)
    numbers = _by_type(report.values, "invoice_number")
    tax_ids = _by_type(report.values, "tax_id")
    references = _by_type(report.values, "reference_id")

    assert [value.normalized_value for value in numbers] == ["RE-2026-1001"]
    assert numbers[0].label == "Rechnungsnummer"
    assert [value.normalized_value for value in tax_ids] == ["DE123456789"]
    assert tax_ids[0].label == "USt-IdNr."
    assert [value.normalized_value for value in references] == ["4500012345"]
    assert references[0].label == "K\u00e4uferreferenz"


def test_german_label_ocr_variants_extract_tax_id_and_buyer_reference(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "german-ocr-labels.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "20095 Hamburg Kauferreferenz")
    drawing.drawString(72, 700, "4500012345")
    drawing.drawString(72, 682, "USt-ldNr.: DE123456789")
    drawing.save()

    report = extract_document(path)
    tax_ids = _by_type(report.values, "tax_id")
    references = _by_type(report.values, "reference_id")

    assert [value.normalized_value for value in tax_ids] == ["DE123456789"]
    assert [value.normalized_value for value in references] == ["4500012345"]


def test_german_dot_thousands_and_comma_decimal_amounts_are_normalized(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "german-amounts.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Nettobetrag 2.940,00")
    drawing.drawString(72, 700, "USt. 19,00 % auf 2.940,00 558,60")
    drawing.drawString(72, 682, "Gesamtbetrag EUR 3.498,60")
    drawing.drawString(72, 664, "Projektmanagement 6 Std. 110,00 660,00")
    drawing.save()

    report = extract_document(path)
    amounts = [value.normalized_value for value in _by_type(report.values, "amount")]

    assert extraction._normalize_kind("amount", "2.280,00") == "2280.00"
    assert amounts == ["2940.00", "558.60", "EUR 3498.60", "660.00"]


def test_plain_dossier_label_is_extracted_as_reference_id(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "dossier-label.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "Facture n\u00b0 2022089083")
    drawing.drawString(72, 700, "Dossier : 365146")
    drawing.drawString(72, 682, "Dossier n\u00b0 778899")
    drawing.save()

    report = extract_document(path)
    references = _by_type(report.values, "reference_id")

    assert [value.normalized_value for value in references] == ["365146", "778899"]
    assert [value.label for value in references] == ["Dossier", "Dossier"]
    assert all(value.method == "rule.identifier.reference_id" for value in references)


def test_french_purchase_order_reference_and_contact_line_phone(tmp_path):
    from reportlab.pdfgen import canvas

    path = tmp_path / "french-order-contact.pdf"
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(72, 720, "N\u00b0 BON DE COMMANDE : PO201925478")
    drawing.drawString(72, 700, "CONTACT : M. CONTACT, 01 02 03 54 87, seller@seller.com")
    drawing.drawString(72, 682, "Contact: 01 01 25 45 87, buyer@buyer.com")
    drawing.save()

    report = extract_document(path)
    assert [value.normalized_value for value in _by_type(report.values, "reference_id")] == ["PO201925478"]
    phones = sorted(value.normalized_value for value in _by_type(report.values, "phone"))
    assert phones == ["0101254587", "0102035487"]
