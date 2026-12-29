import json
import os
import stat

import pytest

from pdf_field_lab import labels_store


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PDF_FIELD_LAB_EXTRACTION_LABEL_STORE", str(tmp_path / "labels"))
    return tmp_path / "labels"


def _payload(**overrides):
    base = {
        "source_sha256": "a" * 64,
        "document_family": "acme invoices",
        "scope": "family",
        "entity_type": "reference_id",
        "label": "Voucher ID",
        "predicted_raw": "VCH-9001",
        "predicted_normalized": "VCH-9001",
        "approved_value": "VCH-9001",
        "corrected": False,
        "page": 1,
        "bbox": {"x": 72.0, "y": 100.0, "width": 80.0, "height": 12.0},
        "source": "native_text",
        "method": "rule.identifier.v1",
    }
    base.update(overrides)
    return base


def test_example_is_local_deduplicated_and_exportable(store):
    first = labels_store.save_example(_payload(), reviewer="tester")
    again = labels_store.save_example(_payload(), reviewer="another")
    assert first["id"] == again["id"]
    assert len(labels_store.list_examples()) == 1
    assert labels_store.families() == ["acme invoices"]

    record = labels_store.list_examples()[0]
    assert record["source_sha256"] == "a" * 64
    assert record["document_family"] == "acme invoices"
    assert record["scope"] == "family"
    assert record["predicted_raw"] == record["approved_value"]

    directory_mode = stat.S_IMODE(os.stat(store).st_mode)
    file_mode = stat.S_IMODE(os.stat(store / "examples.jsonl").st_mode)
    assert directory_mode == 0o700
    assert file_mode == 0o600

    exported = labels_store.export_examples()
    assert exported["schema"] == labels_store.LABELS_SCHEMA
    assert exported["count"] == 1
    assert exported["examples"][0]["id"] == first["id"]
    lines = (store / "examples.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["label"] == "Voucher ID"


def test_validation_rejects_bad_examples_without_writing(store):
    bad_cases = [
        {"source_sha256": "not-a-hash"},
        {"document_family": "   "},
        {"scope": "global"},
        {"entity_type": "person"},
        {"approved_value": "  "},
        {"page": 0},
        {"source": "model"},
        {"label": "x" * 121},
    ]
    for overrides in bad_cases:
        with pytest.raises(ValueError):
            labels_store.save_example(_payload(**overrides), reviewer="tester")
    assert labels_store.list_examples() == []


def test_family_rules_only_use_family_scope_and_skip_conflicts(store):
    labels_store.save_example(_payload(), reviewer="tester")
    labels_store.save_example(
        _payload(label="Customer Code", entity_type="reference_id"), reviewer="tester")
    labels_store.save_example(
        _payload(label="Document Only", scope="document", entity_type="reference_id",
                 approved_value="DOC-1"),
        reviewer="tester",
    )
    assert labels_store.family_rules("acme invoices") == [
        {"label": "Customer Code", "entity_type": "reference_id"},
        {"label": "Voucher ID", "entity_type": "reference_id"},
    ]
    assert labels_store.family_rules("other family") == []
    assert labels_store.family_rules("") == []

    # A conflicting entity type for one label removes that label from rules.
    labels_store.save_example(
        _payload(label="Voucher ID", entity_type="invoice_number"), reviewer="tester")
    assert labels_store.family_rules("acme invoices") == [
        {"label": "Customer Code", "entity_type": "reference_id"},
    ]


def test_delete_is_explicit_and_export_reflects_it(store):
    first = labels_store.save_example(_payload(), reviewer="tester")
    second = labels_store.save_example(
        _payload(label="Order Ref", approved_value="ORD-2"), reviewer="tester")
    assert labels_store.delete_example(first["id"]) is True
    assert labels_store.delete_example(first["id"]) is False
    remaining = labels_store.list_examples()
    assert [item["id"] for item in remaining] == [second["id"]]
    assert labels_store.export_examples()["count"] == 1


def test_corrupted_lines_are_skipped(store):
    store.mkdir(parents=True, exist_ok=True)
    record = _payload()
    (store / "examples.jsonl").write_text(
        "not json\n" + json.dumps({"id": "ex-1", **record}) + "\n{}\n", encoding="utf-8")
    examples = labels_store.list_examples()
    assert [item["id"] for item in examples] == ["ex-1"]
