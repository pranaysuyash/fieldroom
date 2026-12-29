import hashlib
import json

from fastapi.testclient import TestClient

from pdf_field_lab.server import app


def _invoice_bytes() -> bytes:
    import io

    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    drawing = canvas.Canvas(buffer, pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    drawing.drawString(
        72, 760,
        "Tax invoice for services rendered during the billing period. Please keep this copy for your records.",
    )
    drawing.drawString(72, 732, "Invoice No: INV-2026-0042")
    drawing.drawString(72, 714, "Invoice Date: 05/12/2026")
    drawing.drawString(72, 696, "Email: accounts@example.com")
    drawing.drawString(72, 678, "Total Amount: INR 1,250.50")
    drawing.save()
    return buffer.getvalue()


INVOICE_BYTES = _invoice_bytes()


def _upload(client: TestClient, fresh: bool = True):
    suffix = "?fresh=true" if fresh else ""
    return client.post(
        f"/api/sessions{suffix}",
        files={"file": ("invoice.pdf", INVOICE_BYTES, "application/pdf")},
    )


def _value_by_type(payload, entity_type):
    return next(value for value in payload["values"] if value["entity_type"] == entity_type)


def test_session_payload_includes_extraction_without_fields():
    with TestClient(app) as client:
        response = _upload(client)
        assert response.status_code == 200
        session = response.json()
        extraction = session["extraction"]
        assert extraction["schema"] == "pdf-field-lab.extraction.v1"
        assert extraction["source_sha256"] == hashlib.sha256(INVOICE_BYTES).hexdigest()
        assert session["targets"] == []
        assert {value["entity_type"] for value in extraction["values"]} >= {
            "invoice_number", "date", "email", "amount",
        }
        assert all(value["review_state"] == "suggested" for value in extraction["values"])

        fetched = client.get(f"/api/sessions/{session['session_id']}/extraction")
        assert fetched.status_code == 200
        assert fetched.json()["source_sha256"] == extraction["source_sha256"]


def test_review_decisions_are_separate_from_predictions_and_exported():
    with TestClient(app) as client:
        session = _upload(client).json()
        session_id = session["session_id"]
        extraction = session["extraction"]
        email = _value_by_type(extraction, "email")
        date_value = _value_by_type(extraction, "date")
        invoice = _value_by_type(extraction, "invoice_number")
        amount = _value_by_type(extraction, "amount")

        accepted = client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": email["id"], "state": "accepted"},
        )
        assert accepted.status_code == 200
        accepted_payload = accepted.json()
        reviewed_email = next(v for v in accepted_payload["values"] if v["id"] == email["id"])
        assert reviewed_email["review_state"] == "accepted"
        assert reviewed_email["raw_text"] == email["raw_text"]
        assert reviewed_email["final_value"] == email["normalized_value"]

        corrected = client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": date_value["id"], "state": "corrected", "value": "2026-12-06"},
        )
        assert corrected.status_code == 200
        reviewed_date = next(v for v in corrected.json()["values"] if v["id"] == date_value["id"])
        assert reviewed_date["review_state"] == "corrected"
        assert reviewed_date["raw_text"] == date_value["raw_text"]
        assert reviewed_date["final_value"] == "2026-12-06"

        relabeled = client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": invoice["id"], "state": "accepted", "entity_type": "reference_id"},
        )
        assert relabeled.status_code == 200

        rejected = client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": amount["id"], "state": "rejected"},
        )
        assert rejected.status_code == 200
        rejected_amount = next(v for v in rejected.json()["values"] if v["id"] == amount["id"])
        assert rejected_amount["review_state"] == "rejected"
        assert rejected_amount["final_value"] is None

        exported = client.get(f"/api/sessions/{session_id}/extraction/export")
        assert exported.status_code == 200
        assert "attachment" in exported.headers["content-disposition"]
        export = exported.json()
        assert export["schema"] == "pdf-field-lab.extraction-export.v1"
        assert export["source_sha256"] == extraction["source_sha256"]
        assert export["extraction_schema"] == "pdf-field-lab.extraction.v1"
        exported_by_id = {item["id"]: item for item in export["values"]}
        assert exported_by_id[email["id"]]["final_value"] == email["normalized_value"]
        assert exported_by_id[email["id"]]["review_state"] == "accepted"
        assert exported_by_id[date_value["id"]]["final_value"] == "2026-12-06"
        assert exported_by_id[date_value["id"]]["corrected"] is True
        assert exported_by_id[invoice["id"]]["entity_type"] == "reference_id"
        assert exported_by_id[invoice["id"]]["detected_entity_type"] == "invoice_number"
        assert exported_by_id[amount["id"]]["final_value"] is None
        assert export["review_summary"]["accepted"] == 2
        assert export["review_summary"]["corrected"] == 1
        assert export["review_summary"]["rejected"] == 1
        assert all(item["bbox"] and item["page"] for item in export["values"])

        # Resuming the same source bytes keeps both extraction and review state.
        resumed = _upload(client, fresh=False).json()
        assert resumed["resumed"] is True
        assert resumed["session_id"] == session_id
        resumed_email = next(
            v for v in resumed["extraction"]["values"] if v["id"] == email["id"])
        assert resumed_email["review_state"] == "accepted"


def test_review_validation_rejects_bad_inputs():
    with TestClient(app) as client:
        session = _upload(client).json()
        session_id = session["session_id"]
        value = session["extraction"]["values"][0]

        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": "missing-id", "state": "accepted"},
        ).status_code == 404
        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": value["id"], "state": "approved"},
        ).status_code == 422
        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": value["id"], "state": "corrected"},
        ).status_code == 422
        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": value["id"], "state": "corrected", "value": "   "},
        ).status_code == 422
        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": value["id"], "state": "accepted", "value": "extra"},
        ).status_code == 422
        assert client.put(
            f"/api/sessions/{session_id}/extraction/review",
            json={"value_id": value["id"], "state": "accepted", "entity_type": "person"},
        ).status_code == 422

        unchanged = client.get(f"/api/sessions/{session_id}/extraction").json()
        assert unchanged["review_summary"]["suggested"] == len(unchanged["values"])
        assert all(v["review_state"] == "suggested" for v in unchanged["values"])


def test_missing_state_and_empty_extraction_are_explicit():
    with TestClient(app) as client:
        import io

        from reportlab.pdfgen import canvas

        buffer = io.BytesIO()
        canvas.Canvas(buffer, pagesize=(612, 792)).save()
        # Canvas with no explicit page still writes one blank page.
        blank = client.post(
            "/api/sessions?fresh=true",
            files={"file": ("blank.pdf", buffer.getvalue(), "application/pdf")},
        )
        if blank.status_code == 422:
            # reportlab omits a page when nothing was drawn; draw an empty page.
            buffer = io.BytesIO()
            drawing = canvas.Canvas(buffer, pagesize=(612, 792))
            drawing.showPage()
            drawing.save()
            blank = client.post(
                "/api/sessions?fresh=true",
                files={"file": ("blank.pdf", buffer.getvalue(), "application/pdf")},
            )
        assert blank.status_code == 200
        payload = blank.json()
        assert payload["extraction"]["values"] == []
        warnings = payload["extraction"]["warnings"]
        assert warnings, "blank page must report an explicit unsupported or empty state"
        assert "Extraction failed" not in json.dumps(payload["extraction"]["backend_status"])
