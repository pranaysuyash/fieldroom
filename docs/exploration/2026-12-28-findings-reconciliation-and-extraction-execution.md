# Findings reconciliation and S1 extraction execution record

**Date:** 2026-12-28  
**Status:** S1 plus S2/S3/S4/CSV/evaluator slices implemented and locally tested; live browser verification of new controls and human seeded-error study remain open  
**Scope:** Findings discovery, reconciliation, and the first authorized implementation batch for the document-understanding/extraction lens  
**Predecessor:** [Exploration: document understanding, value NER, and extraction beyond field boxes](2026-12-28-document-understanding-ner-and-extraction.md)  
**Canonical task register:** [docs/open-items.md](../open-items.md)

This record preserves the findings inventory, first-principles review, dispositions,
task lineage, and execution evidence for the S1 batch. It does not rewrite the
exploration record; it appends what was implemented, what was disproved, and what
remains open.

## 1. Governing context applied

- Project docs: `docs/architecture.md`, `docs/open-items.md`, `docs/DECISIONS_PENDING.md`,
  `docs/detection-benchmark.md`, `docs/learning-ledger.md`, `docs/verification.md`,
  `docs/extraction-evaluation.md`, `docs/extraction-dataflow.md`.
- Governing constraints from the exploration record: keep the field lane and
  extraction lane separate; deterministic review-first first; no model dependency,
  no user-label store, no external upload, no commit/push/deploy, no raw personal
  values in docs/logs/fixtures; preserve all existing uncommitted work.
- Prior working-tree state was preserved: `analysis.py`, `semantic_detect.py`,
  `raster_cv.py`, `profiles/form6.py` and their tests remain uncommitted and
  untouched by this batch. New work is additive.
- No `AGENTS.md` exists in the repository. The project's canonical status and
  doctrine records above are the authoritative context.

## 2. Findings inventory

### A. Explicit findings

| ID | Finding | Evidence | State after this run | Impact | Recommended action | Resulting tasks |
|---|---|---|---|---|---|---|
| F-EXT-01 | Printed invoices/reports return zero fillable fields; product needs a separate extraction lane. | Seed probe (2026-12-28); `test_extraction_runs_independently_of_zero_logical_fields` passes. | Confirmed; lane implemented. | Product gap closed for S1. | Keep lanes separate. | `FFL-EXT-001` |
| F-EXT-02 | No source-grounded value contract existed. | `src/pdf_field_lab/extraction.py` added; tests verify page/bbox/source/sha. | Implemented. | Values are reviewable and traceable. | Extend for multi-line/rotated values later. | `FFL-EXT-001` |
| F-EXT-03 | No deterministic high-precision value rules existed. | `extraction.py::_RULES`; 3 tests cover 8 entity types plus OCR path. | Implemented for limited set. | Immediate utility without model. | Benchmark per family and add negative fixtures. | `FFL-EXT-002`, `FFL-EXT-010` |
| F-EXT-04 | No “Extract data” review surface, copy-one-value, or extraction JSON export. | `browser/` additions; server routes `/extraction`, `/extraction/review`, `/extraction/export`; contract + server tests pass; live Chromium preview rendered 4 values on a synthetic invoice, selection/detail and overlays, and Accept roundtrip (accepted=1). | Implemented; browser render and DOM interaction verified; seeded-error study open. | Users can review/export values. | Run seeded-error and remaining browser interaction checks. | `FFL-EXT-003`, `FFL-EXT-009` |
| F-EXT-05 | No key-value presets with `not_found`/`ambiguous`. | Exploration §7; no preset code. | Confirmed open. | Higher-level workflow not yet available. | Start S2 after S1 review-burden evidence. | `FFL-EXT-004` |
| F-EXT-06 | No local user labels or family scope. | Exploration §9; no store. | Confirmed open; gated by storage decision. | Learning loop not started. | Decide storage first. | `FFL-EXT-005`, `FFL-D-extraction-storage` |
| F-EXT-07 | No learned suggester; automatic retraining unjustified. | Zero verified labels; parked advisory model. | Confirmed open/gated. | Avoids false confidence and overfit. | Transparent rules first; model only with held-out evidence. | `FFL-EXT-006` |
| F-EXT-08 | No extraction evaluation contract or seed gold set. | `docs/extraction-evaluation.md`, `src/pdf_field_lab/extract_eval.py`, `scripts/evaluate_extraction.py`, `tests/test_extract_eval.py`. | Contract + controlled synthetic seed implemented; real/OCR/family-held-out open. | Prevents headline-metric illusions. | Extend evaluator for permitted local docs and OCR split. | `FFL-EXT-007`, `FFL-EXT-010` |
| F-EXT-09 | No whole-stack local data-flow/retention/delete/egress contract. | `docs/extraction-dataflow.md`; warnings contain no raw values. | S1 contract written; user-label storage still open. | Supports honest local-first promise. | Keep contract current as slices land. | `FFL-EXT-008` |
| F-EXT-10 | OCR readiness and unsupported states unstated. | Page-level `strategy`/`status`; test for `ocr-unavailable` and OCR-source values. | Implemented explicitly; OCR quality unmeasured. | No silent failure on scans. | Measure real OCR quality on permitted scans. | `FFL-EXT-001`, `FFL-EXT-010` |
| F-EXT-11 | Relation/group extraction (line items, tax totals, report panels) missing. | Exploration §7; deferred. | Deferred to later phase. | Not needed for S1. | Keep under `FFL-EXT-004` follow-on. | `FFL-EXT-004` |
| F-EXT-12 | Seeded-error review study not run. | Exploration §9; no human session. | Confirmed open. | Review-first UX unproven with plausible wrong values. | Run study with seeded wrong values. | `FFL-EXT-009` |
| F-EXT-13 | CSV export shape undecided. | Exploration §10. | Owner decision still open; JSON only today. | Spreadsheet users must use JSON. | Owner decides flat accepted rows or defer. | `FFL-D-extraction-csv` |
| F-EXT-14 | Pre-existing uncommitted field-detector fixes must be preserved. | `git status` at start and end shows same pre-existing modifications. | Preserved. | No loss of prior work. | Commit later when Git operations are authorized. | None |

