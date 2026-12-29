# Exploration: document understanding, value NER, and extraction beyond field boxes

**Date:** 2026-12-28  
**Status:** Bounded exploration complete; S1–S4 deterministic slices implemented and locally tested 2026-12-28 (S1 in [addendum §11](#11-addendum-s1-implementation-2026-12-28); S2/S3/S4 in [addendum §12](#12-addendum-s2s3s4csv-and-evaluator-2026-12-28) and the [continuation record](2026-12-28-findings-reconciliation-and-extraction-execution.md#6-continuation-addendum-s2s3s4csv-evaluator-execution-2026-12-28)); model slice remains gated; browser/human study open  
**Active lens:** `L-EXT` — read and extract useful, source-grounded data from any PDF, with special focus on documents that have no fillable fields  
**Scope:** Exploration, external research, council-style lens review, and read-only local probes only. This record does not authorize implementation, new dependencies, model downloads, persistent user-data storage, training, external uploads, Git operations, or publication.

## 1. Recommendation

Add a **separate document-extraction lane** beside the existing fillable-field lane. Do not widen the field detector to treat printed invoices and reports as forms.

Start with a small, deterministic, review-first slice:

1. **Source-grounded extraction contract.** Every suggested value has a type, raw text, optional normalized value, page, bounding box, evidence source (`native_text` or `ocr`), method, and review state.
2. **Built-in value extraction.** Text-layer extraction first, OCR fallback for pages without usable text. Start with high-precision entities: dates, currency amounts, emails, phone numbers, tax/registration identifiers, and label-anchored identifiers such as invoice numbers. Names and organizations need either label anchoring or a later model experiment.
3. **“Extract data” view.** Show values as review chips linked to page and box. A user can accept, correct, relabel, reject, or mark “not found,” and can copy one value.
4. **JSON export first.** Export accepted values with provenance and schema/version metadata. Add CSV only for a defined flat table; do not silently flatten repeated line items or report panels.
5. **Built-in key-value presets.** Add invoice/receipt and report schemas after the first slice. Show explicit `not_found` and `ambiguous` states. Do not infer legal, medical, or financial conclusions.
6. **Local user labels.** Let users highlight text or a region, name an entity, and correct wrong guesses. Save approved examples locally, tied to the document SHA-256 and an explicit document family. Keep predictions and corrections separate. Provide delete, export, and scope controls before collecting examples.
7. **Learned suggester later.** Begin with transparent family-scoped dictionaries and label-proximity rules derived from approved examples. Train or enable a local model only after approved examples exist and a document-family-held-out evaluation shows a real gain over the deterministic baseline.

Do not begin with a fine-tuned LayoutLM-style model, a VLM parser, or automatic retraining. The evidence does not yet justify their cost, licensing, grounding risk, or user-data lifecycle.

## 2. Why this lens is active

The existing field lane answers: **“What can be filled in?”** On printed invoices, reports, and receipts, the correct answer can be **zero fields**. That is abstention, not necessarily a detector defect.

The proposed lens asks a different question: **“What useful facts are stated here, where are they, and can a person verify them?”** This expands the product from empty-box discovery to reading and structuring document content. It also creates a better training signal: entity spans and value corrections, not only field boxes.

The lens is not a claim that every PDF needs extraction, that zero-field output is wrong, or that a general model will work across domains. Those are hypotheses to test.

## 3. Live context and baseline evidence

### Existing capabilities and missing primitives

| Primitive | Current state | Evidence / path | Extraction-lane implication |
|---|---|---|---|
| Native and vector/OCR span geometry | Exists for field detection and export | `src/pdf_field_lab/semantic_detect.py`, `src/pdf_field_lab/raster_cv.py`, `src/pdf_field_lab/analysis.py` | Reuse page/text/box extraction concepts; do not couple extraction to field acceptance. |
| Field contract and review | `FieldSpec`, review manifest, hash-bound receipts | `src/pdf_field_lab/models.py`, `src/pdf_field_lab/review_diff.py` | Review semantics are valuable, but values need their own entity/value contract and review states. |
| Label governance | Candidate events, fail-closed trainable view, zero verified records | `data/labels/`, `src/pdf_field_lab/label_policy.py`, `docs/open-items.md` | Extend governance to entity spans later; never auto-promote suggestions. |
| Label-intent NER | Tags field-label intent only | `src/pdf_field_lab/label_ner.py` | Not document-value NER. Do not present it as general NER. |
| Advisory field-type reranker | Parked; weak holdout; off by default | `src/pdf_field_lab/target_model.py`, `FFL-RANK-007` | Do not revive as an extraction solution. |
| General value NER / KV extraction | Missing | `src/pdf_field_lab/` has no general document-entity or extraction pipeline | This is the gap. |
| User-trainable local NER | Missing | No local span-label store, family model, or extraction review UI | Needs a privacy and lifecycle contract before implementation. |

### Read-only seed probe

Three local user PDFs were probed without copying their bytes or values into the repo. The probe used a throwaway environment, `pymupdf` text extraction, simple candidate regexes, and `analyze(..., run_raster=False)`. Counts are signals for candidate generation, not accuracy claims.

| Probe document | Pages | Text chars | Current `logical_fields` | Simple regex hits (dates / amounts / emails / phones / tax IDs / key-value lines) |
|---|---:|---:|---:|---|
| GST invoice | 1 | 1,484 | 0 | 0 / 2 / 1 / 2 / 1 / 19 |
| Lab report | 7 | 13,843 | 0 | 0 / 0 / 0 / 7 / 0 / 16 |
| Payment receipt | 1 | 656 | 0 | 3 / 0 / 0 / 2 / 0 / 4 |

Observations:

- All three are text-rich and returned **0 logical fields** with two expected warnings: no reviewed profile and no native AcroForm fields.
- The GST invoice has many colon-separated key-value lines and several high-signal entity patterns, yet the field lane correctly returns no fillable fields. This is direct product-gap evidence for a separate extraction lane.
- The phone-like count on the seven-page lab report is probably noisy because the probe regex is broad. This is a reminder not to treat regex hits as facts.
- The probe did not measure OCR quality, text/bbox alignment, true entity recall, or user demand. Those remain open experiments.

## 4. Lens and sub-lens map

| ID | Sub-lens / question | Current frontier | Main gaps | Review state |
|---|---|---|---|---|
| `L-EXT-01` | **Source grounding:** Can every value be traced to page text and a box? | Field lanes already use page coordinates; OCR provides word boxes. | Offset-to-box mapping, multi-line values, reading order, rotated pages, mixed native/OCR pages. | Candidate, needs experiment. |
| `L-EXT-02` | **Built-in value extraction:** Which entities can rules extract reliably? | Regex and label rules are cheap, local, explainable. | Entity taxonomy, locale formats, label anchoring, name/org extraction, false-positive control. | Candidate, first slice. |
| `L-EXT-03` | **Key-value understanding:** Which value belongs to which field? | Invoices, receipts, and reports have recurring field families. | Repeated line items, tax/total relationships, report panels, `not_found` and ambiguity. | Candidate, second slice. |
| `L-EXT-04` | **Review-first UX:** Can users verify and correct values quickly? | Existing review chips/manifests for fields; Document AI/Prodigy patterns use prediction-plus-correction. | Entity chips, source highlight, accept/edit/reject/missing, keyboard paths, review burden. | Candidate, first slice. |
| `L-EXT-05` | **User-trainable local NER:** How do examples improve suggestions safely? | User highlight/correction patterns exist in annotation tools. | Schema vs examples, family definition, scope, conflicts, deletion, local store, held-out evaluation. | Proposed, gated. |
| `L-EXT-06` | **Export and downstream use:** What output is useful without lying? | JSON/CSV are familiar and portable. | Versioned JSON contract, repeated records, provenance, null/unknown semantics, CSV scope. | Candidate, JSON first. |
| `L-EXT-07` | **Evaluation and trust:** How do we know extraction is useful? | Field evaluation uses precision/recall/assignment; KIE research adds grouping. | Per-type value accuracy, bbox grounding, KV association, repeated rows, calibrated review routing, review burden. | Prerequisite. |
| `L-EXT-08` | **Privacy and lifecycle:** What stays local and for how long? | Sessions are local/temp; label governance is fail-closed. | Persistent label store, backups, delete/export, caches, OCR/model artifacts, logs, crash dumps. | Prerequisite decision. |

## 5. Multidirectional transfer pass

Stripped primitive: **a document contains located spans; a schema maps spans to typed values and relations; a reviewer turns suggestions into decisions; approved examples may improve future suggestions.** This primitive is not specific to invoices or forms.

| Direction | Fields / domains investigated | Mechanisms found | Promising links | Weak / failed links | Evidence | Uncovered areas |
|---|---|---|---|---|---|---|
| **Inbound** | NLP NER, document AI annotation, active learning, weak supervision, layout models, clinical entity relations | Schema-conditioned span detection; prediction-plus-correction; label functions; layout + OCR grounding | Reuse annotation/review patterns; deterministic rules first; family-scoped rules before models. | LayoutLM fine-tuning and VLMs are not drop-in local solutions; confidence is not truth. | GLiNER/GLiNER2, LayoutLMv3, Prodigy, Label Studio, Snorkel, Presidio | OCR-error propagation, multi-page table grounding, calibration on Fieldroom data. |
| **Outbound** | Personal document archive, research evidence tables, accessibility remediation, logistics, legal review, public administration | Evidence-linked field extraction, searchable indexes, review queues, redaction candidate lists | Source-grounded extraction can support private filing, research screening, accessibility triage, and document QA. | High-stakes decisions (medical, legal, eligibility, redaction) must not be automated from extraction alone. | Document AI, RadGraph-XL, RaLEs, REDIT, National Archives, UiPath, AWS | Real user demand and workflow validation; no interviews conducted. |
| **Vertical depth** | GST invoices/receipts, lab reports | Invoice arithmetic/tax semantics; repeated line items; report analytes, units, ranges, negation, dates | Invoice preset with reconciliation checks; report preset with explicit absence and no interpretation. | Treating all invoices or all lab reports as one schema; repeated values need grouping/relations. | Invoice Label Quality Reviewer persona; DocILE; RadGraph-XL; frontier critique | Written schema examples and counterexamples; multi-page line items. |
| **Vertical transfer** | Logistics bills of lading, contracts, public-sector records | Identifier validation, party/route fields, obligations, redaction candidates | Shared `ExtractedValue` + schema + review UI; domain-specific validators as adapters. | Contract obligations and redaction are relation/decision problems, not plain entity lists. | UiPath bill-of-lading fields; AWS logistics workflow; REDIT; MAPA | Domain-specific validation and legal/privacy review. |
| **Horizontal expansion** | Cross-industry document extraction | Source provenance, schema-guided fields, review-first correction, local persistence | One domain-neutral extraction contract can serve many document types. | A universal schema would hide domain semantics and create configuration complexity. | DocILE, ExtractBench, EuroDocBench | A minimal schema interface proven on two distinct families. |
| **Diagonal composition** | Accessibility + extraction; learning + personal documents; privacy + de-identification | Structured evidence + document structure can produce summaries, study aids, or redaction suggestions. | Independent probes: accessible document outline; private study-card generator from user-selected spans. | Not core to first slice; risk of scope drift or misleading summaries. | Luxembourg PDF accessibility review; educational test extraction; National Archives | Demand, safety, and whether extraction improves outcomes over existing tools. |
| **Upstream** | Text-layer quality, OCR preprocessing, document-family identification, schema authoring | Page classification, word boxes, skew/contrast handling, aliases, family assignment | Classify native vs OCR need; reuse raster preprocessing; let users name a family before saving examples. | Text length does not prove usable text/coordinates; family inference can misgroup documents. | `raster_cv.py`; SROIE; FUNSD; frontier critique | Measured OCR/bbox quality on representative scans. |
| **Downstream** | Filing, spreadsheet workflows, reconciliation, review, redaction triage | Versioned JSON/CSV, copy-one-value, provenance, review states | Accepted values feed search/filing/reconciliation; user labels improve suggestions. | CSV cannot naturally express nested line items or report panels. | Frontier critique; Google Document AI exports; labeling-tool exports | Downstream consumer examples and export contract validation. |
| **Feedback / return flow** | Corrections from review back into extraction | Accept/edit/relabel/reject/missing; family-scoped examples; held-out evaluation | Corrections become approved examples and benchmark evidence; failures expose schema/UI flaws. | Silent auto-training, mixed correction meanings, and family leakage create false confidence. | Prodigy, Label Studio active learning, Glean, frontier critique | Empirical user study of correction meaning and review burden. |
| **Abstraction** | Domain-neutral evidence/review primitives | `EvidenceSpan`, `ExtractedValue`, `DocumentSchema`, `ReviewDecision` | Reuse across field review and extraction review without sharing authority rules. | Sharing a mutable model object would blur field authority and value suggestions. | Existing project review contracts; this exploration | Formal schema and migration design not yet written. |
| **Specialization** | GST tax fields, medical report fields, contract clauses | Alias sets, arithmetic checks, units/ranges, clause relations | Presets and validators add value without changing the core span contract. | Domain-specific rules can be brittle across vendors and locales. | Invoice Label Quality Reviewer; DocILE; ExtractBench | Vendor/locale variation and negative examples. |
| **Scale and environment** | One document → personal archive; low-power offline machine | Bounded page budgets, caching, batch review, local storage | Local-first handles private documents at small scale; batch mode can amortize review. | Large PDFs, multi-page tables, memory/latency, and disk retention need limits. | Existing system-corpus resource-budget findings; frontier critique | CPU latency/memory benchmark before any model dependency. |
| **Inverse / substitute** | Redaction/de-identification instead of extraction | Detect sensitive spans, then remove or flag them | Same span-grounding and review UI can support privacy review. | Redaction is high-consequence; false negatives can expose data, false positives can hide content. | National Archives; REDIT; Presidio | Treat as later independent lens; do not conflate with first slice. |
| **New-field formation** | Locally verifiable document memory / evidence layer | Evidence-linked values plus user corrections form a private, auditable document index. | Could become an independent research instrument for document-family learning under privacy constraints. | No evidence yet for product demand or model-generalization claims. | This exploration | Bounded experiment only after core extraction contract exists. |

### Individual transfer records

| ID | Source → target | Transferable mechanism | Shared invariants | What differs / breaks | Required adaptation | Falsifier / evidence | Disposition |
|---|---|---|---|---|---|---|---|
| `TR-EXT-01` | Annotation tools → Fieldroom review | Prediction is pre-highlighted; user confirms, edits, relabels, rejects, or marks missing. | Human decisions must be separate from model suggestions; preserve provenance. | Fieldroom must also anchor spans to PDF page boxes and local files. | Add entity review states and source highlight; do not overwrite original prediction. | Users cannot reliably verify or correct seeded wrong values without excessive effort. | Admit for UX design; test with seeded errors. |
| `TR-EXT-02` | Weak supervision / Snorkel → family rules | Multiple imperfect rules can propose labels or abstain; conflicts are visible. | Rules are fallible suggestions, not authority. | Full label model/denoising adds complexity for a local small app. | Start with small alias dictionaries and label-proximity rules; show rule source. | Rules conflict so often that review burden increases or rules do not beat manual entry. | Defer full label model; use transparent family rules first. |
| `TR-EXT-03` | Document AI schema + examples → local trainable NER | Define fields/types/descriptions before labeling examples; separate schema from examples. | Renaming/changing schema affects learned behavior and must be explicit. | No cloud training loop or automatic retraining; local family scope required. | Add editable schema, family assignment, explicit “this document vs this family” scope. | Users cannot identify family scope or corrections conflict across templates. | Admit design for `FFL-EXT-005`; no training yet. |
| `TR-EXT-04` | Invoice/receipt KIE benchmarks → Fieldroom | Per-field localization, association, repeated line items, arithmetic checks. | Raw and normalized values must stay distinct; absence is a valid label. | Benchmarks use their own schemas/annotations; performance does not transfer automatically. | Build Fieldroom seed set with synthetic plus permitted local documents; split by family. | Deterministic rules meet target with lower cost, or benchmark gains disappear on Fieldroom docs. | Prerequisite `FFL-EXT-007`; model experiment deferred. |
| `TR-EXT-05` | Clinical entity/relation extraction → report preset | Entities, negation, measurements, units, and relations matter; extraction is not diagnosis. | Source-visible evidence only; no medical advice. | Clinical validation, privacy, and regulatory constraints far exceed a local prototype. | Limit first report preset to report date, patient/provider names, test names, values, units, reference range; explicit “not medical advice.” | Users mistake extracted values for clinical interpretation or values lack source grounding. | Bounded first slice only; no clinical claims. |
| `TR-EXT-06` | National Archives / REDIT de-identification → inverse extraction | Same span detection can flag sensitive entities for review/removal. | Local processing, source spans, human verification. | Redaction errors are consequential and irreversible in copies; legal/policy review required. | Independent experiment later; always redact a copy and preserve original with audit trail. | Redaction false-negative/positive rates unacceptable under independent review. | Deferred independent lens, not first slice. |
| `TR-EXT-07` | Document AI / labeling-tool exports → JSON/CSV | Structured export with provenance and review state; labeling tools export annotations. | Schema version, null/unknown distinction, and repeated-record handling. | CSV flattens nested/repeated data; user spreadsheet needs may differ from annotation export. | JSON primary contract with provenance; CSV limited to flat accepted rows; document schema in export. | Downstream consumers cannot use the JSON/CSV without hidden transformations or lose repeated records. | Admit for `FFL-EXT-003`/`FFL-EXT-006` design. |

## 6. External research findings

All sources were accessed or surfaced on 2026-12-28. Sources establish external capability and design patterns, not Fieldroom accuracy or user demand.

### 6.1 Technical approaches

| Approach | What sources support | Limits for Fieldroom | Licensing / dependency notes | Recommended use |
|---|---|---|---|---|
| **Deterministic text/OCR + layout/rules** | Native text preserves text and often coordinates; OCR supplies word boxes; regex/label/proximity rules are explainable and cheap. PaddleOCR PP-StructureV3 documents local CPU use and coordinate output. | Brittle across vendors/layouts, noisy scans, ambiguous totals, multi-column reading order, and OCR error propagation. | PaddleOCR toolkit is Apache-licensed per technical report, but check exact model/weight/dependency licenses. | **Baseline and first slice.** Use as independent validator for later models. |
| **GLiNER / GLiNER2** | Compact local encoder NER; labels can be specified at inference; GLiNER2 adds schema-conditioned NER and structured extraction; CPU-first claims; GLiNER2 demo reports 205M parameters and Apache-2.0. | Text-only; predicted span must be mapped back to original PDF/OCR boxes; may pick wrong repeated value; accuracy on Fieldroom docs unverified. | Verify exact checkpoint/package license; code license is not weight/data license. | **Bounded experiment after deterministic baseline**, not first-slice dependency. |
| **LayoutLM / LayoutLMv3 / LayoutXLM** | Multimodal text+layout models with form/receipt results; strong when fine-tuned on representative layouts. | Needs OCR tokens/boxes and task-specific fine-tuning; not a schema/JSON engine; checkpoints may have restrictive licenses. LayoutLMv3 base model card states CC BY-NC-SA 4.0. | Commercial-use risk for some weights; evaluate code, weights, and data separately. | Only if labeled layout evidence shows material uplift and license is acceptable. |
| **Donut / OCR-free image-to-JSON** | End-to-end document parsing; reported CORD results and fine-tuned checkpoints. | Generated text may lack trustworthy word-level bbox citations; layout/domain shift and hallucination risk. | Checkpoint commercial terms not established by repo excerpt. | Experiment on a narrow stable family with independent checks; not default. |
| **Small VLMs (e.g., SmolVLM)** | Can answer schema-oriented questions over page images; compact/on-device claims. | “On-device” does not prove CPU latency/accuracy; may invent or normalize values; bbox grounding must be added and checked. | Check exact checkpoint and quantized artifact license. | Optional escalation experiment only; evidence-constrained prompts and post-validation. |
| **PP-StructureV3 / OCR layout platform** | Local CPU inference, JSON/Markdown output, fine-grained coordinates; useful layout/table baseline. | Adds heavy dependency; OCR/layout errors propagate; not a user-trainable extraction workflow. | Verify weights and dependencies. | Benchmark as an alternative/validator if dependency cost is acceptable. |

Primary sources: [GLiNER](https://github.com/urchade/GLiNER), [GLiNER2](https://github.com/fastino-ai/GLiNER2), [GLiNER2 EMNLP demo paper](https://aclanthology.org/2025.emnlp-demos.10.pdf), [LayoutLMv3 paper](https://arxiv.org/html/2204.08387), [LayoutLMv3 model card](https://huggingface.co/microsoft/layoutlmv3-base), [Donut](https://github.com/clovaai/donut), [SmolVLM model card](https://huggingface.co/HuggingFaceTB/SmolVLM-Instruct), [PP-StructureV3 docs](https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-StructureV3/PP-StructureV3.html).

### 6.2 User-trainable and review-first patterns

- **Select text, then name the field.** Google Document AI’s labeling console lets users select a schema field and highlight its value with a box/selection tool; descriptions and data types exist; candidates can be pre-populated for confirmation/correction. ([label documents](https://docs.cloud.google.com/document-ai/docs/label-documents), [custom extractor mechanisms](https://docs.cloud.google.com/document-ai/docs/ce-mechanisms))
- **Separate schema from examples.** Document AI exposes field names, types, occurrence constraints, and descriptions; enabled labels determine what the extractor targets. Schema edits must be explicit because they affect learned behavior. ([training overview](https://docs.cloud.google.com/document-ai/docs/training-overview))
- **Make corrections explicit and reusable.** Prodigy pre-highlights predictions and asks users to correct NER spans; Label Studio supports importing predictions, reviewing/correcting them, and exporting annotations; active learning prioritizes uncertain examples. ([Prodigy NER](https://prodi.gy/docs/named-entity-recognition), [Label Studio predictions](https://labelstud.io/guide/predictions.html), [active learning](https://docs.humansignal.com/guide/active_learning))
- **Rules as imperfect proposals.** Snorkel represents knowledge as labeling functions that can propose or abstain; functions can overlap/disagree, and denoising adds complexity. ([Snorkel paper](https://link.springer.com/article/10.1007/s00778-019-00552-1), [Stanford AI Lab weak supervision](http://ai.stanford.edu/blog/weak-supervision))
- **Local recognizers and models are feasible, but distinct.** Microsoft Presidio supports custom pattern/deny-list/context recognizers and custom NER training. Local inference does not prove local training speed or complete privacy. ([custom recognizers](https://presidio.dataprivacystack.org/analyzer/adding_recognizers), [custom NLP models](https://presidio.dataprivacystack.org/analyzer/customizing_nlp_models), [training](https://presidio.dataprivacystack.org/analyzer/nlp_engines/spacy_stanza))

**What the sources do not establish:** a universal minimum number of examples, optimal automatic document-family inference, reliable local training speed on ordinary desktops, or a guaranteed privacy property of the whole stack.

### 6.3 Benchmarks, cross-domain evidence, and counterevidence

- **Document understanding benchmarks:** DocILE covers information localization/extraction, line-item grouping, and field type/location evaluation; ExtractBench stresses schema-guided extraction, absent fields, traceability, and document diversity; EuroDocBench compares simple keyword/regex baselines with layout-aware and VLM methods and reports strong text-track rule performance but weaker scan-track performance. Sources: [DocILE](https://github.com/rossumai/docile), [DocILE paper](https://arxiv.org/html/2302.05658), [ExtractBench](https://github.com/levantolabs/extract-bench), [EuroDocBench](https://github.com/sinceaihq/eurodocbench).
- **Receipt/invoice benchmarks:** CORD, SROIE, and ReceiptBench provide receipt fields/boxes/evaluation patterns. DocILE includes business-document line items. These are external fixtures, not reviewed Fieldroom gold labels. Sources: [CORD](https://github.com/clovaai/cord), [SROIE dataset description](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE), [ReceiptBench](https://aclanthology.org/2026.acl-long.2135.pdf), [DocILE](https://github.com/rossumai/docile).
- **Medical reports:** RadGraph-XL and RaLEs show that clinical extraction involves entities, relations, anatomy/modality context, and expert annotation; extraction is not diagnosis. Sources: [RadGraph-XL](https://aclanthology.org/2024.findings-acl.765.pdf), [RaLEs](https://proceedings.neurips.cc/paper_files/paper/2023/file/eb5683d06bdef51ed4dff644908eef4b-Paper-Datasets_and_Benchmarks.pdf), [DUE benchmark](http://datasets-benchmarks-proceedings.neurips.cc/paper_files/paper/2021/file/069059b7ef840f0c74a814ec9237b6ec-Paper-round2.pdf).
- **Legal, public administration, logistics, education, accessibility, personal archives:** REDIT and MAPA cover personal-data detection/de-identification; UiPath documents bill-of-lading fields; AWS describes extraction plus human review for logistics; the National Archives describes de-duplication and named-entity extraction for archival classification with records-manager approval; public-sector redaction research and accessibility reviews show high-consequence privacy/accessibility limits. Sources: [REDIT](https://ceur-ws.org/Vol-3033/paper58.pdf), [MAPA](http://www.lrec-conf.org/proceedings/lrec2022/workshops/LEGAL/pdf/2022.legal-1.12.pdf), [UiPath](https://docs.uipath.com/document-understanding/automation-cloud/latest/user-guide/bills-of-lading-ml-package), [AWS](https://aws.amazon.com/blogs/architecture/automate-document-processing-in-logistics-using-ai), [National Archives](https://cdn.nationalarchives.gov.uk/documents/alexa-is-this-a-historical-record.pdf), [redaction toolkit](https://nationalarchives.gov.uk/terms-and-conditions/takedown-and-reclosure-policies/reclosure-policy/redaction-toolkit), [educational test extraction](https://www.scitepress.org/PublishedPapers/2021/105245/105245.pdf), [Luxembourg PDF accessibility review](https://accessibilite.public.lu/en/news/2023-04-28-des-pdf-majoritairement-inaccessibles.html).
- **Grouping and evaluation:** KIEval distinguishes entity-level and group-level evaluation; DocILE evaluates localization and line-item grouping. This supports measuring key-value association and repeated rows separately from isolated span accuracy. Sources: [KIEval](https://arxiv.org/html/2503.05488v2), [DocILE](https://github.com/rossumai/docile).
- **Counterevidence / limits:** Rules are not always easier or more robust than models; more examples do not always help; active learning may make workflows less predictable; confidence scores may be uncalibrated and differ by model/field/OCR quality; local-first is a whole-stack claim; extraction outputs should not drive medical, legal, eligibility, grading, or automatic redaction decisions without domain validation and human authority.

## 7. Opportunity and hypothesis inventory

| ID | Opportunity / hypothesis | Value | Evidence and uncertainty | Admission / disposition | Resulting work |
|---|---|---|---|---|---|
| `O-EXT-01` | Separate extraction lane with source-grounded span/value contract. | Product + extensibility: works when field count is zero; reusable across document types. | Baseline probe shows text-rich zero-field PDFs; existing review/geometry primitives are reusable. Offset/bbox mapping unproven. | **Admit for first slice** after owner go-ahead. | `FFL-EXT-001` |
| `O-EXT-02` | Deterministic built-in entity extraction for high-precision types. | Practical utility, explainability, low cost. | Rules can find strong patterns cheaply, but names/orgs and locale variants are harder; regex counts include false positives. | **Admit for first slice** with limited entity set and explicit review states. | `FFL-EXT-002` |
| `O-EXT-03` | “Extract data” view with review chips, source highlight, copy-one-value, and JSON export. | UX and downstream utility; gives users immediate value without models. | Annotation-tool patterns support prediction-plus-correction; review burden on Fieldroom docs unmeasured. | **Admit for first slice.** | `FFL-EXT-003` |
| `O-EXT-04` | Key-value presets for invoices/receipts and reports, including `not_found` and `ambiguous`. | Higher-level utility; reduces schema setup. | DocILE/extraction benchmarks show field/localization/absence challenges; repeated rows need relations. | **Admit after first slice**; limit to scalar fields first, then repeated rows. | `FFL-EXT-004` |
| `O-EXT-05` | Local user-label capture: highlight text/region, name entity, correct/reject, save approved examples tied to document hash and family. | Learning loop; better training labels; user control. | Document AI/Label Studio patterns support explicit review; family assignment and deletion semantics unresolved. | **Admit design after first slice**; storage decision required before collection. | `FFL-EXT-005`, `FFL-D-extraction-storage` |
| `O-EXT-06` | Family-scoped learned suggester from approved examples. | Personalization without cloud. | Weak supervision/active learning show possibilities; no universal example threshold or proven local training. | **Gated**: transparent rules first; model only with held-out family evidence. | `FFL-EXT-006` |
| `O-EXT-07` | Optional local model (GLiNER2) benchmark against deterministic baseline. | Potential recall on varied text/entities. | CPU-first/Apache claims exist; Fieldroom accuracy, bbox grounding, latency, license unverified. | **Parked experiment**; do not block first slice. | `FFL-EXT-007` (benchmark), later experiment |
| `O-EXT-08` | Extraction evaluation contract and seed gold set. | Trustworthy decisions; prevents headline-metric illusions. | External benchmarks exist; no Fieldroom extraction gold set or real user tasks yet. | **Prerequisite / parallel P1.** | `FFL-EXT-007` |
| `O-EXT-09` | Local data-flow, storage, retention, delete/export contract. | Privacy promise, user trust, safe user labels. | Local-first whole-stack gap identified by reviewer; no storage decision yet. | **Prerequisite decision for `O-EXT-05`.** | `FFL-EXT-008`, `FFL-D-extraction-storage` |
| `O-EXT-10` | OCR readiness classification and explicit unsupported states. | Prevents silent failure on scans/rotated/mixed pages. | OCR errors propagate; text length does not prove usable text/boxes. | **Needed before claiming “any PDF.”** | Part of `FFL-EXT-001`/`FFL-EXT-007` |
| `O-EXT-11` | Relation/group extraction: invoice line items, tax/total relationships, report panels/negation. | Deeper utility and correctness. | DocILE and clinical benchmarks show grouping/relations matter; much harder than spans. | **Deferred to later phase.** | Future task under `FFL-EXT-004` |
| `O-EXT-12` | Seeded-error review study to test whether users catch plausible wrong extractions. | Validates review-first UX; guards against false confidence. | Frontier review warns fluent wrong values can pass acceptance; no test yet. | **Plan for first-slice validation.** | Accept criterion for `FFL-EXT-003` |
| `O-EXT-13` | Private document archive / evidence-table / accessible-outline probes. | Outbound transfer and possible independent experiments. | Research shows workflow patterns, not Fieldroom demand. | **Preserve as outbound opportunities**; not first slice. | Future exploration, no task yet |
| `O-EXT-14` | Redaction/de-identification inverse probe using same span contract. | Public-sector/personal privacy value. | REDIT/National Archives show demand and risk; high-consequence. | **Deferred independent lens**; requires separate safety review. | Future exploration |
| `O-EXT-15` | CSV contract for flat accepted values; JSON for nested/repeated/provenance. | Spreadsheet compatibility without losing structure. | CSV limitations identified by frontier review; consumer examples absent. | **Decision with `FFL-EXT-003`.** | `FFL-D-extraction-csv` |

## 8. Council and independent research review

### 8.1 Canonical persona council

The Council Orchestrator resolver was run read-only. It selected `/Users/pranay/Downloads/Understanding_Personas_24sep` with high confidence (`explicit current canonical pointer`). Six expanded persona documents were inspected and applied as lenses. **These were applied by the coordinating agent; they were not run as separate independent persona agents.**

| Seat (persona ID) | Lens contributed | Finding that affected this record |
|---|---|---|
| Local-First Product Strategist (`PER-950995`) | Local-first must be a whole product promise with backup, portability, delete, and hardware limits. | Do not market “local” until caches, label store, exports, backups, and optional model downloads are covered. |
| Form Experience Designer (`PER-0795`) | Minimize input burden; design validation, review, error recovery, and resumability. | Review chips need clear correction paths and explicit missing/unknown states; avoid forcing users to re-enter data. |
| Invoice Label Quality Reviewer (`PER-COV-0086`) | Visible evidence, arithmetic/tax reconciliation, ambiguity labels, no inference beyond source. | Invoice preset must preserve raw vs normalized values, support `not_found`/`ambiguous`, and not silently infer tax values. |
| Model Validation Scientist (`PER-PDEV-0427`) | Independent validation, leakage control, calibration, subgroup/regime analysis, validated-use boundaries. | Evaluate by document family and held-out family; no headline accuracy claim from a mixed benchmark. |
| AI/Deterministic Boundary Architect (`PER-WPSYS-0009`) | Models handle ambiguity; deterministic checks own calculable/verifiable truth; human gates for consequential actions. | Use deterministic rules/validators first; treat model output as suggestion; confidence is not authority. |
| Sensitive Data & Agent Privacy Architect (`PER-WPSYS-0027`) | Least-privilege handling of PII across memory, tools, logs, and model calls. | Define data-flow, retention, and deletion rules before collecting user examples; keep raw values out of logs and fixtures. |

### 8.2 Research seats and frontier challenge

Four `researcher-web` subagents returned independent briefs (three research seats plus one frontier reviewer). They are same-model, separate-context research agents; this is not human review or multi-model validation.

- **NER Architecture Seat:** recommended hybrid pipeline: native text + OCR, deterministic candidates/validators, GLiNER/GLiNER2 selectively, grounded page/bbox provenance, explicit abstention, per-field evaluation. Noted LayoutLMv3 license and VLM grounding risks.
- **Trainable UX Seat:** recommended select/name field, schema separate from examples, prediction review with durable feedback, family-scoped examples, visible privacy boundary; delay automatic retraining and general rule languages.
- **Cross-Domain Product Seat:** found strong transferable mechanisms across medical, legal, logistics, scientific, education, accessibility, personal archive, and public administration, with high-consequence boundaries; recommended a low-stakes evidence-linked workflow first.
- **Frontier Reviewer Seat:** challenged the plan with 12 findings: zero fields is not detector failure; NER is not key-value/relations; bbox grounding must be verified; schemas hide repeated/hierarchical data; model choice is an experiment; learning contract/family scope is undefined; review can create false confidence; OCR is a product dependency; one score hides failure classes; exports need contracts; cross-domain transfer is risky; locality needs a data-flow/deletion spec.

### 8.3 Reconciliation of review into this record

Material findings were integrated as: separate-lane framing (`O-EXT-01`), deterministic-first sequence, explicit `not_found`/`ambiguous` states, family-scoped examples with apply-scope controls, seeded-error review criterion, per-type/grounding/association/review-burden evaluation, JSON-first export with CSV limits, OCR readiness/unsupported states, and storage/privacy decision before label collection. No reviewer proposed a first-slice reason to require a model dependency.

## 9. Experiment and implementation gate

### Proposed first slice (only after owner go-ahead)

**S1 — Source-grounded extraction view** (`FFL-EXT-001`, `FFL-EXT-002`, `FFL-EXT-003`):

- Work from existing page text/OCR spans; keep extraction independent of `logical_fields`.
- Suggested value record (design target, not yet implemented): entity type, raw text, optional normalized value, page, top-origin bbox in PDF points, source (`native_text`/`ocr`), method/rule id, optional confidence (non-authoritative), review state (`suggested`, `accepted`, `corrected`, `rejected`, `missing`), document SHA-256, schema version.
- Start with rule-based high-precision types and explicit label anchors; no model download in S1.
- UI: “Extract data” beside the field view; chip list linked to page highlight; copy one value; accept/correct/reject; filter by type; explicit empty/unsupported state.
- Export JSON with schema version and provenance; CSV only if flat/defined, otherwise mark as pending decision.
- Acceptance evidence: GST invoice and report probes still return zero fillable fields yet produce candidate values with valid in-page boxes; every suggestion can be traced to a source span; no raw values in logs; seeded-error detection review; synthetic/controlled fixtures plus permitted local probes; tests for missing/ambiguous and OCR fallback.

### Later slices

| Slice | Scope | Preconditions / falsifier |
|---|---|---|
| **S2 — Key-value presets** (`FFL-EXT-004`) | Invoice/receipt scalar pairs; report date, patient/provider, test names, values, units, reference range; copy/export table; explicit absent/ambiguous. | S1 works without field targets; scalar preset evaluation shows acceptable precision/recall and review burden; no clinical/legal diagnosis or advice. |
| **S3 — Local user labels** (`FFL-EXT-005`) | Highlight text/region, name entity, correct/relabel/reject, explicit “this document vs this family” scope; approved examples tied to document hash; delete/export/list; separate prediction vs correction. | `FFL-D-extraction-storage` decided; data-flow test proves no hidden egress; users can understand scope and delete data. |
| **S4 — Learned suggester** (`FFL-EXT-006`) | Transparent family dictionaries/label rules; optional local NER only after evidence. | At least a pre-registered threshold of approved examples across multiple families and a family-held-out comparison beats deterministic baseline on value accuracy, association, bbox validity, and review burden. Falsifier: no uplift or overfit; keep deterministic. |

### Bounded experiments

| ID | Hypothesis | Method / baseline | Metrics / falsifier | Status |
|---|---|---|---|---|
| `E-EXT-01` | Deterministic rules on text/OCR can produce useful, grounded values on text-rich invoices/reports/receipts. | Manual extraction baseline; simple regex/label rules; controlled synthetic and permitted local probes; native vs OCR split. | Per-type precision/recall/F1, raw & normalized exact match, bbox validity, `not_found` accuracy, review burden; falsifier: no useful uplift over manual or floods false positives. | Proposed; no code yet. |
| `E-EXT-02` | A local encoder (e.g., GLiNER2) adds enough recall to justify dependency and license. | Same fixture as `E-EXT-01`; rules vs model vs hybrid; CPU latency/memory; exact checkpoint license check. | Value accuracy, association, bbox grounding, latency/memory, license; falsifier: rules meet target at lower cost or model lacks grounded uplift. | Parked; not run. |
| `E-EXT-03` | Approved family-scoped examples improve suggestions under family-held-out evaluation. | Baseline rules vs family rules vs learned suggester; split by document family/vendor/template. | Held-out value/association accuracy, correction rate, review time; falsifier: no gain or template memorization. | Proposed; gated on S3. |
| `E-EXT-04` | Review-first chips help users detect wrong values rather than rubber-stamp them. | Seed plausible wrong dates/totals/identifiers; compare review interface states. | Error detection rate, time, acceptance behavior; falsifier: reviewers miss seeded errors at unacceptable rate. | Proposed; needs UX design. |
| `E-EXT-05` | The same contract works across invoice and report families without a universal schema. | One synthetic invoice + one synthetic report + one local permitted document per family; swap schema presets. | Separate schema fields/validators, no forced shared semantics; falsifier: contract requires heavy family-specific rewrites. | Proposed; later. |
| `E-EXT-06` | Local data-flow and storage contract prevents raw value leakage. | Inspect logs, exports, caches, sessions, and label store; deletion/export test. | No raw values in logs/tracked fixtures; delete removes all copies; falsifier: any hidden egress or undeletable copy. | Prerequisite design; no store yet. |

### Implementation gate

**No implementation is authorized by this record.** The next executable step is owner go-ahead for S1 (`FFL-EXT-001`–`FFL-EXT-003`), with `FFL-EXT-007` evaluation design and `FFL-EXT-008` / `FFL-D-extraction-storage` privacy-lite design started in parallel where independent. Until then, do not add dependencies, train models, store user labels, change UI, or create tracked extraction fixtures from personal documents.

## 10. Decisions, open questions, and persistence

### Working decisions (agent recommendation, not owner approval)

1. Keep the fillable-field lane and extraction lane separate. Zero fields is valid abstention.
2. Start with deterministic text/OCR extraction and review chips, not a model dependency.
3. JSON is the primary export with provenance; CSV is a later flat-table convenience.
4. User labels are review-first, local, document-hash-bound, and family-scoped; predictions stay separate from accepted corrections.
5. No raw personal values, source bytes, photos, or signatures in docs, logs, receipts, or tracked fixtures.

### Open owner decisions / unknowns

| ID | Decision / question | Options | Impact |
|---|---|---|---|
| `FFL-D-extraction-storage` | Where and how long do approved examples and export artifacts live? Encryption? Backup? Delete/export? | Temp-only session; local app-data store with explicit retention; user-selected folder. | Blocks S3 label collection; affects privacy promise and recovery. |
| `FFL-D-extraction-model` | May a later slice add a local model dependency/weights download? | Deterministic-only; optional built-in local model; skip models. | Affects package size, license, hardware, latency, and offline promise. |
| `FFL-D-extraction-csv` | What is CSV allowed to contain? | Flat accepted rows only; one row per value with document/page/type; no CSV until user examples exist. | Affects export contract and downstream spreadsheet use. |
| Open unknown | Which entity types and report/invoice fields are actually useful to target users? | User research / synthetic scenarios / permitted local examples. | Prevents building a broad taxonomy nobody needs; no user interviews have been done. |
| Open unknown | What OCR/bbox quality exists on target scans and mixed PDFs? | `E-EXT-01`/`E-EXT-02` measurements. | Determines whether “any PDF” is an honest claim. |

### Local Lab persistence

| Artifact | Verified path | Contents | Status |
|---|---|---|---|
| This exploration record | `docs/exploration/2026-12-28-document-understanding-ner-and-extraction.md` | Lens map, transfer records, research sources, opportunity/task inventory, council review, experiments, gate | Written 2026-12-28; documentation-only. |
| Exploration map update | `docs/detection-benchmark.md` | Link to this record and extraction evaluation requirements | Updated 2026-12-28. |
| Canonical task register | `docs/open-items.md` | Proposed `FFL-EXT-*` tasks and extraction decisions | Updated 2026-12-28; no task started. |
| Docs index | `README.md` | Discoverability link to this record | Updated 2026-12-28. |

**Not persisted / not available:** raw personal values or copies of probe PDFs (intentionally omitted); OCR/ground-truth annotations; model benchmark results; user interviews or demand evidence; independent human review. No commit, push, deployment, training, or external upload was performed.

### Bounded saturation statement

Within the documented scope and investigation (live project context, seed probe, external research, six canonical persona lenses, three research seats, one frontier challenge seat, and transfer/opportunity reconciliation), no further material **admitted and independently executable** extraction-lane work was identified beyond the proposed slices and experiments above. This is not a claim that the frontier is exhausted: open unknowns remain around user demand, OCR/bbox quality, entity/relation scope, local model uplift, storage/retention, and high-consequence redaction/clinical/legal use. Reopen this lens when S1 evidence arrives, when a model/license or storage decision changes, or when user feedback materially changes the schema or workflow.

## 11. Addendum: S1 implementation (2026-12-28)

S1 was executed after owner authorization. This addendum records what changed; the
earlier exploration and gate text above are preserved as historical record.

- New extraction lane: `src/pdf_field_lab/extraction.py` (`ExtractedValue`,
  `ExtractionReport`, deterministic rules, native/OCR page routing, review merge,
  JSON export builder). It stays separate from `logical_fields`.
- Server: sessions persist `extraction.json` and `extraction-reviews.json`;
  routes `GET /api/sessions/{id}/extraction`,
  `PUT /api/sessions/{id}/extraction/review`, and
  `GET /api/sessions/{id}/extraction/export`; resume preserves reviews; extraction
  failure does not fail upload.
- Browser: “Extract data” tab beside the field map with value chips, type filters,
  page overlay, accept/correct/relabel/reject/missing, copy-one-value, export link,
  and explicit empty/unsupported states.
- Evaluation: `docs/extraction-evaluation.md`, `src/pdf_field_lab/extract_eval.py`,
  `scripts/evaluate_extraction.py`, `tests/test_extract_eval.py`; synthetic seed
  baseline 12/12 with stated limits.
- Privacy: `docs/extraction-dataflow.md` covers S1 data flow, retention, deletion,
  logging, and egress; user-label storage remains gated by
  `FFL-D-extraction-storage`.
- New tasks: `FFL-EXT-009` (browser visual + seeded-error review) and
  `FFL-EXT-010` (evaluator extension for OCR/rotated/multi-line/local/family-held-out).
- Full findings inventory, dispositions, and task batches: see
  [findings reconciliation and execution record](2026-12-28-findings-reconciliation-and-extraction-execution.md).
- Not done: no S2 presets, no local user labels, no model dependency or training,
  no CSV export, no commit/push/deploy, no real browser visual review, no human
  seeded-error study, no OCR quality measurement.

## 12. Addendum: S2/S3/S4/CSV and evaluator (2026-12-28)

S2, S3, S4, CSV export, and the evaluator extension were executed after the
owner said "continue on all identified tasks". Earlier slices and gates above
remain as historical record. Full detail is in the continuation record.

- **S2 presets (`FFL-EXT-004`, scalar scope):** `invoice_receipt` and `report`
  scalar fields with explicit `found` / `not_found` / `ambiguous` states,
  reasons, and preset value IDs; repeated-row/line-item grouping stays deferred.
- **S3 local labels (`FFL-EXT-005`, value-based examples):** local user-only
  store `~/.fieldroom/extraction-labels` (override
  `PDF_FIELD_LAB_EXTRACTION_LABEL_STORE`), 0o700 directory / 0o600 file,
  dedupe, max 10,000 examples, explicit list/delete/export, document or family
  scope, source SHA-256 bound. Examples come from reviewed value chips; manual
  highlight/region capture is not built.
- **S4 family rules (`FFL-EXT-006`, rules only):** transparent family label
  rules with method `family.rule.v1` from approved family-scoped examples;
  conflicts skipped; document-scoped examples never become rules.
- **CSV (`FFL-D-extraction-csv`):** flat accepted/corrected rows only, fixed
  columns, formula-injection guard; JSON remains canonical.
- **Evaluator (`FFL-EXT-010`):** development/held-out split labels, `by_split`,
  optional extractor, rotation-aware page sizes, tests for OCR-path,
  rotated, multi-line, and negative fixtures; permitted-local-document
  protocol documented.
- **Decisions resolved (owner may revisit):** `FFL-D-extraction-storage` option
  B, `FFL-D-extraction-model` option A (deterministic-only, `model_used: none`),
  `FFL-D-extraction-csv` option A.
- **Verification:** full suite 155 passed, 2 skipped; ruff clean; seed
  evaluator 12/12 synthetic; live Chromium pass on a synthetic invoice covered
  upload, Extract data tab, family + preset apply, value select, Accept, save
  example, list, delete, and CSV fetch. Full detail in the continuation record.
- **Still open:** `FFL-EXT-009` keyboard/copy/correct/reject/missing, Report
  preset switch, family-scope rule trigger in browser, and the human
  seeded-error study; real-document/OCR quality evidence; repeated-row
  grouping; manual highlight/region capture; any model work.

## 13. Addendum: line items, manual region labels, browser checks, and real-sample OCR probe (2026-12-29)

The owner listed the remaining open items and said "complete these first". This
addendum records the completed parts and the honest boundaries.

- **Repeated-row grouping (`FFL-EXT-004`):** invoice/receipt preset now groups
  table rows after a description/qty/rate/amount header into grounded
  `line_items` (`relation.line_item.v1`) with page, bbox, source, description,
  quantity, unit price, and amount. The Extract data view renders them and JSON
  export carries them. Grouping is deterministic and stops at subtotal/tax/total
  lines or the first row without a valid amount. Untabulated repeated rows stay
  out of scope.
- **Manual highlight/region capture (`FFL-EXT-005`):** "Label a region" draws a
  box on the page and saves a local example with label, value, entity type, and
  scope; the server stores `source: manual`, `manual.region.v1` without a
  predicted value. Reviewed-value examples still work unchanged.
- **Browser checks (`FFL-EXT-009`):** live Chrome CDP pass on synthetic invoice
  and report PDFs verified keyboard selection (`j`/`k`/arrows), accept (`a`),
  reject (`x`), missing (`m`), correct (`c` + Save correction), copy value
  (toast + clipboard), invoice preset + family apply with 2 rendered line items,
  manual region label with family scope triggering a `family.rule.v1` value,
  Report preset switch with found/not_found states, and zero console/network
  errors. The human seeded-error study still needs a human reviewer.
- **Real-sample evaluation (`FFL-EXT-007`, `FFL-EXT-010`):** new
  `scripts/evaluate_local_extraction.py` evaluates one permitted PDF with an
  optional gold manifest and a rendered real-Tesseract OCR pass, reporting only
  aggregate counts/hashes/ratios. On the public Form-6 sample
  `data/samples/RAr0Lq2Avu.pdf`, native and OCR runs both returned 0 values and
  0 false positives against empty gold; OCR word accuracy was 0.955. Real
  invoice/report gold documents are still absent.
- **Model work:** unchanged; `FFL-D-extraction-model` stays deterministic-only
  and `model_used: none`. No training, weights download, or external upload.
- **Still open:** the human seeded-error study (detection rate, time,
  remediation) and real invoice/report value accuracy with permitted local
  documents. Full detail is in the continuation record and open-items register.
