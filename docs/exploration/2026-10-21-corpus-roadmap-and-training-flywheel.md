# Fieldroom Master Roadmap: Scaling, Browser Verification, Multi-Corpus Research & Training Flywheel

**Date:** 2026-10-21  
**Project:** `pdf_form_field_lab` (Open-Source Mirror: `fieldroom`)  
**Active Corpus:** 735+ Local PDFs across 6 discovery trees  
**Operating Framework:** Strict Local Privacy, S0–S3 Sensitivity Tiers, Fail-Closed Verification Gates

---

## 1. Local Corpus Inventory & Categorization (735 PDFs)

To ensure Fieldroom is tested systematically across real-world variation rather than narrow fixtures, we cataloged all accessible local PDFs into 6 functional research regimes:

```mermaid
graph TD
    A["735 Local PDFs"] --> B["Statutory Forms & Mixed (232 PDFs)<br/>`/Projects/pdf_editor/benchmark`"]
    A --> C["Corporate, Tax & Financial Filings (495 PDFs)<br/>`/Projects/LLM/text/proj4`"]
    A --> D["Real-World Policies & Disclosures (3 PDFs)<br/>`adhoc_data`, `ExpensifyApp`"]
    A --> E["Commercial Proposals & Contracts (4 PDFs)<br/>`eitan_kitchensync`"]
    A --> F["Govt Ground Truth (1 PDF)<br/>ECI Form-6 `data/samples`"]
```

| Corpus Tree | PDF Count | Document Characteristics | Primary Research Role |
| :--- | :---: | :--- | :--- |
| **`pdf_editor/benchmark`** | 232 | Checkbox/choice fixtures, scanned-noisy, OCR variants, rotated (90°/180°), 40-page stress files | Precision/recall calibration, layout invariance, native AcroForm hierarchy |
| **`LLM/text/proj4`** | 495 | Real Indian/corporate regulatory filings (e.g. `C682582658.pdf`), complex multi-column statements | Dense grid detection, tabular vs. field disambiguation, multi-signer blocks |
| **`adhoc_data` & `ExpensifyApp`** | 3 | 40-page PDS & Financial Services Guides, 46-page insurance policies | Hard-negative precision (ensuring 0 false-positive form fields in prose chapters) |
| **`eitan_kitchensync`** | 4 | Executive proposals, pricing tables, signature endorsement sections | Real proposal signatures, inline date/place blanks, single-page summary forms |
| **`pdf_form_field_lab/data`** | 1 | ECI Form-6 (Government of India voter registration) | Gold-standard benchmark for comb-grids, photo boxes, multi-choice, and hierarchical fields |

---

## 2. The Four Active Workstreams

```mermaid
flowchart LR
    subgraph UI_Stream["Stream 1: Live Browser UI"]
        UI1["Ephemeral Server"] --> UI2["Review Session Triage"]
        UI2 --> UI3["Receipt & Candidate Downloads"]
    end

    subgraph Semantics_Stream["Stream 2: Auto-Semantics"]
        S1["Address & Comb Tables"] --> S2["Structured Subfield Linking"]
        S2 --> S3["Single-String Splitters"]
    end

    subgraph Scale_Stream["Stream 3: 735-PDF Performance"]
        P1["Adaptive Per-Page Budgets"] --> P2["Selective OCR Routing"]
        P2 --> P3["Automated Corpus Harness"]
    end

    subgraph ML_Stream["Stream 4: Training Flywheel"]
        M1["Browser Review Actions"] --> M2["Governed Candidates JSONL"]
        M2 --> M3["Trainable Label View"] --> M4["Reranker Retraining"]
    end

    UI_Stream -.-> ML_Stream
    Scale_Stream --> Semantics_Stream
```

---

### Stream 1: Live Browser UI Verification & Review Session (`FFL-REV-014`, `FFL-HQ-006`)
* **Objective**: Confirm that the restored responsive layout, live field search, keyboard shortcuts (`j`/`k`/`a`/`x`), interactive condition editor, and receipt export work flawlessly in an interactive session.
* **Execution Plan**:
  1. Launch `uvicorn pdf_field_lab.server:app --port 8765`.
  2. Upload both ECI Form-6 (`data/samples/RAr0Lq2Avu.pdf`) and a scanned sample (`scanned-noisy.pdf`).
  3. Perform a rapid triage session using keyboard navigation:
     - Accept high-confidence comb-grids (`a`).
     - Reject/modify noisy candidates (`x`).
     - Test the `#conditional-editor` (e.g., conditioning disability details on category selection).
  4. Verify that `#session-banner` displays properly upon re-uploading the same file bytes.
  5. Download `review-receipts.jsonl` and `review-candidates.jsonl` via the sidebar links and verify cryptographic hash bindings.
  6. Capture rendered visual screenshots under `artifacts/visual-verification/`.