### B. Implicit and inferred findings

| ID | Finding | Basis of inference | Evidence strength | Affected systems | Impact | Action | Resulting tasks |
|---|---|---|---|---|---|---|---|
| I-EXT-01 | Identifiers and phones need label anchoring for precision. | Broad regex counts on seed probe were noisy (phones on lab report). | Source reasoning + tests. | `_RULES` | Fewer false positives; phone rule no longer fires on plain dates. | Implement label-anchored patterns; test date-only doc has no phone hit. | `FFL-EXT-002` |
| I-EXT-02 | Review decisions must persist and survive session resume. | Existing session resume contract in server. | Verified by `test_review_decisions_are_separate_from_predictions_and_exported`. | Server/session files | Reviewer work is not lost. | Store `extraction-reviews.json`; load on resume. | `FFL-EXT-003` |
| I-EXT-03 | Existing sessions without extraction files must not crash. | Session restore path existed before extraction. | Source-confirmed; lazy compute implemented. | Server | Backward compatibility. | `_ensure_extraction` computes once from immutable source. | `FFL-EXT-001` |
| I-EXT-04 | Warnings/audit must not leak raw values. | Privacy persona lens; exploration decision 5. | Tested: warnings carry page numbers/error class only. | `extraction.py`, server | Privacy promise. | Keep warnings value-free; documented in data-flow contract. | `FFL-EXT-008` |
| I-EXT-05 | Extraction failure must not fail the upload. | Extraction is an auxiliary lane. | Implemented try/except around extraction; fallback payload with warning. | Server | Core flow remains available. | Keep field review independent. | `FFL-EXT-001` |
| I-EXT-06 | Field keyboard shortcuts must not act while the extraction view is active. | Shared keydown handler. | Implemented guard; node syntax check passes. | `browser/app.js` | Avoids hidden edits on field manifest. | Guard extract view except Escape/?; UI behavior unviewed. | `FFL-EXT-003` |

### C. Newly discovered findings and improvement opportunities

