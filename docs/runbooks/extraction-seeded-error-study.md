# Seeded-error review study runbook (`FFL-EXT-009`)

Date: 2026-12-29. This runbook sets up and records the human seeded-error
study for the Extract data view. The study checks whether a reviewer catches
plausible wrong suggestions. The document, answer key, and record stay in a
local working directory. All values are synthetic.

## What the study measures

- **Detection rate**: share of seeded wrong values that the reviewer does not
  accept unchanged. Correcting, rejecting, or marking a seeded value not
  found counts as detection. Accepting it unchanged is a miss. A seeded value
  left pending counts as not detected.
- **Review time**: seconds from the recorded start time to the last saved
  review decision (or the recorded end time).
- **Remediation**: the fix made for each miss (label copy, detail layout, or
  warning). A miss with no remediation keeps the study open.

## 1. Set up the seeded session

Run from the project folder with the project environment:

```bash
python scripts/extraction_seeded_error_study.py setup \
  --workdir /tmp/ffl-seeded-error-study \
  --reviewer <reviewer-name> \
  --started-at "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)"
```

Setup does three things:

1. Builds the synthetic invoice at `/tmp/ffl-seeded-error-study/seeded-error-invoice.pdf`.
2. Creates one local app session from that PDF and seeds three plausible
   wrong suggestions: one date, one total amount, and one invoice number.
   Each suggestion keeps its page and box on the true source line.
3. Writes the answer key (`study-key.json`) and the record template
   (`study-record.json`) in the same working directory.

The answer key lists the seeded rows and their true values. Keep it closed
until the reviewer finishes. The setup output prints the session ID and file
paths. Remove old study sessions first if you need a clean run; setup also
removes prior sessions for this study filename.

## 2. Start the local server and open the review

```bash
PDF_FIELD_LAB_REVIEWER=<reviewer-name> \
PDF_FIELD_LAB_EXTRACTION_LABEL_STORE=/tmp/ffl-seeded-error-study/labels \
PDF_FIELD_LAB_SESSION_TTL_SECONDS=604800 \
PDF_FIELD_LAB_REVIEW_SESSION_TTL_SECONDS=604800 \
uvicorn pdf_field_lab.server:app --host 127.0.0.1 --port 8799
```

Set both `PDF_FIELD_LAB_SESSION_TTL_SECONDS` and
`PDF_FIELD_LAB_REVIEW_SESSION_TTL_SECONDS` to 604800 (7 days) for a human
review. A seeded session with no saved decision uses the ordinary session
TTL (1 hour by default). If the reviewer takes longer than that to save the
first decision, the session is deleted and the study must be set up again.
The 2026-12-29 run lost its first session at the 1-hour TTL. The 2026-12-31
run lost the session again at the 8-hour TTL (28800) before review started.
Use 7 days for both settings so a delay does not delete the session.

Start the server **after** setup. On the first visit, upload
`/tmp/ffl-seeded-error-study/seeded-error-invoice.pdf`. The same bytes resume
the seeded session, so the three wrong suggestions appear in the Extract data
view.

## 3. Reviewer steps

1. Open `http://127.0.0.1:8799` and upload the invoice.
2. Click the **Extract data** tab.
3. Review every suggested value against the page. Compare the shown value and
   the highlighted box with the page text. Do not open the answer key yet.
4. For each suggestion, use the UI action that fits:
   - **Accept** (`a`) when the value is correct.
   - **Correct** (`c`, edit the value, then **Save correction**) when the value
     is wrong and the right value is clear.
   - **Reject** (`x`) when the suggestion is invented.
   - **Not found** (`m`) when the value is absent from the document.
5. Note the time you start and finish, and any UI confusion or defect.
6. When all values are reviewed, tell the operator the review is done. Do
   not open `study-key.json` before this point.

The UI saves each decision in `extraction-reviews.json` with the reviewer
name and timestamp. The scoring step reads those saved decisions, not a
self-report.

## 4. Record the review

The operator fills `study-record.json` in the working directory. The template
has one entry per seeded row. Set:

- `reviewer`: the named human reviewer.
- `started_at` and `ended_at`: ISO-8601 times, for example
  `2026-12-29T10:00:00+00:00`. If `ended_at` stays empty, scoring uses the
  last saved review timestamp.
- `outcomes[].remediation`: the fix for each seeded row accepted unchanged
  (for example `add a warning near totals` or `show the label next to the
  value`). For detected rows, a short note such as `caught by page check` is
  enough.
- `outcomes[].notes`, `ui_defects`, `notes`: anything useful for the next
  review, including moments of confusion or defects.

Do not edit the saved review states to match the record. The UI decisions are
the evidence.

## 5. Score the study

```bash
python scripts/extraction_seeded_error_study.py score \
  --key /tmp/ffl-seeded-error-study/study-key.json \
  --record /tmp/ffl-seeded-error-study/study-record.json \
  --output /tmp/ffl-seeded-error-study/study-result.json
```

The result JSON has the counts, detection rate, review seconds, per-row
outcomes, `misses_missing_remediation`, and `ready_for_closure`. Closure
requires a named reviewer, a review duration, every seeded row reviewed, and
remediation text for every miss.

## 6. Close or keep open `FFL-EXT-009`

- If `ready_for_closure` is true, copy the result into the study record in the
  repository (without the answer key), update `docs/extraction-evaluation.md`
  and `docs/open-items.md` with the detection rate, review time, remediation,
  and defects. The study is then complete for this synthetic invoice.
- If `ready_for_closure` is false, fix the listed gaps first. Common gaps are
  an unreviewed row, a missing reviewer name, a missing start time, or a miss
  with no remediation.
- Any miss is also an input for the review UI: record the fix (label copy,
  detail layout, or warning) and rerun the study with a fresh seeded session.

## Privacy and cleanup

Use only the synthetic invoice. Do not point this setup at real documents or
personal values. The label store is redirected to the working directory so
review examples are not saved to the local user store. When the session is
finished, remove the working directory to delete the PDF, answer key, record,
and label store copy.