---

### Stream 2: Generic Composite Field Auto-Grouping (`FFL-GOV-001`, `FFL-FILL-015`)
* **Objective**: Elevate generic detection from individual uncoordinated boxes into semantically coherent groups without hardcoding document-specific coordinate maps.
* **Execution Plan**:
  1. **Address Block Auto-Clustering**:
     - Detect multi-cell contiguous table grids labeled with `Address`, `Ordinary Residence`, or `Locality`.
     - Automatically group the constituent cells into semantic sub-keys (`house`, `street`, `town`, `post_office`, `pin_code`, `tehsil`, `district`, `state_ut`).
  2. **Character Comb-Grid Pairing**:
     - Automatically link upper and lower row comb-grids that share a single label (such as `First Name followed by Middle Name` spanning two lines).
  3. **Export & Fill Integration**:
     - Allow filling composite fields via single formatted strings (auto-tokenized into cells) or nested JSON dictionaries.

---

### Stream 3: Scaled 735-PDF Harness & Resource Budgets (`FFL-SEC-010`, `FFL-MIX-007`)
* **Objective**: Run an automated, non-blocking evaluation across all 735 local PDFs, verifying throughput, memory stability, and zero-crash robustness.
* **Execution Plan**:
  1. **Execution Budgets**:
     - Enforce a strict per-page budget (max 1.5s per page) and document budget (max 30s per document).
     - Implement adaptive OCR routing: skip OCR on pages with `text_chars > 150` unless explicit visual box affordances appear.
  2. **Corpus Runner Script**:
     - Create `scripts/evaluate_large_corpus.py` to stream through all 735 PDFs, recording:
       - Status: `success`, `skipped_budget`, `encrypted_quarantined`, `error`.
       - Metrics: page count, native widgets, detected targets (by kind), runtime (ms), memory delta.
     - Store output safely under `artifacts/large-corpus-evaluation/` (gitignored, private).

---

### Stream 4: The Closed-Loop ML Training Flywheel (`FFL-GOV-001`, `FFL-RANK-007`, `FFL-FLY-011`)
* **Objective**: Establish the exact governed pipeline to move from human browser reviews to retraining our advisory target classifier (`target-classifier.joblib`).
* **Governance Contract**:
  - The advisory model (`scripts/train_target_model.py`) is currently **parked** (`PDF_FIELD_LAB_ADVISORY_MODEL=off`) because proxy labels had weak holdout accuracy (0.378).
  - Unparking the model requires:
    1. ≥20 verified, document-disjoint human corrections from real review sessions (`FLY-011`).
    2. Demonstrated statistical uplift over the deterministic baseline on the holdout set.
* **Execution Plan**:
  1. **Candidate Generation**: Review sessions in Stream 1 write candidate records (`review-candidates.jsonl`) with exact human accept/reject/move events and SHA-256 bound receipts.
  2. **Label Ingestion**: Run `scripts/build_label_repository.py --ingest-candidates` to merge browser reviews into `data/labels/records.jsonl`.
  3. **Verified View Compilation**: Run `scripts/build_trainable_label_view.py` with reviewer attestation (`pranay`) to produce a verified, fail-closed view.
  4. **Retraining & Holdout Verification**: Train `target-classifier.joblib` via `scripts/train_target_model.py` and benchmark accuracy against the deterministic floor.

---

## 3. Immediate Next Execution Steps

We will proceed in clear sequential order:
1. **Execute Stream 1**: Spin up the local server, run browser verification on Form-6 and scanned forms, and download real review receipts.
2. **Execute Stream 2**: Implement generic address-table and multi-row comb-grid clustering in `semantic_detect.py` and `export_pdf.py`.
3. **Execute Stream 3**: Build and run the 735-PDF performance-budgeted evaluation harness.
4. **Execute Stream 4**: Compile the review receipts into the label repository and generate the training view.
