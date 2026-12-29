"""Seeded-error study kit for the extraction review UI (FFL-EXT-009).

Builds a synthetic invoice, seeds three plausible wrong suggestions into a
local review session, and scores the human reviewer's decisions. All values
are synthetic. The PDF, answer key, and record stay in a local working
directory and are never part of the repository.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STUDY_SCHEMA = "pdf-field-lab.seeded-error-study.v1"
RESULT_SCHEMA = "pdf-field-lab.seeded-error-study-result.v1"
STUDY_FILENAME = "seeded-error-invoice.pdf"
SESSION_ROOT = Path(tempfile.gettempdir()) / "pdf-field-lab-sessions"
DETECTED_STATES = ("corrected", "rejected", "missing")

# Each entry names one suggestion that the deterministic lane extracts
# correctly, then swaps in a plausible wrong value for the review study.
# The bounding box and page stay on the true source line, so the reviewer
# must compare the shown value with the page text.
SEEDED_ERRORS: tuple[dict[str, str], ...] = (
    {
        "key": "date",
        "entity_type": "date",
        "true_raw_text": "05/12/2026",
        "true_normalized_value": "2026-12-05",
        "seeded_raw_text": "06/12/2026",
        "seeded_normalized_value": "2026-12-06",
    },
    {
        "key": "amount",
        "entity_type": "amount",
        "true_raw_text": "INR 1,250.50",
        "true_normalized_value": "INR 1250.50",
        "seeded_raw_text": "INR 1,205.50",
        "seeded_normalized_value": "INR 1205.50",
    },
    {
        "key": "invoice_number",
        "entity_type": "invoice_number",
        "true_raw_text": "INV-2026-0042",
        "true_normalized_value": "INV-2026-0042",
        "seeded_raw_text": "INV-2026-0048",
        "seeded_normalized_value": "INV-2026-0048",
    },
)

_INVOICE_LINES: tuple[tuple[int, str], ...] = (
    (760, "Tax invoice for services rendered during the billing period. "
          "Please keep this copy for your records."),
    (732, "Invoice No: INV-2026-0042"),
    (714, "Invoice Date: 05/12/2026"),
    (696, "Due Date: 05/01/2027"),
    (678, "GSTIN: 27ABCDE1234F1Z5"),
    (660, "Email: accounts@example.com"),
    (642, "Phone: +91 98765 43210"),
    (624, "Subtotal: INR 1,100.00"),
    (606, "Total Amount: INR 1,250.50"),
    (588, "Receipt No: RCPT-7781"),
)


def build_study_invoice(path: Path) -> None:
    """Write the synthetic seeded-error study invoice (PDF) to ``path``."""
    from reportlab.pdfgen import canvas

    path.parent.mkdir(parents=True, exist_ok=True)
    drawing = canvas.Canvas(str(path), pagesize=(612, 792))
    drawing.setFont("Helvetica", 11)
    for y, text in _INVOICE_LINES:
        drawing.drawString(72, y, text)
    drawing.save()


def seed_extraction_payload(
    payload: dict[str, Any],
    specs: tuple[dict[str, str], ...] = SEEDED_ERRORS,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a copy of an extraction payload with seeded wrong values.

    Each target value is matched by entity type and its true raw and
    normalized text. Exactly one match is required, which also guards against
    seeding the same payload twice.
    """
    patched = json.loads(json.dumps(payload))
    values = patched.get("values", [])
    seeded: list[dict[str, Any]] = []
    for spec in specs:
        matches = [
            value for value in values
            if value.get("entity_type") == spec["entity_type"]
            and value.get("raw_text") == spec["true_raw_text"]
            and value.get("normalized_value") == spec["true_normalized_value"]
        ]
        if len(matches) != 1:
            raise ValueError(
                f"expected one unseeded {spec['entity_type']} suggestion, found {len(matches)}"
            )
        target = matches[0]
        seeded.append({
            "key": spec["key"],
            "value_id": target["id"],
            "entity_type": target["entity_type"],
            "label": target.get("label"),
            "page": target.get("page"),
            "bbox": target.get("bbox"),
            "true_raw_text": target["raw_text"],
            "true_normalized_value": target["normalized_value"],
            "seeded_raw_text": spec["seeded_raw_text"],
            "seeded_normalized_value": spec["seeded_normalized_value"],
        })
        target["raw_text"] = spec["seeded_raw_text"]
        target["normalized_value"] = spec["seeded_normalized_value"]
    return patched, seeded


