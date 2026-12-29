from pathlib import Path

from pdf_field_lab.extract_study import (
    SEEDED_ERRORS,
    build_study_invoice,
    record_template,
    score_study,
    seed_extraction_payload,
)
from pdf_field_lab.extraction import extract_document


def test_seeded_invoice_payload_has_three_plausible_wrong_values(tmp_path: Path):
    pdf_path = tmp_path / "seeded-error-invoice.pdf"
    build_study_invoice(pdf_path)
    extraction = extract_document(pdf_path).as_dict()
    original = {item["id"]: dict(item) for item in extraction["values"]}
    assert len(SEEDED_ERRORS) == 3

    patched, seeded = seed_extraction_payload(extraction)

    assert [item["key"] for item in seeded] == ["date", "amount", "invoice_number"]
    assert len({item["value_id"] for item in seeded}) == 3
    by_id = {item["id"]: item for item in patched["values"]}
    for spec, record in zip(SEEDED_ERRORS, seeded, strict=True):
        value = by_id[record["value_id"]]
        assert value["raw_text"] == spec["seeded_raw_text"]
        assert value["normalized_value"] == spec["seeded_normalized_value"]
        assert value["raw_text"] != original[value["id"]]["raw_text"]
        # The box and page stay on the true source line.
        assert value["bbox"] == original[value["id"]]["bbox"]
        assert value["page"] == original[value["id"]]["page"]
        assert record["true_raw_text"] == spec["true_raw_text"]
    # Other suggestions are untouched.
    untouched = set(original) - {item["value_id"] for item in seeded}
    for value_id in untouched:
        assert by_id[value_id] == original[value_id]
    # The original payload is not mutated.
    assert extraction["values"][0]["raw_text"] == original[extraction["values"][0]["id"]]["raw_text"]

    try:
        seed_extraction_payload(patched)
    except ValueError as exc:
        assert "unseeded" in str(exc)
    else:
        raise AssertionError("seeding the same payload twice must fail")


def _write_study(tmp_path: Path, reviews: dict):
    import json

    key = {
        "schema": "pdf-field-lab.seeded-error-study.v1",
        "reviewer": "tester",
        "session_id": "a" * 32,
        "source_sha256": "b" * 64,
        "seeded_errors": [
            {"key": "date", "entity_type": "date", "value_id": "v-date"},
            {"key": "amount", "entity_type": "amount", "value_id": "v-amount"},
            {"key": "invoice_number", "entity_type": "invoice_number", "value_id": "v-inv"},
        ],
    }
    record = record_template(key, started_at="2026-12-29T10:00:00+00:00")
    record["reviewer"] = "tester"
    record["outcomes"][0]["remediation"] = "caught by page check"
    key_path = tmp_path / "study-key.json"
    record_path = tmp_path / "study-record.json"
    key_path.write_text(json.dumps(key), encoding="utf-8")
    record_path.write_text(json.dumps(record), encoding="utf-8")
    session_dir = tmp_path / "session"
    session_dir.mkdir(exist_ok=True)
    (session_dir / "extraction-reviews.json").write_text(
        json.dumps(reviews), encoding="utf-8")
    return key_path, record_path, session_dir


def test_study_score_reads_persisted_states_and_remediation(tmp_path: Path):
    key_path, record_path, session_dir = _write_study(tmp_path, {
        "v-date": {"state": "corrected", "recorded_at": "2026-12-29T10:01:00+00:00"},
        "v-amount": {"state": "accepted", "recorded_at": "2026-12-29T10:02:00+00:00"},
        "v-inv": {"state": "rejected", "recorded_at": "2026-12-29T10:03:00+00:00"},
    })
    result = score_study(key_path, record_path, session_dir=session_dir)

    assert result["seeded"] == 3
    assert result["detected"] == 2
    assert result["accepted_unchanged"] == 1
    assert result["unreviewed"] == 0
    assert result["detection_rate"] == 0.6667
    assert result["review_seconds"] == 180
    assert result["review_ended_at"].startswith("2026-12-29T10:03:00")
    assert result["outcomes"][1]["detected"] is False
    assert result["misses_missing_remediation"] == ["amount"]
    assert result["ready_for_closure"] is False


def test_study_score_flags_unreviewed_values_and_ready_closure(tmp_path: Path):
    import json

    key_path, record_path, session_dir = _write_study(tmp_path, {
        "v-date": {"state": "corrected", "recorded_at": "2026-12-29T10:01:00+00:00"},
        "v-amount": {"state": "accepted", "recorded_at": "2026-12-29T10:02:00+00:00"},
        "v-inv": {"state": "missing", "recorded_at": "2026-12-29T10:03:00+00:00"},
    })
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["outcomes"][1]["remediation"] = "add a warning next to totals"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    result = score_study(key_path, record_path, session_dir=session_dir)
    assert result["detection_rate"] == 0.6667
    assert result["misses_missing_remediation"] == []
    assert result["ready_for_closure"] is True

    key_path, record_path, session_dir = _write_study(tmp_path, {
        "v-date": {"state": "corrected", "recorded_at": "2026-12-29T10:01:00+00:00"},
    })
    result = score_study(key_path, record_path, session_dir=session_dir)
    assert result["unreviewed"] == 2
    assert result["detected"] == 1
    assert result["detection_rate"] == 0.3333
    assert result["misses_missing_remediation"] == ["amount", "invoice_number"]
    assert result["ready_for_closure"] is False
