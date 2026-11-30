# Fieldroom First-Principles Audit & Overhaul Specification

**Date:** 2026-11-13  
**Status:** Approved for Implementation  
**Author:** Antigravity Agent  
**Context:** Local-first PDF Form Field Lab (`pdf_form_field_lab` / `fieldroom`)

---

## 1. Executive Summary & Objective

This document formalizes the comprehensive architectural audit of Fieldroom. The goal is to evolve Fieldroom from an experimental heuristic lab into an enterprise-grade, browser-first form field reconstruction studio with:
1. High-velocity keyboard and batch review triage in the frontend studio (`browser/`).
2. General semantic layout understanding (automated radio-group synthesis, composite address clustering, hairline stroke recognition) requiring zero per-PDF manual templates.
3. Rigorous, ISO 32000-1-compliant AcroForm export and fill pipelines.
4. Cryptographic review governance closing the loop with the advisory machine-learning reranker.

---

## 2. Audit Findings & Root-Cause Matrix

| ID | Subsystem | Classification | Finding & Failure Mechanism | First-Principles Resolution |
| :--- | :--- | :--- | :--- | :--- |
| **F-01** | Frontend (`app.js`) | Explicit / Ergonomics | Reviewer cannot nudge bounding boxes via keyboard (`Arrow` keys) or cycle types (`r`), forcing slow mouse-keyboard context switches. | Implement standard CAD ergonomics: `Arrow` (1pt), `Shift+Arrow` (5pt), `r` (cycle kind), `[`/`]` (page jump), `Enter` (focus inline input). |
| **F-02** | Frontend (`app.js`) | Identified / High-Volume | Forms with 30–80 fields force one-by-one review; lacks bulk actions. | Add "Accept all on page" and "Accept high-confidence ($>0.85$)" with instant undo toast. |
| **F-03** | Frontend (`app.js`) | Inferred / Precision | BBoxes move in unconstrained float coordinates without snapping to vector stroke lines. | Implement vector stroke and grid snapping during canvas drag/resize. |
| **F-04** | Frontend (`app.js`) | Implicit / Clarity | Labels and targets appear disconnected on complex or whitespace-heavy layouts. | Render subtle visual connection indicators linking detected labels to target fields. |
| **F-05** | Engine (`semantic_detect.py`) | Explicit / Architecture | Mutually exclusive choices (Male/Female, Yes/No) are emitted as isolated checkboxes. | Implement `_synthesize_choice_groups` to cluster adjacent options into a single radio group with structured option bboxes. |
| **F-06** | Engine (`semantic_detect.py`) | Identified / Layout | Multiline addresses and split date fields remain fragmented cells. | Implement composite grouping for sequential labeled lines (Street 1, Street 2, City, State, PIN). |
| **F-07** | Engine (`semantic_detect.py`) | Inferred / Suppression | Overly aggressive `_is_grid_like` rejects legitimate input rows in tables. | Refine grid filtering: preserve cells that have trailing colons or explicit field cues inside table cells. |
| **F-08** | Engine (`semantic_detect.py`) | Implicit / Geometry | Textareas with horizontal ruled lines only bound the first line. | Group stacked horizontal rule lines under a common prompt into a single tall textarea box. |
| **F-09** | Export (`export_pdf.py`) | Explicit / PDF Spec | Radio buttons require AcroForm parent `/Btn` (flag 32768) and discrete child widgets with `/AS` states. | Harden parent-kids radio button AcroForm construction and ensure `fill_pdf._set_choice` selects options correctly. |
| **F-10** | Export (`export_pdf.py`) | Identified / Fill | Composite subfields must export matching AcroForm sub-widgets (`{id}_{part}`). | Ensure composite options export clean discrete widgets when rendered as AcroForm. |
| **F-11** | Fill (`fill_pdf.py`) | Implicit / Typography | Default appearance font shrinking drops below 4pt on long strings. | Clamp minimum font size to 5pt and support multiline auto-wrapping. |
| **F-12** | ML Flywheel (`label_policy.py`) | Identified / Model | Advisory reranker parked due to synthetic proxy holdout accuracy. | Ingest real review candidates from verified sessions into `data/labels/records.jsonl`. |
| **F-13** | Server (`server.py`) | Inferred / Audit | No endpoint to inspect full manifest revision and receipt history. | Add `/api/sessions/{id}/history` endpoint returning revision receipts and candidate summaries. |
| **F-14** | Benchmarking (`scripts/`) | Explicit / Scale | 1,957 local PDFs need automated, budget-bounded continuous evaluation runner. | Implement `scripts/evaluate_large_corpus.py` with 1.5s/page and 30s/doc budgets. |

---

## 3. Persona Council Perspectives

- **Systems Architect**: Guard the contract boundary: `FieldSpec` represents the immutable detection hypothesis; `ReviewManifest` owns the mutable user-governed ground truth. Grouping choices must preserve option-level bounding boxes in `target.options` so export geometry remains pixel-perfect.
- **Document CV Specialist**: Radio synthesis must check both geometry and lexical topicity. Group only when bboxes are horizontally aligned (within 4pt vertical offset) or vertically stacked in a column (within 4pt horizontal alignment) and separated by $\le 140\text{ pt}$.
- **Interaction Designer**: Ensure keyboard navigation ignores shortcuts when typing in inputs. Add visual feedback (active border glow) when a box is nudged via keyboard.
- **Security & Governance Auditor**: Maintain zero leakage of host paths in code/data (`tools/export_public.py --check`), preserve source PDF immutability, and ensure every batch review operation generates hash-bound cryptographic receipts.

---

## 4. Verification Gates

1. `pytest --cov=pdf_field_lab`: All existing and new tests pass; coverage $\ge 80.0\%$.
2. `ruff check .`: Clean lint status.
3. `tools/export_public.py --check`: Clean privacy status with zero personal paths or tokens.