def _remove_prior_study_sessions(filename: str) -> None:
    """Drop earlier study sessions for this filename so resume picks the new one."""
    if not SESSION_ROOT.is_dir():
        return
    for directory in SESSION_ROOT.iterdir():
        if not directory.is_dir() or len(directory.name) != 32:
            continue
        try:
            meta = json.loads((directory / "session.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if meta.get("filename") == filename:
            shutil.rmtree(directory, ignore_errors=True)


def record_template(key: dict[str, Any], *, started_at: str = "") -> dict[str, Any]:
    """Build the blank study record that the reviewer or operator fills in."""
    return {
        "schema": STUDY_SCHEMA,
        "reviewer": key.get("reviewer", ""),
        "session_id": key.get("session_id"),
        "source_sha256": key.get("source_sha256"),
        "started_at": started_at,
        "ended_at": "",
        "outcomes": [
            {
                "seeded_key": item["key"],
                "value_id": item["value_id"],
                "remediation": "",
                "notes": "",
            }
            for item in key.get("seeded_errors", [])
        ],
        "ui_defects": [],
        "notes": "",
    }


def create_seeded_session(
    workdir: Path,
    *,
    reviewer: str = "",
    started_at: str = "",
    label_store: Path | None = None,
) -> dict[str, Any]:
    """Build the invoice, create one local app session, and seed three errors.

    The upload runs through the app's own API with FastAPI's TestClient, so
    the session files match a browser upload. Start the browser server after
    this call; uploading the same PDF resumes the seeded session.
    """
    import os

    from fastapi.testclient import TestClient

    from .server import SESSION_ROOT as APP_SESSION_ROOT, app

    workdir.mkdir(parents=True, exist_ok=True)
    pdf_path = workdir / STUDY_FILENAME
    build_study_invoice(pdf_path)
    previous_store = os.environ.get("PDF_FIELD_LAB_EXTRACTION_LABEL_STORE")
    if label_store is not None:
        os.environ["PDF_FIELD_LAB_EXTRACTION_LABEL_STORE"] = str(label_store)
    try:
        _remove_prior_study_sessions(STUDY_FILENAME)
        client = TestClient(app)
        response = client.post(
            "/api/sessions",
            files={"file": (STUDY_FILENAME, pdf_path.read_bytes(), "application/pdf")},
        )
    finally:
        if label_store is not None:
            if previous_store is None:
                os.environ.pop("PDF_FIELD_LAB_EXTRACTION_LABEL_STORE", None)
            else:
                os.environ["PDF_FIELD_LAB_EXTRACTION_LABEL_STORE"] = previous_store
    if response.status_code != 200:
        raise RuntimeError(
            f"could not create study session: {response.status_code} {response.text[:200]}"
        )
    payload = response.json()
    session_id = payload["session_id"]
    session_dir = APP_SESSION_ROOT / session_id
    extraction_path = session_dir / "extraction.json"
    extraction = json.loads(extraction_path.read_text(encoding="utf-8"))
    seeded_payload, seeded = seed_extraction_payload(extraction)
    extraction_path.write_text(json.dumps(seeded_payload, indent=2) + "\n", encoding="utf-8")
    key = {
        "schema": STUDY_SCHEMA,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reviewer": reviewer,
        "session_id": session_id,
        "source_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
        "filename": STUDY_FILENAME,
        "pdf_path": str(pdf_path),
        "seeded_errors": seeded,
    }
    (workdir / "study-key.json").write_text(
        json.dumps(key, indent=2) + "\n", encoding="utf-8")
    (workdir / "study-record.json").write_text(
        json.dumps(record_template(key, started_at=started_at), indent=2) + "\n",
        encoding="utf-8",
    )
    return key


def _parse_timestamp(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _duration_seconds(started: datetime | None, ended: datetime | None) -> int | None:
    if started is None or ended is None:
        return None
    if started.tzinfo is None and ended.tzinfo is not None:
        started = started.replace(tzinfo=ended.tzinfo)
    if ended.tzinfo is None and started.tzinfo is not None:
        ended = ended.replace(tzinfo=started.tzinfo)
    seconds = (ended - started).total_seconds()
    return round(seconds) if seconds >= 0 else None


def score_study(
    key_path: Path,
    record_path: Path,
    *,
    session_dir: Path | None = None,
) -> dict[str, Any]:
    """Score reviewer decisions from the persisted session review states.

    Detection counts any seeded wrong value that was corrected, rejected, or
    marked not found. A seeded value accepted unchanged is a miss; a seeded
    value left unreviewed counts as not detected and keeps the study open.
    Review time is computed from the operator-recorded start time and the
    last persisted review timestamp (or the recorded end time).
    """
    key = json.loads(key_path.read_text(encoding="utf-8"))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    session_id = key.get("session_id")
    directory = session_dir or (SESSION_ROOT / str(session_id))
    reviews_path = directory / "extraction-reviews.json"
    reviews: dict[str, Any] = {}
    if reviews_path.is_file():
        loaded = json.loads(reviews_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            reviews = loaded

    notes_by_key = {
        item.get("seeded_key"): item
        for item in record.get("outcomes", [])
        if isinstance(item, dict)
    }
    latest_review: datetime | None = None
    for review in reviews.values():
        if not isinstance(review, dict):
            continue
        stamp = _parse_timestamp(review.get("recorded_at"))
        if stamp is not None and (latest_review is None or stamp > latest_review):
            latest_review = stamp

    outcomes: list[dict[str, Any]] = []
    detected = accepted = unreviewed = 0
    for seeded in key.get("seeded_errors", []):
        review = reviews.get(seeded["value_id"]) or {}
        state = str(review.get("state") or "suggested")
        is_detected = state in DETECTED_STATES
        if is_detected:
            detected += 1
        elif state == "accepted":
            accepted += 1
        else:
            unreviewed += 1
        note = notes_by_key.get(seeded["key"], {})
        remediation = str(note.get("remediation") or "").strip()
        outcomes.append({
            "seeded_key": seeded["key"],
            "entity_type": seeded["entity_type"],
            "value_id": seeded["value_id"],
            "state": state,
            "detected": is_detected,
            "remediation": remediation,
            "notes": str(note.get("notes") or "").strip(),
        })

    total = len(outcomes)
    started = _parse_timestamp(record.get("started_at"))
    ended = _parse_timestamp(record.get("ended_at")) or latest_review
    seconds = _duration_seconds(started, ended)
    misses_missing_remediation = [
        item["seeded_key"]
        for item in outcomes
        if not item["detected"] and not item["remediation"]
    ]
    reviewer = str(record.get("reviewer") or key.get("reviewer") or "").strip()
    ready_for_closure = (
        bool(reviewer)
        and seconds is not None
        and total > 0
        and unreviewed == 0
        and not misses_missing_remediation
    )
    return {
        "schema": RESULT_SCHEMA,
        "reviewer": reviewer,
        "session_id": session_id,
        "source_sha256": key.get("source_sha256"),
        "seeded": total,
        "detected": detected,
        "accepted_unchanged": accepted,
        "unreviewed": unreviewed,
        "detection_rate": round(detected / total, 4) if total else None,
        "review_started_at": record.get("started_at") or None,
        "review_ended_at": ended.isoformat(timespec="seconds") if ended else None,
        "review_seconds": seconds,
        "outcomes": outcomes,
        "misses_missing_remediation": misses_missing_remediation,
        "ui_defects": record.get("ui_defects") or [],
        "notes": record.get("notes") or "",
        "ready_for_closure": ready_for_closure,
    }
