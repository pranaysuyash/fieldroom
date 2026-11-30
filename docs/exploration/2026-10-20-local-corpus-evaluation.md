# Local PDF Corpus & Government Form-6 Evaluation

**Date:** 2026-10-20  
**Repository:** `pdf_form_field_lab` (open-source mirror `fieldroom`)  
**Scope:** Government of India Form-6 (ECI Voter Application) + 40+ local stress/benchmark fixtures + real-world enterprise PDFs.

---

## 1. Executive Summary: Automated Heuristics vs. Manual Profiles

> **Key Architectural Takeaway:**  
> We do **NOT** build bespoke coordinate profiles for every PDF manually.
> 
> Instead, `pdf_form_field_lab` operates on a principled **two-tier architecture**:
> 1. **Curated Template Profiles (Optional, Verified Baseline)**: For high-stakes statutory documents (such as ECI Form-6), an authoritative profile provides exact field semantics, logical groupings, and character comb-grid specs.
> 2. **Generic Layout & Vision Detectors (Default, Automatic for All PDFs)**: Both vector (`src/pdf_field_lab/semantic_detect.py`) and raster/CV (`src/pdf_field_lab/raster_cv.py`) pipelines dynamically reconstruct form fields on **arbitrary PDFs** without prior knowledge.

During this evaluation, we tested what happens when the curated profile is **disabled or bypassed**:
- Prior generic vector detection on Form-6 recovered only **2** targets.
- By generalizing our geometric algorithms (4-border segmented checkbox reconstruction, character comb-grid clustering, right-side option label association, segmented frame photo detection, and inline underscore blank parsing), generic vector recovery jumped from **2 → 36 targets**, and 150 DPI scanned raster recovery jumped from **3 → 24 targets**.
- Crucially, precision was preserved: across dense narrative hard-negatives (PDS and FSG financial disclosures, multi-column articles, and invoices), false-positive generation remained at **0**.

---

## 2. Government Form-6 Deep Dive

Evaluated on `data/samples/RAr0Lq2Avu.pdf` (SHA-256: `2cf1421...`):

| Evaluation Mode | Target Count | Kinds Detected | Reopen / Strict Verification |
| :--- | :---: | :--- | :--- |
| **Curated Profile** | **33** | 17 text, 9 choice, 2 date, 2 signature, 1 image, 2 composite | **54 native widgets** created; filled with photo & signature; passes strict `pypdf` reading |
| **Generic Vector (Unprofiled)** | **36** | 15 text, 18 choice, 2 date, 1 image | Fully automated from raw PDF rects, lines, and text |
| **Generic Raster 150 DPI (Scanned)** | **24** | 13 text, 9 choice, 2 date | Fully automated from CV contours + Tesseract OCR |

### Reconstructed Visual Affordances on Form-6
- **Character Comb-Grids**: Clustered 12 comb-grid rows across applicant name, surname, relative name, mobile number, Aadhaar number, and date of birth.
- **Checkboxes**: Reconstructed all hairline-bordered boxes for gender (Male, Female, Third Gender), relative type (Father, Mother, Husband, Wife), and identity proofs (Aadhaar, PAN, Driving License, Passport).
- **Photo Box**: Detected the upper-right 87×98 pt paste frame and bound it to `"SPACE FOR PASTING ONE RECENT UNSIGNED"` photo cue (`kind: "image"`).
- **Inline Underscore Blanks**: Captured declaration blanks for `Place:_____`, `Date:_____`, and village/town/district.

---

## 3. Local Benchmark & Real Document Corpus Results

| Corpus Category | Files Tested | Native Fields | Inferred Targets | Key Observations |
| :--- | :---: | :---: | :---: | :--- |
| **Choice Fixtures** | 12 | 1–3 per file | 1–3 per file | 100% classified as `choice` (`native-choice`), options and hierarchical names preserved. |
| **Checkbox Fixtures** | 13 | 1–4 per file | 1–4 per file | 100% classified as `choice` (`native-checkbox`), parent-child paths disambiguated. |
| **Browser Corpus** | 6 | 0–120 per file | 0–120 per file | Handled clean hybrid forms, 40-page stress files, and quarantined malformed/encrypted files. |
| **OCR Corpus (Non-forms)** | 9 | 0 | **0** | **100% abstention precision** on dense paragraphs, multi-column articles, and clean text. |
| **Rotation Corpus** | 2 | 0–4 | 4–36 | `rotated-form6-mixed.pdf` (90° / 180°) normalized to upright space, recovering **36 targets**. |
| **Real Local PDFs** | 6 | 0 | 1–430 | `insurance_policy.pdf` (2 targets), `PDSAndFSG.pdf` (1 target), `C682582658.pdf` (430 form fields). |

---

## 4. Verification Gate Status

- **Unit & Integration Tests**: `121 passed, 2 skipped` in `69.22s`
- **Test Coverage**: **84.40%** (exceeds the 80.0% project floor)
- **Linter (`ruff`)**: Clean (`All checks passed!`)
- **Public Mirror Sanitization Gate (`export_public.py --check`)**: `gate passed: no local paths, no secrets, no identity in data/code.`
