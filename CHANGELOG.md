# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning is
milestone-based semver.

## [Unreleased]

### Added

- Governed review sessions (FFL-HQ-006): review events carry reviewer,
  timestamp, manifest hash, and disagreement signal; every manifest mutation
  writes a hash-bound review receipt exported via
  `GET /api/sessions/{id}/review-receipts.jsonl`.
- Upload quarantine (FFL-SEC-010): active-content detection (JavaScript,
  embedded files, XFA, and open actions other than local page jumps),
  explicit encrypted-PDF rejection, and a shared rejection audit ledger;
  policy in `docs/security-quarantine-policy.md`. Local page-jump open
  actions (a direct destination array, or `/S /GoTo` with a direct explicit
  local array `/D` and no `/Next`) are allowed; scripts, `/URI`, `/Launch`,
  `/GoToR`, `/Named`, `/SubmitForm`, `/Next` chains, and named or indirect
  destinations stay blocked. An indirect `/OpenAction` reference is
  resolved one level and must still be a local page jump.
- Extraction study (FFL-EXT-009): seeded-error study kit, scoring CLI, and
  runbook; first human run on the synthetic invoice (reviewer `pranay`, 2026-12-29)
  detected 3 of 3 seeded wrong values in 653 s with no misses.
- Phone extraction (FFL-EXT-010): normalized phone values keep the leading `+`
  for international numbers instead of dropping it.
- Real public invoice probe (FFL-EXT-010): the local evaluator ran on a public
  Factur-X sample invoice with a local 16-field gold list (native precision
  0.25, recall 0.5625; OCR precision 0.2593, recall 0.4375; OCR word accuracy
  0.399). Aggregate report at
  `artifacts/extraction-local-probe/2026-12-30-facturx-invoice-eval.json`; raw
  PDF and gold were deleted after the run. Follow-ups: comma-decimal amounts,
  VAT exemption codes typed as `tax_id`, invoice-number anchoring.
- Amount normalization (FFL-EXT-010): a comma decimal separator (for example
  an amount written like a European total) now parses as a decimal point; a
  comma followed by three digits stays a thousands separator. Focused test
  added; the public Factur-X invoice probe rerun matches both totals that
  carry a currency token (native precision 0.2778, recall 0.625).
- Tax-id extraction (FFL-EXT-010): `VATEX` exemption codes are no longer typed
  as `tax_id`; new label rules extract spaced French VAT numbers and SIRET
  numbers. Focused test added; the Factur-X invoice probe rerun now matches
  both gold VAT numbers (native precision 0.3, recall 0.75).
- Second real public invoice probe (FFL-EXT-010): a US AWS invoice from the
  `invoice-x/invoice2data` test fixtures scored against a local 10-field gold
  list (native precision 0.4, recall 0.8; OCR precision 0.4091, recall 0.9;
  OCR word accuracy 0.7147). Aggregate report at
  `artifacts/extraction-local-probe/2026-12-30-aws-invoice-eval.json`; raw
  PDF and gold were deleted after the run. Follow-ups: date with a space
  before the comma, account-number label, letters-only `tax_id` false
  positive.
- Invoice-number extraction (FFL-EXT-010): the rule now accepts the French
  `facture` label and the `n°`/`nº` number marker, so a label and a value in
  separate text blocks match on one visual line. Focused test added; the
  Factur-X invoice probe rerun now extracts the gold invoice number (native
  precision 0.3171, recall 0.8125).
- Probe follow-ups (FFL-EXT-010): a national phone rule (0X XX XX XX XX) and a
  French `bon de commande` label extract the remaining Factur-X phone and PO
  reference; month-name dates accept a space before the comma; tax-id values
  need at least one digit, so a `VAT` word in a sentence yields no tax id; an
  `Account number:` label and label-line pairing with the next or following
  line find the AWS account number. Focused tests added; both probes rerun:
  Factur-X native precision 0.3488, recall 0.9375 (OCR 0.3226, 0.625); AWS
  native precision 0.4348, recall 1.0 (OCR 0.4545, 1.0).
- Duplicate date and amount suggestions (FFL-EXT-010): the rule lane keeps one
  suggestion per distinct normalized date or amount value per page (first
  occurrence in reading order). Focused test added; both public invoice probes
  rerun: Factur-X native precision 0.5357, recall 0.9375 (OCR 0.5, 0.625); AWS
  native precision 0.8889, recall 0.8 (OCR 0.8889, 0.8; recall drops because 2
  gold entries repeat an amount value).
- Tax-total column value (FFL-EXT-010): a column-total rule extracts a bare
  amount under a `TOTAL TVA`/`TOTAL VAT`/`TOTAL TAX`/`TOTAL GST` header when its
  horizontal span overlaps the header label. Focused test added; the Factur-X
  probe rerun now has native recall 1.0 and 0 misses (native precision 0.5517,
  OCR unchanged at 0.5, 0.625).