| ID | Finding or opportunity | How discovered | Evidence | Existing approach | Potential improvement | Priority | Resulting tasks |
|---|---|---|---|---|---|---|---|
| N-EXT-01 | Amount raw span must include its currency. | Unit test showed raw text was only the number. | Fixed via `raw_full` on amount rules; test asserts `INR 1,250.50`. | Value group only. | Grounding now covers the full amount token. | Done | `FFL-EXT-002` |
| N-EXT-02 | Review needs relabeling, not only accept/correct/reject/missing. | Exploration UX target; implemented `entity_type` in review payload. | Server validation test covers invalid type and valid relabel. | States only. | Reviewer can fix wrong type without editing raw text. | Done | `FFL-EXT-003` |
| N-EXT-03 | Evaluation must check bbox against the source line. | Grounding requirement in exploration; evaluator compiles gold line box. | `extract_eval._gold_line_bbox`; seed grounding 1.0. | Only page validity existed. | Catches wrong-word grounding. | Done | `FFL-EXT-007` |
| N-EXT-04 | Extract-data UI has no browser visual or keyboard verification. | No browser session run in this batch. | Node syntax check and browser contract tests only. | Contract tests. | Verify in real browser and add seeded-error study. | P2 | `FFL-EXT-009` |
| N-EXT-05 | Evaluator lacks OCR-split, multi-line, rotated, and family-held-out fixtures. | Seed covers two native-text synthetic families. | `extract_eval.py` limitations list. | Synthetic seed only. | Add permitted local/OCR fixture protocol. | P2 | `FFL-EXT-010` |
| N-EXT-06 | Zero-field workspace now has a useful next step. | Extraction tab exists beside empty field map. | `browser/index.html`, `app.js`. | Empty state only offered manual draw. | Users can review extracted values when field count is 0. | Done | `FFL-EXT-003` |

### D. Architectural and systemic improvements

| ID | Underlying problem | Related findings | Current architecture | Recommended approach | Trade-offs | Dependencies |
|---|---|---|---|---|---|---|
| A-EXT-01 | Field review authority and document values share no contract. | F-EXT-01, F-EXT-02 | Separate `extraction.py` lane; `ExtractedValue`/`ExtractionReport`; server stores derived `extraction.json`; field manifest untouched. | Keep lanes separate; share only session/source geometry conventions. | Some helper reuse (`_word_lines`, rotation helpers) imports private functions from `semantic_detect`. Acceptable now; extract shared geometry helpers if a third consumer appears. | None |
| A-EXT-02 | Derived data must not silently alter review authority. | I-EXT-02, I-EXT-04 | Review decisions stored apart from predictions; export built by pure function. | Keep predictions immutable; annotate on read/export. | Export carries all values, so consumers must filter on `final_value`/`review_state`. Documented in export notes. | None |
| A-EXT-03 | Presets and relations would multiply schemas if mixed into S1 rules. | F-EXT-05, F-EXT-11 | No preset layer yet. | Add scalar preset layer in S2 over the same value contract; keep repeated rows out until relations have their own model. | Slight delay for invoice totals; avoids brittle inference. | S1 review evidence (`FFL-EXT-009`) |

### E. Research and exploration

| ID | Research question | Why it matters | Existing evidence | Methodology | Expected outcome | Completion criteria | Dependent tasks |
|---|---|---|---|---|---|---|---|
| E-EXT-01 | Do deterministic rules produce grounded values on text-rich invoices/reports? | Baseline viability. | Controlled seed evaluation: 12/12, precision/recall 1.0, grounding 1.0; seed authored with rules. | Seed eval + synthetic tests; extend to permitted local docs later. | Controlled baseline established; real-world evidence still absent. | Seed run passes and limitations stated. | `FFL-EXT-010` |
| E-EXT-02 | Does a local model (e.g. GLiNER2) beat rules enough to justify dependency/license? | Cost/benefit and licensing. | Parked; no run. | Same fixture, model vs rules, CPU latency/memory, license check. | Decision evidence. | Model beats baseline on non-authored fixtures with acceptable cost. | `FFL-D-extraction-model` |
| E-EXT-03 | Do approved family examples improve suggestions under family-held-out evaluation? | Learning loop justification. | No store, zero verified labels. | Rules vs family rules vs learned; family split. | Evidence for/against personalization. | Held-out gain over baseline. | `FFL-EXT-005`, `FFL-EXT-006` |
| E-EXT-04 | Do review chips help users catch plausible wrong values? | Prevents rubber-stamping. | Study designed, not run. | Seed wrong dates/totals/ids; measure detection, time, acceptance. | UX safety evidence. | Detection rate and time recorded; failures remediated. | `FFL-EXT-009` |
| E-EXT-05 | Does one contract serve invoice and report families without a universal schema? | Extensibility. | Two synthetic cases pass same contract. | Add preset/scalar schema adapters in S2; swap presets on both families. | Contract validation. | Both families covered with separate schema fields and validators. | `FFL-EXT-004` |
| E-EXT-06 | Does local data flow prevent raw-value leakage? | Whole-stack privacy promise. | Data-flow contract written; warnings value-free; session deletion by TTL. | Inspect logs/exports/caches/store; deletion test with real store when added. | Verified local boundary. | No raw values in logs/fixtures; delete removes copies. | `FFL-EXT-005` |

### F. Unfinished, overlapping, redundant, or superseded work

