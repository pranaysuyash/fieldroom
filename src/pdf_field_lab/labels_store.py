"""Local, review-first store for approved extraction examples.

Examples live in a user-only file under the local app-data directory
(``~/.fieldroom/extraction-labels`` by default, override with
``PDF_FIELD_LAB_EXTRACTION_LABEL_STORE``). Each example is bound to the source
document SHA-256 and an explicit document family. Predictions and approved
values stay separate. The store never logs raw values and never makes a network
call. Delete and export are explicit operations.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .extraction import ENTITY_TYPES

LABELS_SCHEMA = "pdf-field-lab.extraction-labels.v1"
FAMILY_SCOPES = ("document", "family")
MAX_EXAMPLES = 10000
MAX_TEXT = 4000

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def store_directory() -> Path:
    override = os.environ.get("PDF_FIELD_LAB_EXTRACTION_LABEL_STORE", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".fieldroom" / "extraction-labels"


def _examples_path() -> Path:
    return store_directory() / "examples.jsonl"


def _ensure_directory() -> None:
    directory = store_directory()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass


def list_examples() -> list[dict[str, Any]]:
    path = _examples_path()
    if not path.is_file():
        return []
    examples: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            examples.append(item)
    return examples


def _write_all(examples: list[dict[str, Any]]) -> None:
    _ensure_directory()
    path = _examples_path()
    temp = path.with_suffix(".jsonl.tmp")
    content = "".join(
        json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n" for item in examples)
    temp.write_text(content, encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)


def families() -> list[str]:
    return sorted({str(item.get("document_family", ""))
                   for item in list_examples() if item.get("document_family")})


def _clean_bbox(bbox: Any) -> dict[str, float] | None:
    if not isinstance(bbox, dict):
        return None
    try:
        return {
            "x": round(float(bbox["x"]), 3),
            "y": round(float(bbox["y"]), 3),
            "width": round(float(bbox["width"]), 3),
            "height": round(float(bbox["height"]), 3),
        }
    except (KeyError, TypeError, ValueError):
        return None


def save_example(payload: dict[str, Any], *, reviewer: str) -> dict[str, Any]:
    """Validate and store one approved example. Identical examples are reused."""
    source_sha256 = payload.get("source_sha256")
    if not isinstance(source_sha256, str) or not _SHA256.match(source_sha256):
        raise ValueError("source_sha256 must be a 64-character lowercase hex digest")
    family = payload.get("document_family")
    if not isinstance(family, str) or not family.strip() or len(family.strip()) > 80:
        raise ValueError("document_family must be a non-empty string of at most 80 characters")
    family = family.strip()
    scope = payload.get("scope")
    if scope not in FAMILY_SCOPES:
        raise ValueError(f"scope must be one of: {', '.join(FAMILY_SCOPES)}")
    entity_type = payload.get("entity_type")
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"entity_type must be one of: {', '.join(ENTITY_TYPES)}")
    label = payload.get("label") or ""
    if not isinstance(label, str) or len(label.strip()) > 120:
        raise ValueError("label must be a string of at most 120 characters")
    label = label.strip()
    approved_value = payload.get("approved_value")
    if not isinstance(approved_value, str) or not approved_value.strip():
        raise ValueError("approved_value must be a non-empty string")
    approved_value = approved_value.strip()
    if len(approved_value) > MAX_TEXT:
        raise ValueError("approved_value is too long")
    predicted_raw = str(payload.get("predicted_raw") or "")[:MAX_TEXT]
    predicted_normalized = payload.get("predicted_normalized")
    if predicted_normalized is not None:
        predicted_normalized = str(predicted_normalized)[:MAX_TEXT]
    try:
        page = int(payload.get("page", 1))
    except (TypeError, ValueError) as exc:
        raise ValueError("page must be a positive integer") from exc
    if page < 1:
        raise ValueError("page must be a positive integer")
    source = payload.get("source")
    if source not in {"native_text", "ocr", "manual"}:
        raise ValueError("source must be native_text, ocr, or manual")
    method = str(payload.get("method") or "")[:120]
    bbox = _clean_bbox(payload.get("bbox"))

    examples = list_examples()
    for existing in examples:
        if (
            existing.get("source_sha256") == source_sha256
            and existing.get("document_family") == family
            and existing.get("scope") == scope
            and existing.get("entity_type") == entity_type
            and existing.get("label") == label
            and existing.get("approved_value") == approved_value
            and existing.get("page") == page
        ):
            return existing
    if len(examples) >= MAX_EXAMPLES:
        raise ValueError("example store is full; delete examples before adding more")

    record: dict[str, Any] = {
        "id": f"ex-{uuid.uuid4().hex[:16]}",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reviewer": reviewer,
        "source_sha256": source_sha256,
        "document_family": family,
        "scope": scope,
        "entity_type": entity_type,
        "label": label,
        "predicted_raw": predicted_raw,
        "predicted_normalized": predicted_normalized,
        "approved_value": approved_value,
        "corrected": bool(payload.get("corrected")),
        "page": page,
        "bbox": bbox,
        "source": source,
        "method": method,
    }
    examples.append(record)
    _write_all(examples)
    return record


def delete_example(example_id: str) -> bool:
    examples = list_examples()
    kept = [item for item in examples if item.get("id") != example_id]
    if len(kept) == len(examples):
        return False
    _write_all(kept)
    return True


def export_examples() -> dict[str, Any]:
    examples = list_examples()
    return {
        "schema": LABELS_SCHEMA,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(examples),
        "examples": examples,
    }


def family_rules(document_family: str) -> list[dict[str, str]]:
    """Return transparent label→entity rules learned from family-scoped examples.

    A label that was saved with conflicting entity types in the same family is
    skipped instead of guessed. Document-scoped examples never become rules.
    """
    family = (document_family or "").strip()
    if not family:
        return []
    mapping: dict[str, dict[str, Any]] = {}
    for example in list_examples():
        if example.get("document_family") != family or example.get("scope") != "family":
            continue
        label = str(example.get("label") or "").strip()
        entity_type = example.get("entity_type")
        if not label or entity_type not in ENTITY_TYPES:
            continue
        key = label.lower()
        bucket = mapping.setdefault(key, {"label": label, "types": set()})
        bucket["types"].add(entity_type)
    rules = [
        {"label": bucket["label"], "entity_type": next(iter(bucket["types"]))}
        for bucket in mapping.values() if len(bucket["types"]) == 1
    ]
    return sorted(rules, key=lambda item: item["label"].lower())