- Commit-gate generated files (`OPERATING_DOCTRINE.md`, `docs/reviews/`) are
  ignored in `.gitignore`.
- Evaluator v2 (FFL-EVL-005): stable order-invariant matching,
  wrong-label failure class, and miss diagnostics.
- Enforced review-receipt contract in the training gate (FFL-GOV-001).
- Automated sanitized public mirror to
  [fieldroom](https://github.com/pranaysuyash/fieldroom) with a fail-closed
  export gate (`tools/export_public.py`).
- Review-session runbook (`docs/runbooks/review-session.md`).
- Reviewer keyboard triage (FFL-REV-014): j jumps to the next unreviewed
  target, a accepts and continues, x rejects/restores, ? shows shortcuts;
  queue can be sorted worst-confidence-first.
- Required-field governance (FFL-FILL-015): reviewers can mark targets
  required; export refuses empty required values by name, respecting
  `conditional_on` conditions; each export also persists a values JSON
  served identity-bound via `GET /api/sessions/{id}/values`.
- Resumable review sessions (FFL-SESS-016): re-uploading the same document
  resumes the previous review state; sessions holding review candidates
  survive the ordinary TTL up to a 7-day review TTL.
- Viewer-compatibility receipts: automated reopen checks (strict pypdf,
  PyMuPDF render, qpdf) plus a human viewer-pass runbook
  (`docs/runbooks/viewer-verification.md`).
- Scanned-form preprocessing pipeline (`FFL-SCAN-001`): local Gaussian
  illumination normalization, conditional median denoising, adaptive
  faint-stroke thresholding, OCR contrast stretching, and Hough line
  small-angle deskew in `src/pdf_field_lab/raster_cv.py`, documented with a
  4-variant × 4-regime ablation study
  (`docs/exploration/2026-10-16-scanned-form-preprocessing-ablation.md`).
- Page-local raster routing and per-page failure isolation (`FFL-MIX-007`):
  `analyze()` routes `detect_raster_targets` only to text-poor pages
  (`chars < 100`) and isolates per-page semantic and raster exceptions into
  `report.warnings`.
- Hierarchical AcroForm inheritance (`FFL-NAT-003`): `inspect_pdf.py` and
  `native_detect.py` resolve `/T`, `/FT`, `/Ff`, `/Opt`, and `/TU` across
  `/Parent` chains, guard against `PdfReadError` when button child widgets
  omit `/AP`, and disambiguate multi-widget IDs.
- Browser workspace restoration and governance UI (`FFL-REV-014`,
  `FFL-FILL-015`, `FFL-SESS-016`): restored missing layout/component CSS in
  `browser/styles.css`, responsive page scaling + `Fit` zoom reset, hover/selected
  canvas label decluttering + `Labels` toggle, live field search, `k`
  previous-unreviewed shortcut, interactive `conditional_on` rule editor,
  Choice single/multi-select mode toggle, transparent typed signatures,
  session-resumed banner, `Reset` fresh-session button, and one-click JSONL
  download links for `review-candidates.jsonl` and `review-receipts.jsonl`.

### Changed

- **RANK-007 park decision:** the advisory target model is parked;
  `PDF_FIELD_LAB_ADVISORY_MODEL` now defaults to `off` (opt-in `=on`).
- CI installs the `training` extras so the model lane is tested.

## [0.1.1] - 2026-09-17

### Added

- Review-candidate flywheel (`FFL-FLY-011`): manifest revisions now emit
  governed label candidates (`GET /api/sessions/{id}/review-candidates.jsonl`)
  and `scripts/build_label_repository.py --review-candidates` ingests them as
  pending records; ingested records survive plain rebuilds.
- In-repo detector calibration fixture (`FFL-REPRO-012`):
  `scripts/build_calibration_fixture.py` + evaluator receipt under
  `artifacts/calibration/`; 4/4 positives, precision 1.0, 0/5 hard negatives.
- Upload-limit regression tests for bytes, page-count, and target-count 413
  and 422 paths (`server.py`).
- Operator switch `PDF_FIELD_LAB_ADVISORY_MODEL=off` (`FFL-RANK-007`).
- CI depth: ruff gate, pytest-cov with an 80% ratchet, pip-audit (non-blocking
  ratchet), CV/OCR lanes exercised, Dependabot for pip and actions.

### Changed

- Privacy remediation: signer identities in docs replaced by roles; label
  locators are repo-relative or `local-redacted` pseudonyms; real-document
  test inputs live in the untracked `tests/local/` fixture.

### Fixed

- CI collected no tests: `httpx` was missing from the `dev` extra.

## [0.1.0] - 2026-09-10

- Initial public snapshot: staged detection pipeline (native, vector,
  raster/CV, OCR), Form-6 reviewed profile, browser review surface,
  revision-bound exports, controlled gold set (18/18, precision 1.0,
  0/6 hard negatives), governed label repository, and the system-corpus
  inventory tooling.