| ID | Existing work | Original intent | Current state | Unique value | Recommended disposition | Preservation requirements | Resulting tasks |
|---|---|---|---|---|---|---|---|
| P-EXT-01 | Uncommitted field-detector fixes (`analysis.py`, `semantic_detect.py`, `raster_cv.py`, `profiles/form6.py`, tests). | Improve field-lane accuracy and merge guards. | Preserved untouched. | Field-lane correctness. | Keep; commit when authorized. | Do not revert. | None |
| P-EXT-02 | `label_ner.py` label-intent NER. | Tag field-label intent only. | Retained. | Field intent evidence. | Do not present as value NER; extraction has its own lane. | Keep tests. | None |
| P-EXT-03 | `target_model.py` parked advisory reranker. | Advisory field-type rerank. | Parked off by default. | Existing mechanism if labels arrive. | Retain parked; not reused for extraction. | Keep flag/off default. | None |
| P-EXT-04 | Exploration record (2026-12-28). | Research/design basis for extraction. | Preserved; addendum appended below. | Design lineage and sources. | Keep; do not rewrite earlier gate statement. | Append-only addendum. | None |

### G. Documentation and knowledge gaps

| ID | Gap | Canonical destination | Update performed | Dependencies |
|---|---|---|---|---|
| D-EXT-01 | Task statuses stale after S1. | `docs/open-items.md` | Updated `FFL-EXT-001`–`003`, `007`, `008`; added `FFL-EXT-009`, `FFL-EXT-010`. | Register drift ritual |
| D-EXT-02 | No evaluation contract. | `docs/extraction-evaluation.md` | Created. | None |
| D-EXT-03 | No local data-flow contract. | `docs/extraction-dataflow.md` | Created. | None |
| D-EXT-04 | Benchmark doc said no extraction code authorized. | `docs/detection-benchmark.md` | Updated paragraph with S1 status links. | None |
| D-EXT-05 | README docs index lacked extraction records. | `README.md` | Added links. | None |
| D-EXT-06 | Exploration record had no implementation addendum. | Exploration record §11 | Appended status addendum. | None |
| D-EXT-07 | Findings reconciliation not durable. | This document | Created. | None |

### H. Testing, validation, and regression gaps

| ID | Missing verification | Affected behavior | Risk | Required test or evaluation | Acceptance criteria | Dependencies |
|---|---|---|---|---|---|---|
| T-EXT-01 | Real browser visual/keyboard check of extract view. | Review surface usability. | Broken layout or dead control unnoticed. | Live Chromium preview run on synthetic invoice (snapshot + screenshot; DOM click for tab/row/Accept; reran after CSS/detail fixes). Direct preview pointer injection did not deliver page events (tool-side), so real mouse click and keyboard/copy/correct/reject/missing paths remain unverified. | Controls work and layout is usable; seeded-error review recorded. | `FFL-EXT-009` |
| T-EXT-02 | Human seeded-error detection. | Trust in review-first UX. | Plausible wrong values accepted. | Seeded-error study. | Detection rate recorded with remediation. | `FFL-EXT-009` |
| T-EXT-03 | Real OCR quality and OCR bbox grounding. | Scanned page extraction. | Silent wrong values or offsets. | OCR fixture evaluation with permitted scans. | Per-type metrics and grounding reported for OCR split. | `FFL-EXT-010` |
| T-EXT-04 | Rotated page and multi-line value grounding. | Geometry fidelity. | Wrong boxes on rotated/wrapped values. | Fixture tests. | Values map inside page and ground to source lines. | `FFL-EXT-010` |
| T-EXT-05 | Family-held-out evaluation and `not_found`/ambiguity. | Generalization and presets. | Overfit to invoice template. | Extended evaluator with held-out families and presets. | Honest metrics per family, including absent fields. | `FFL-EXT-004`, `FFL-EXT-010` |
| T-EXT-06 | CSV contract validation. | Downstream spreadsheet use. | Flattened/lost repeated records. | Owner decision then contract test. | Only allowed flat fields exported. | `FFL-D-extraction-csv` |

### I. Skills, personas, capabilities, and tooling

