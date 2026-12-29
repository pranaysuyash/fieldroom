import csv
import hashlib
import io

import pytest
from fastapi.testclient import TestClient

from pdf_field_lab import labels_store
from pdf_field_lab.server import app


def _pdf(lines: list[str]) -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    drawing = canvas.Canvas(buffer, pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    y = 760
    for line in lines:
        drawing.drawString(72, y, line)
        y -= 18
    drawing.save()
    return buffer.getvalue()


INVOICE_BYTES = _pdf([
    "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
    "Invoice No: INV-2026-0042",
    "Invoice Date: 05/12/2026",
    "Seller Name: Acme Supplies",
    "Email: accounts@example.com",
    "Total Amount: INR 1,250.50",
])

VOUCHER_BYTES = _pdf([
    "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
    "Voucher ID: VCH-9001",
    "Email: accounts@example.com",
])


@pytest.fixture()
def label_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PDF_FIELD_LAB_EXTRACTION_LABEL_STORE", str(tmp_path / "labels"))
    return tmp_path / "labels"


def _upload(client: TestClient, data: bytes = INVOICE_BYTES, filename: str = "invoice.pdf"):
    response = client.post(
        "/api/sessions?fresh=true",
        files={"file": (filename, data, "application/pdf")},
    )
    assert response.status_code == 200
    return response.json()


def _value(payload, entity_type):
    return next(v for v in payload["values"] if v["entity_type"] == entity_type)


def test_extraction_settings_recompute_preset_and_preserve_reviews(label_store):
    with TestClient(app) as client:
        session = _upload(client)
        session_id = session["session_id"]
        email = _value(session["extraction"], "email")
        amount = _value(session["extraction"], "amount")

        accepted = client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": email["id"], "state": "accepted"},
        )
        assert accepted.status_code == 200

        applied = client.put(
            f"/api/sessions/{session_id}/extraction/settings",
            json={"preset": "invoice_receipt", "family": "acme invoices"},
        )
        assert applied.status_code == 200
        extraction = applied.json()
        assert extraction["preset"]["name"] == "invoice_receipt"
        assert extraction["backend_status"]["preset"] == "invoice_receipt"
        assert extraction["backend_status"]["family"] == "acme invoices"
        fields = {field["field_id"]: field for field in extraction["preset"]["fields"]}
        assert fields["total_amount"]["status"] == "found"
        assert amount["id"] in fields["total_amount"]["value_ids"]
        assert fields["seller_name"]["status"] == "found"
        seller_value = next(v for v in extraction["values"]
                            if v["id"] == fields["seller_name"]["value_ids"][0])
        assert seller_value["entity_type"] == "name"
        assert seller_value["field_id"] == "seller_name"
        assert _value(extraction, "email")["review_state"] == "accepted"

        cleared = client.put(
            f"/api/sessions/{session_id}/extraction/settings",
            json={"preset": None, "family": ""},
        )
        assert cleared.status_code == 200
        cleared_payload = cleared.json()
        assert cleared_payload["preset"] is None
        assert cleared_payload["backend_status"]["family"] == "none"
        assert all(not value["id"].startswith("preset-") for value in cleared_payload["values"])
        assert _value(cleared_payload, "email")["review_state"] == "accepted"

        assert client.put(
            f"/api/sessions/{session_id}/extraction/settings",
            json={"preset": "unknown"},
        ).status_code == 422
        assert client.put(
            f"/api/sessions/{session_id}/extraction/settings",
            json={"family": "x" * 81},
        ).status_code == 422


def test_settings_apply_family_rules_from_saved_examples(label_store):
    with TestClient(app) as client:
        session = _upload(client, VOUCHER_BYTES, "voucher.pdf")
        session_id = session["session_id"]
        sha = hashlib.sha256(VOUCHER_BYTES).hexdigest()
        labels_store.save_example({
            "source_sha256": sha, "document_family": "acme invoices", "scope": "family",
            "entity_type": "reference_id", "label": "Voucher ID", "approved_value": "VCH-9001",
            "page": 1, "source": "native_text", "method": "rule.identifier.v1",
        }, reviewer="tester")

        applied = client.put(
            f"/api/sessions/{session_id}/extraction/settings",
            json={"family": "acme invoices"},
        )
        assert applied.status_code == 200
        family_values = [v for v in applied.json()["values"]
                         if v["method"] == "family.rule.v1"]
        assert len(family_values) == 1
        assert family_values[0]["id"].startswith("family-1-")
        assert family_values[0]["normalized_value"] == "VCH-9001"
        assert applied.json()["backend_status"]["family_rule_count"] == "1"


