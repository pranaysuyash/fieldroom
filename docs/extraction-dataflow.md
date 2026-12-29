# Extraction data-flow, retention, and privacy contract

**Date:** 2026-12-29  
**Status:** S1 extraction lane, line items, manual region examples, and local approved-example store covered; model remains absent  
**Task:** `FFL-EXT-008`  
**Related:** [exploration record](exploration/2026-12-28-document-understanding-ner-and-extraction.md), [evaluation contract](extraction-evaluation.md), [quarantine policy](security-quarantine-policy.md), [open-items](open-items.md)

## Scope

This contract describes what data the extraction lane reads, writes, keeps, and
deletes in the local app. It covers the S1 deterministic lane:
`src/pdf_field_lab/extraction.py`, the session files written by
`src/pdf_field_lab/server.py`, the JSON/CSV export routes, and the local
approved-example store in `src/pdf_field_lab/labels_store.py` authorized by
`FFL-D-extraction-storage` (option B, 2026-12-28).

The product promise is local-first for the whole stack, not just the model
call. This document states the stack.

## Data flow

| Step | Input | Where it lives | Output | Egress |
|---|---|---|---|---|
| Upload | User-selected PDF | Copied to a UUID session directory under the OS temp dir (`pdf-field-lab-sessions`) | Source PDF, session metadata | None |
| Field analysis | Source PDF | Same session directory | `analysis.json`, `editable.pdf`, page PNGs, `manifest.json` | None |
| Extraction | Source PDF text layer or local OCR render | Same session directory | `extraction.json` (suggestions with page, bbox, raw/normalized text, method, source, confidence; optional preset states and grouped `line_items`) | None |
| Review decisions | One value review action | Same session directory | `extraction-reviews.json` (state, corrected value if any, reviewer attestation, timestamp) | None |
| Preset/family settings | Chosen preset name and optional family | `session.json` in the same session directory | Recomputed `extraction.json`; review decisions for surviving value IDs kept, removed IDs dropped | None |
| Approved examples (`FFL-EXT-005`) | Accepted or corrected value, or a manually drawn region with label/value/type + family + scope | Local user-only store `~/.fieldroom/extraction-labels/examples.jsonl` (override `PDF_FIELD_LAB_EXTRACTION_LABEL_STORE`) | Example record bound to source SHA-256 (`source: manual` for region capture); list/delete/export | None |
| Export | Extraction report + reviews | Response body only | Versioned JSON export (all values plus grouped `line_items`) or flat CSV (accepted/corrected rows only, formula-guarded) downloaded by the user | None |
| Cleanup | Session TTL sweep | Session directory removed | Audit event with session ID only; local example store is not removed by session cleanup | None |

No network call is made by the extraction lane. No model is loaded. OCR, when
available, runs through the locally installed Tesseract binary through
`pytesseract`.

## What is stored

### Derived extraction report (`extraction.json`)

Contains:

- schema version and source PDF SHA-256;
- page status entries: page number, text character count, strategy
  (`native_text`/`ocr`/`none`), status, and value count;
- suggested values: stable ID, entity type, raw text, normalized value,
  optional label, page, bbox in PDF points, source (`native_text`/`ocr`),
  rule method, non-authoritative confidence, initial review state
  (`suggested`), and optional `field_id` for preset values;
- optional `preset` section with explicit `found` / `not_found` / `ambiguous`
  field states and reasons, and optional `family` name;
- optional `line_items` grouped from repeated table rows after a
  description/qty/rate/amount header, with page, bbox, source, description,
  quantity, unit price, and amount (`relation.line_item.v1`);
- backend status and warnings.

Warnings contain page numbers, error class names, and counts only. They never
contain raw values or source text. The same rule applies to the shared audit
ledger (`rejections.jsonl` and related events).

### Review decisions (`extraction-reviews.json`)

Contains one entry per reviewed value ID:

- review state: `accepted`, `corrected`, `rejected`, `missing`, or reset to
  `suggested`;
- corrected value text only for `corrected`;
- optional relabeled entity type;
- reviewer name (operator attestation from `PDF_FIELD_LAB_REVIEWER`, not
  authentication) and UTC timestamp;