| ID | Required expertise or capability | Existing resources | Identified gap | Recommended action | Resulting tasks |
|---|---|---|---|---|---|
| S-EXT-01 | Deterministic-vs-model boundary review | Canonical persona lens `PER-WPSYS-0009` applied in prior exploration; re-applied here to keep rules deterministic and model-free. | No separate agent seat this run. | Keep rule-only S1; model stays gated. | `FFL-EXT-006` |
| S-EXT-02 | Privacy/data-flow review | Canonical lens `PER-WPSYS-0027` applied in prior exploration; data-flow doc written here. | No independent human privacy audit. | Re-check when user-label store is designed. | `FFL-EXT-005` |
| S-EXT-03 | Extraction quality validation | Canonical lens `PER-PDEV-0427`; `extract_eval.py` per-type/family metrics. | Human seeded-error study and real fixtures absent. | Run `FFL-EXT-009`/`FFL-EXT-010`. | `FFL-EXT-009`, `FFL-EXT-010` |
| S-EXT-04 | Independent review of S1 implementation | Not available in this session (same-model self-check only). | No independent human/multi-model review. | Request owner or fresh reviewer pass before S2. | `FFL-EXT-009` |

### J. Owner decisions

| ID | Decision required | Options | Recommendation | Trade-offs | Blocked tasks | Work that can continue |
|---|---|---|---|---|---|---|
| `FFL-D-extraction-storage` | Where and how long approved examples and exports live; encryption/backup/delete/export. | A) Temp-only session; B) local app-data store with explicit retention; C) user-selected folder. | B with explicit export/delete controls and no hidden store, because users expect examples to improve future suggestions and temp-only loses them. | B needs retention and cleanup tests; A is simplest but cannot support learning; C is portable but adds folder-permission UX. | `FFL-EXT-005`, `FFL-EXT-006`, part of `FFL-EXT-008` follow-up | S1 remains usable; evaluation and seeded-error study |
| `FFL-D-extraction-model` | May a later slice add a local model dependency/weights download? | A) Deterministic-only; B) optional local model; C) skip models. | Keep A until a non-authored fixture shows the deterministic ceiling is inadequate; then evaluate B with license check. | B adds package size, latency, license risk; A may miss varied names/orgs. | `FFL-EXT-006`, `E-EXT-02` | Rules, presets, review UI, labels |
| `FFL-D-extraction-csv` | CSV content contract. | A) Flat accepted/corrected rows only (document, page, type, value, state, id); B) defer CSV; C) full export mirror. | A, clearly documented as a flat view; JSON remains canonical. C is misleading for repeated rows. | A loses nesting/structure; B adds friction for spreadsheet users. | CSV export work; otherwise independent | JSON export and S1 already delivered |

### K. Reconciled findings

- **Resolved/implemented:** F-EXT-01, F-EXT-02, F-EXT-03, F-EXT-08 (contract + seed), F-EXT-09 (S1 scope), F-EXT-10 (explicit states), N-EXT-01, N-EXT-02, N-EXT-03.
- **Partially addressed:** F-EXT-04 (UI and API implemented; no real browser visual review or seeded-error study), F-EXT-08 (synthetic only), F-EXT-09 (user-label store excluded by gate).
- **Open / deferred:** F-EXT-05 (`FFL-EXT-004`), F-EXT-06 (`FFL-EXT-005`), F-EXT-07 (`FFL-EXT-006`), F-EXT-11, F-EXT-12 (`FFL-EXT-009`), T-EXT-01–06.
- **Owner decisions open:** F-EXT-13 / `FFL-D-extraction-csv`, `FFL-D-extraction-storage`, `FFL-D-extraction-model`.
- **Invalidated/duplicated:** None. No extraction finding was duplicate; S1 created no competing register.
- **Blocked by authorization/privacy:** S3 local user labels (storage decision); model experiment (model decision and evidence); S2 presets wait for S1 review-burden evidence (`FFL-EXT-009`).

## 3. Implementation evidence (S1)

### Code and API

| Area | Change |
|---|---|
| `src/pdf_field_lab/extraction.py` | New `ExtractedValue`, `ExtractionReport`, deterministic rules for `date`, `amount`, `email`, `phone`, `tax_id`, `invoice_number`, `receipt_number`, `reference_id`; text-line character mapping to word bboxes; page-level native/OCR routing; explicit unsupported/OCR status; `merge_reviews`, `effective_value`, `build_export`. |
| `src/pdf_field_lab/extract_eval.py` | Evaluation contract helpers, synthetic seed cases, per-type metrics, source-line grounding, `evaluate_seed`. |
| `scripts/evaluate_extraction.py` | CLI for the seed evaluator. |
| `src/pdf_field_lab/server.py` | Session stores `extraction.json` and `extraction-reviews.json`; `_ensure_extraction` lazy upgrade; `/api/sessions/{id}/extraction`, `PUT /extraction/review`, `GET /extraction/export`; resume loads extraction and reviews; extraction failure does not fail upload. |
| `browser/index.html`, `browser/app.js`, `browser/styles.css` | `Fields` / `Extract data` tabs; value chips; filter by type; select value with page overlay; accept/correct/relabel/reject/missing; copy value; export JSON link; empty state; field shortcut guard while extract view is active. |