def test_labels_api_requires_approved_value_and_supports_list_export_delete(label_store):
    with TestClient(app) as client:
        session = _upload(client)
        session_id = session["session_id"]
        email = _value(session["extraction"], "email")

        blocked = client.post("/api/extraction-labels", json={
            "session_id": session_id, "value_id": email["id"],
            "family": "acme invoices", "scope": "document",
        })
        assert blocked.status_code == 409

        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": email["id"], "state": "accepted"},
        ).status_code == 200

        saved = client.post("/api/extraction-labels", json={
            "session_id": session_id, "value_id": email["id"],
            "family": "acme invoices", "scope": "family",
        })
        assert saved.status_code == 200
        example = saved.json()["example"]
        assert example["entity_type"] == "email"
        assert example["label"] == "email"
        assert example["approved_value"] == email["normalized_value"]
        assert example["document_family"] == "acme invoices"
        assert example["scope"] == "family"

        duplicate = client.post("/api/extraction-labels", json={
            "session_id": session_id, "value_id": email["id"],
            "family": "acme invoices", "scope": "family",
        })
        assert duplicate.status_code == 200
        assert duplicate.json()["example"]["id"] == example["id"]
        assert duplicate.json()["count"] == 1

        assert client.post("/api/extraction-labels", json={
            "session_id": session_id, "value_id": email["id"],
            "family": "acme invoices", "scope": "global",
        }).status_code == 422
        assert client.post("/api/extraction-labels", json={
            "session_id": "missing", "value_id": email["id"],
            "family": "acme invoices", "scope": "document",
        }).status_code == 404

        listed = client.get("/api/extraction-labels")
        assert listed.status_code == 200
        assert listed.json()["count"] == 1
        assert listed.json()["families"] == ["acme invoices"]

        exported = client.get("/api/extraction-labels/export")
        assert exported.status_code == 200
        assert "attachment" in exported.headers["content-disposition"]
        assert exported.json()["count"] == 1
        assert exported.json()["examples"][0]["id"] == example["id"]

        deleted = client.delete(f"/api/extraction-labels/{example['id']}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.delete(f"/api/extraction-labels/{example['id']}").status_code == 404
        assert client.get("/api/extraction-labels").json()["count"] == 0


def test_manual_region_label_saves_source_manual_and_becomes_family_rule(label_store):
    with TestClient(app) as client:
        session = _upload(client, VOUCHER_BYTES, "voucher.pdf")
        session_id = session["session_id"]
        saved = client.post("/api/extraction-labels", json={
            "session_id": session_id,
            "family": "acme invoices",
            "scope": "family",
            "label": "Voucher ID",
            "approved_value": "VCH-9001",
            "entity_type": "reference_id",
            "page": 1,
            "bbox": {"x": 72.0, "y": 100.0, "width": 120.0, "height": 14.0},
        })
        assert saved.status_code == 200
        example = saved.json()["example"]
        assert example["source"] == "manual"
        assert example["method"] == "manual.region.v1"
        assert example["label"] == "Voucher ID"
        assert example["approved_value"] == "VCH-9001"
        assert example["scope"] == "family"
        assert example["source_sha256"] == hashlib.sha256(VOUCHER_BYTES).hexdigest()

        # Applying the matching family in the browser flow triggers the rule.
        applied = client.put(
            f"/api/sessions/{session_id}/extraction/settings",
            json={"family": "acme invoices"},
        )
        assert applied.status_code == 200
        family_values = [v for v in applied.json()["values"]
                         if v["method"] == "family.rule.v1"]
        assert len(family_values) == 1
        assert family_values[0]["normalized_value"] == "VCH-9001"

        # Manual examples still require the core fields.
        assert client.post("/api/extraction-labels", json={
            "session_id": session_id, "family": "acme invoices", "scope": "document",
            "label": "Voucher ID", "approved_value": "VCH-9001",
            "entity_type": "person", "page": 1,
        }).status_code == 422
        assert client.post("/api/extraction-labels", json={
            "session_id": session_id, "family": "", "scope": "document",
            "label": "Voucher ID", "approved_value": "VCH-9001",
            "entity_type": "reference_id", "page": 1,
        }).status_code == 422


def test_csv_export_is_flat_accepted_corrected_only_and_guards_formulas(label_store):
    with TestClient(app) as client:
        session = _upload(client)
        session_id = session["session_id"]
        email = _value(session["extraction"], "email")
        date_value = _value(session["extraction"], "date")
        amount = _value(session["extraction"], "amount")

        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": email["id"], "state": "accepted"},
        ).status_code == 200
        corrected = client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": date_value["id"], "state": "corrected", "value": "=1+1"},
        )
        assert corrected.status_code == 200
        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": amount["id"], "state": "rejected"},
        ).status_code == 200

        response = client.get(f"/api/sessions/{session_id}/extraction/export.csv")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/csv")
        assert "attachment" in response.headers["content-disposition"]
        rows = list(csv.DictReader(io.StringIO(response.text)))
        assert len(rows) == 2
        assert {row["value_id"] for row in rows} == {email["id"], date_value["id"]}
        assert all(row["review_state"] in {"accepted", "corrected"} for row in rows)
        by_id = {row["value_id"]: row for row in rows}
        assert by_id[email["id"]]["final_value"] == email["normalized_value"]
        assert by_id[email["id"]]["raw_text"] == email["raw_text"]
        assert by_id[email["id"]]["page"] == "1"
        assert float(by_id[email["id"]]["bbox_width"]) > 0
        assert by_id[date_value["id"]]["final_value"] == "'=1+1"
        assert by_id[date_value["id"]]["raw_text"] == date_value["raw_text"]
        assert by_id[date_value["id"]]["review_state"] == "corrected"