- no copy of the original prediction: predictions stay in `extraction.json`
  and are never rewritten by review.

The original source PDF is never modified.

### Approved example store (`FFL-EXT-005`)

The store is a single user-only file, `examples.jsonl`, under
`~/.fieldroom/extraction-labels` by default, or the directory named by
`PDF_FIELD_LAB_EXTRACTION_LABEL_STORE`. Directory mode is `0700`; file mode is
`0600`. Each record contains:

- example ID, creation time, reviewer attestation;
- source document SHA-256 and explicit document family;
- apply scope: `document` (this document only) or `family` (may become a family
  label rule for the same family);
- entity type, captured label, predicted raw/normalized text, approved value,
  and a `corrected` flag;
- page, optional bbox, source (`native_text`, `ocr`, or `manual`), and method
  (`manual.region.v1` for manual region capture);
- manual region capture stores an empty predicted value; the approved value and
  label come from the reviewer and stay separate from predictions.

Predictions and approved values stay separate fields. Identical examples are
deduplicated; the store is capped at 10,000 examples. Family rules are derived
on demand from `family`-scoped examples only; a label with conflicting entity
types in one family is skipped. Document-scoped examples never become rules.

## Retention and deletion

- Sessions live under the OS temporary directory and expire by the existing
  session TTL. Sessions that contain review candidates already receive the
  longer review TTL; extraction review files follow the same session directory
  lifetime.
- Deleting the session directory removes the source copy, derived analysis,
  extraction report, review decisions, and renders together. There is no
  separate persistent extraction store.
- "Start over" (`POST /api/sessions?fresh=true`) creates a new session instead
  of mutating the old one; the old session remains until its TTL.
- Approved examples survive session cleanup because they live in the separate
  local app-data store. Users can delete one example, export all examples, or
  delete the store directory. Session TTL cleanup does not remove the store.
- Downloaded JSON and CSV exports are ordinary user files outside the app's
  control. The exports contain source-derived values, so users should store or
  delete them accordingly.
- No backup, synchronization, or cloud copy exists for extraction data or the
  approved-example store.

## Egress statement

- Extraction: no egress. Native text comes from the local PDF; OCR uses a
  local binary.
- Review: local HTTP calls to the loopback app (`127.0.0.1`) only.
- Export: a local file download. The user chooses where to keep it.
- Approved examples: local HTTP calls to the loopback app only; the store is a
  local file with no network call.
- Models: none (`FFL-D-extraction-model` resolved 2026-12-28 as
  deterministic-only for now). A later model decision must state whether
  weights are downloaded and when; no document text may leave the machine
  without explicit opt-in.

## Logging rules

- Do not write raw extracted values, corrected text, source bytes, photos, or
  signatures to logs, receipts, tracked fixtures, or docs.
- Warnings and audit records use page numbers, entity types, value IDs, error
  class names, and counts.
- Tests and seed evaluations use synthetic documents only.
- `extraction.json` and `extraction-reviews.json` live in the temp session
  directory and are not logged or committed.
- The approved-example store is not logged or committed; exports are explicit
  user downloads.

## Local user labels (implemented 2026-12-28)

`FFL-D-extraction-storage` resolved as option B: a local user-only app-data
store with explicit delete/export/list and no encryption or backup in this
local slice. `FFL-EXT-005` collects accepted or corrected values and manual
region labels, each with an explicit family and apply scope. Manual region
capture draws a box on the page, takes label/value/type/scope, and saves
`source: manual` without a predicted value. `FFL-D-extraction-csv` resolved as
flat accepted/corrected rows with a formula-injection guard; JSON remains
canonical and carries grouped `line_items`.

## Known limits

- The temp directory may be included in OS-level backups or crash dumps. This
  is the same exposure as the existing session source and derived files.
- TTL cleanup depends on the server process running a sweep; the startup sweep
  and request-time sweeps are the existing mechanisms.
- If a user's machine is shared, local session files are readable by that
  user's account; the example store is restricted to the user (`0700`/`0600`)
  but is not encrypted at rest. File-system permissions for session files are
  left as the OS default.
- Tesseract is an optional external local binary; if it is missing, affected
  pages stay explicitly unsupported and no partial text is invented.