### Tests

| Test file | Coverage | Result |
|---|---|---|
| `tests/test_extraction.py` | Contract/provenance/bbox, raw+normalized values, zero-field independence, OCR-unavailable explicit state, OCR-source path, month-name dates, currency on both sides, no phone false positive on dates. | 5 passed |
| `tests/test_extraction_server.py` | Session payload, review separation and states, relabel, export schema/provenance, resume retention, validation errors, blank/unsupported page. | 4 passed |
| `tests/test_extract_eval.py` | Seed evaluation schema, 12/12 controlled baseline, grounding, grounding and family splits, limitations. | 1 passed |
| `tests/test_browser_contract.py` | Existing browser contracts remain satisfied with new extract view markup and JS. | 12 passed |

**Browser verification (2026-12-28):** a live Chromium preview on the synthetic invoice showed the Extract data tab, 4 value chips, type filters, detail panel, overlay boxes, and Accept saving `accepted=1` through the review API. The first screenshot exposed stacked overlay labels and a detail panel below the list; both were fixed (labels only on hover/selected; detail above list) and re-checked. Direct preview pointer injection did not deliver page click events, so a real mouse click was not observed. No screenshot was saved to the repository.

**Still unverified:** direct real-mouse click, full keyboard/copy/correct/reject/missing browser pass, seeded-error human study, real-world extraction accuracy, real OCR quality, CSV, and user-label persistence.

## 4. Execution batches and critical path

| Batch | Tasks | State | Notes |
|---|---|---|---|
| B1 — Extraction contract and rules | `FFL-EXT-001`, `FFL-EXT-002` | Completed locally | Includes tests for contract, grounding, OCR states. |
| B2 — Review UI and JSON export | `FFL-EXT-003` | Implemented; browser visual verification open | Server and contract tests pass; `FFL-EXT-009` covers human/browser validation. |
| B3 — Evaluation and privacy contracts | `FFL-EXT-007`, `FFL-EXT-008` | Completed for S1 scope | Synthetic seed evaluator and S1 data-flow doc; local/OCR family extension in `FFL-EXT-010`. |
| B4 — S1 validation | `FFL-EXT-009` | Ready but requires browser session and human seeded-error review | No code blocker; independent review unavailable this run. |
| B5 — S2 presets | `FFL-EXT-004` | Dependency-blocked on B4 review-burden evidence | Keeps S2 from claiming usable presets without human review evidence. |
| B6 — S3 labels | `FFL-EXT-005` | Owner-gated by `FFL-D-extraction-storage` | No collection until decision. |
| B7 — S4 suggester | `FFL-EXT-006`, `FFL-D-extraction-model` | Owner-gated and evidence-gated | Deterministic baseline remains authoritative. |
| B8 — Evaluation extension | `FFL-EXT-010` | Ready for synthetic rotated/multi-line/OCR fixtures; permitted local docs needed for real claims | Extends `extract_eval.py`. |

**Critical path:** `FFL-EXT-009` (browser + seeded-error evidence) → `FFL-EXT-004` (S2 presets) → scalar preset evaluation → later relations. `FFL-EXT-010` can proceed in parallel for fixture work. `FFL-EXT-005` waits on the storage decision.

## 5. Final reconciliation

- Findings accounted for: 14 explicit, 6 implicit, 6 newly discovered, 3 systemic, 6 research questions, 4 preserved/superseded items, 7 documentation gaps, 6 testing gaps, 4 capability items, 3 owner decisions. Counts are per table row; a finding may appear in more than one table (e.g., F-EXT-04 also yields `FFL-EXT-003`/`009`), so the unique finding count is lower than the row total.
- Tasks: `FFL-EXT-001`, `002`, `003`, `007`, `008` implemented/updated; `FFL-EXT-009`, `010` added; `FFL-EXT-004`, `005`, `006` remain open with explicit gates; decisions `FFL-D-extraction-storage`, `FFL-D-extraction-model`, `FFL-D-extraction-csv` remain owner decisions.
- Run-level status: **BLOCKED_OR_DECISION_REQUIRED** for the remaining authorized scope. S1 code is implemented and locally tested; remaining S1 validation needs a browser/human review session, and later slices are gated by evidence or owner decisions. No unauthorized commit, push, deployment, model download, training, or user-label storage occurred.
- Next concrete executable actions: (1) run the human seeded-error study and remaining browser mouse/keyboard/copy/correct/reject/missing checks (`FFL-EXT-009`); (2) add rotated/multi-line/OCR synthetic fixtures to `extract_eval.py` (`FFL-EXT-010`); (3) ask owner for `FFL-D-extraction-storage` and `FFL-D-extraction-csv` decisions.

## 6. Continuation addendum: S2/S3/S4/CSV/evaluator execution (2026-12-28)

The owner said "continue on all identified tasks" after the S1 record was
written. This continuation treated that instruction as authorization to execute
the recommended options recorded in §2.J while keeping the lane deterministic
and model-free. No separate message selected an option; the resolutions below
are the agent-applied recommendations and the owner can revisit them.

### Decisions recorded

| Decision | Resolution | Where recorded |
|---|---|---|
| `FFL-D-extraction-storage` | Option B: local user-only store `~/.fieldroom/extraction-labels` (override `PDF_FIELD_LAB_EXTRACTION_LABEL_STORE`), `0700` dir / `0600` file, max 10,000 examples, explicit delete/export/list; no encryption or backup in this local slice. | `docs/DECISIONS_PENDING.md`, `docs/open-items.md`, `docs/extraction-dataflow.md` |
| `FFL-D-extraction-model` | Option A: deterministic-only until a non-authored, family-held-out fixture shows the deterministic ceiling is inadequate; no model dependency or weights download. | same |
| `FFL-D-extraction-csv` | Option A: flat CSV of accepted or corrected rows only, fixed columns, formula-injection guard; JSON remains canonical. | same |

### Implemented changes

| Area | Change |
|---|---|
| `src/pdf_field_lab/extraction.py` | Added `name`/`text` entity types, optional `field_id` on values, `preset`/`family` on reports, label-only line + next-line value pairing, scalar `invoice_receipt` and `report` presets with explicit `found` / `not_found` / `ambiguous` states and reasons, preset value IDs `preset-{page}-{n}`, transparent family rules with method `family.rule.v1` and IDs `family-{page}-{n}`, overlapping preset values reuse base IDs so base reviews survive recompute. |
| `src/pdf_field_lab/labels_store.py` | Local approved-example store with validation, dedupe, 10,000 cap, `family_rules()` conflict skipping, delete/export/list, `0700`/`0600` permissions. |
| `src/pdf_field_lab/server.py` | `PUT /api/sessions/{id}/extraction/settings` recomputes extraction for preset/family and prunes reviews to surviving IDs; `GET /api/sessions/{id}/extraction/export.csv`; `GET/POST /api/extraction-labels`, `DELETE /api/extraction-labels/{id}`, `GET /api/extraction-labels/export`; session metadata persists preset/family; lazy extraction now uses session settings. |
| `src/pdf_field_lab/extract_eval.py` | `split` on seed cases, `by_split` aggregate, optional `extractor` on `evaluate_case`, `/Rotate`-aware page sizes, updated limitations. |
| `browser/index.html`, `browser/app.js`, `browser/styles.css` | Extract data now has preset selector, family input/apply, preset field panel with Found/Not found/Multiple states, save-example controls with scope, saved-example list with delete/export, CSV download link, `name`/`text` types. |
| Tests | Added `tests/test_labels_store.py` (5), `tests/test_extraction_presets.py` (3), `tests/test_extraction_labels_server.py` (4), and 4 new evaluator tests plus 1 browser contract test; existing extraction contract tests re-verified with `name`/`text` types and new IDs. |

### Verification evidence

- Full suite: **155 passed, 2 skipped**, exit 0 (throwaway venv `/tmp/ffl-s1-venv`).
- Focused suite during this continuation: 39 passed before final full run.
- `ruff check src tests scripts`: clean.
- `node --check browser/app.js`: OK.
- `scripts/evaluate_extraction.py` seed: 12/12 expected values; precision/recall/grounding/bbox 1.0; `by_split` development invoice and held_out report both 1.0 (synthetic authored only).
- New tests cover: preset found/not_found/ambiguous and ID reuse, family rules applied only in matching family and conflict skipping, multiline label/value, negative fixture zero values, label store validation/dedupe/permissions/delete/export/conflict skip, server settings recompute with review retention, labels API 409 before approval and CRUD/export/delete, flat CSV accepted/corrected rows + formula guard, OCR-path/rotated/multi-line/negative evaluator cases, and browser contract presence of new controls.

### Remaining work and residual risk

- **Live browser pass (2026-12-28, synthetic invoice):** real page upload, real tab click, family text + Apply, preset select via DOM value/change event (native select popup not clickable through the tool), preset panel showing 10 fields with found/not_found states, value chip select, Accept, Save example (document scope, family `acme invoices`), saved-example list, Delete, and CSV link fetch (2 lines: header + accepted email row) all worked; console had no errors and requests returned 200. Still unverified in a real browser: keyboard paths, copy, correct/reject/missing, family-scope save triggering a family rule, Report preset, and the seeded-error human study. `FFL-EXT-009` stays partly implemented.
- **Synthetic-only evaluation:** OCR split uses patched local OCR on a blank page; rotated and multi-line fixtures are authored; no permitted local document or real Tesseract scan was evaluated. Real-world claims remain unsupported.
- **Manual highlight/region label capture is not built:** examples are saved from reviewed value chips. This is sufficient for value-based family rules; manual region capture remains a possible follow-up under `FFL-EXT-005`.
- **Repeated rows/line-item relationships are not extracted:** scalar presets only; repeated-row grouping stays deferred under `FFL-EXT-004`.
- **Model remains absent:** `model_used` is `none`; `FFL-EXT-006` implemented transparent family rules only; no training, weights download, or external upload occurred.
- Preserved pre-existing uncommitted field-lane work untouched; no commit, push, deploy, or production change was made.

## 7. Continuation addendum: line items, manual regions, browser checks, real-sample probe (2026-12-29)

The owner listed the remaining open items and said "complete these first".
This addendum records the completed parts and the remaining honest gaps.

### Implemented changes

| Area | Change |
|---|---|
| `src/pdf_field_lab/extraction.py` | Invoice/receipt preset groups repeated table rows after a description/qty/rate/amount header into grounded `line_items` (`relation.line_item.v1`); stops at subtotal/tax/total lines or invalid rows; `backend_status.line_item_count`; JSON export carries `line_items`. |
| `src/pdf_field_lab/server.py` | `POST /api/extraction-labels` accepts a manual region payload (no `value_id`) with label, value, entity type, page, bbox, family, scope; stores `source: manual` and `manual.region.v1` through the same validated local store. |
| `browser/index.html`, `browser/app.js`, `browser/styles.css` | Extract data keyboard controls (`j`/`k`/arrows select, `a` accept, `c` correct, `x` reject, `m` missing); line-items panel; "Label a region" draw mode and manual label form; family-scope save auto-applies settings. |
| `src/pdf_field_lab/extract_eval.py`, `scripts/evaluate_local_extraction.py` | Local-document evaluation with optional gold manifest, rendered image-only copy for real Tesseract OCR, word-accuracy comparison against native text, and aggregate-only output (no raw values). |
| Tests | Added line-item grouping/negative/export coverage, manual-region server + family-rule trigger test, local-document aggregate-only evaluator test, and browser contract checks for the new controls/keyboard. |
| Docs | Updated open-items rows, evaluation contract, data-flow contract, exploration addendum, and this record. |

### Verification evidence

- Focused tests: 43 passed before the final full run; `ruff check src tests scripts` clean; `node --check browser/app.js` OK.
- Live Chrome CDP pass on synthetic invoice/report PDFs: keyboard accept/reject/missing/correct, copy toast + clipboard, preset/family apply (10 fields, 2 line items rendered), manual region label (`Voucher ID`, value `VCH-9001`, source manual, family scope), family-rule value `family-1-001` triggered, Report preset found/not_found states, 0 console errors. Temp PDFs, label store, Chrome profile, and screenshot were outside the repo and removed after the pass.
- Real public Form-6 sample (`data/samples/RAr0Lq2Avu.pdf`): native and real-Tesseract OCR runs both 0 predicted values / 0 false positives against empty gold; OCR word accuracy 0.955 (page 1 0.9296, page 2 0.9738).

### Still open

- **Human seeded-error study (`FFL-EXT-009`):** needs a named human reviewer to review seeded plausible-wrong suggestions and record detection rate, time, and remediation. The browser paths for remediation are verified; the human evidence is not.
- **Real invoice/report value accuracy (`FFL-EXT-007`, `FFL-EXT-010`):** no permitted local invoice/report with a gold manifest is in the repo. The public Form-6 probe measures abstention and OCR text quality only.
- **Model work:** remains gated deterministic-only by `FFL-D-extraction-model`; no dependency, weights, training, or external upload.
