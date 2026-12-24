# First human review session: prepared seeded queue

Date: 2026-12-24. Prepared from `data/labels/review-queue.jsonl` and the two
seeded annotation manifests. Both records are `pending`; no human reviewer is
named and no target has a human decision yet. All target states below are
therefore **pending**.

Sources:

- Form-6: `data/samples/RAr0Lq2Avu.pdf` (2 pages, SHA-256 prefix
  `2cf1421343c2`), manifest `data/labels/annotations/real-form6-desktop-v1.json`.
- Medpiper: `local://user-supplied/signed-financial-statement.pdf` (20 pages,
  SHA-256 prefix `bbba20e87eb8`), manifest
  `data/labels/annotations/real-medpiper-signed-fy2024-25-v1.json`.

## Form-6 agent-draft session status

An `agent-draft` session ran on 2026-12-24 against the Form-6 sample. It is
an agent pass, not a human visual review.

- Session ID: `7b607ba131fe49d9a200446fd2acae8c`.
- Reviewer name on the session: `agent-draft`.
- All 33 detector targets matched the seeded manifest and were accepted in
  one batch (revision 0 -> 1).
- Saved evidence (local and ignored):
  `output/review-prep/form6/review-candidates.jsonl` (33 rows) and
  `output/review-prep/form6/review-receipts.jsonl` (1 receipt row).
- Local session note: `output/review-prep/form6/session-note.md`.
- The candidates were ingested into `data/labels/records.jsonl` and
  `data/labels/review-queue.jsonl` as 33 pending records.
- **Human visual review is still pending.** No record is `verified`, and the
  seeded targets still have no human decision.

## Rendered pages

- **Form-6 (done):** `output/review-prep/form6/page-1.png` and
  `output/review-prep/form6/page-2.png` at 150 DPI (1275 x 1754).
  `output/` is ignored by Git, so these renders stay local.
- **Medpiper (blocked):** the source PDF is not in this checkout and
  `PDF_FIELD_LAB_MEDPIPER_PDF` is unset. Set that variable to the local PDF,
  then render to the same ignored folder:

  ```bash
  mkdir -p output/review-prep/medpiper
  pdftoppm -png -r 150 "$PDF_FIELD_LAB_MEDPIPER_PDF" output/review-prep/medpiper/page
  ```

  Do not copy Medpiper pages, signature pixels, or signer names into tracked
  files. Delete `output/review-prep/medpiper/` after the session if you do not
  need it.

## Form-6 seeded targets (33)

"Group" is the browser group label for composite targets (the same rule as
`compositeGroupLabel` in `browser/app.js`); other targets are standalone.

| ID | Page | Type | Label | Group | State |
|---|---:|---|---|---|---|
| F6-01 | 1 | text | Office form number | Standalone | pending |
| F6-02 | 1 | composite | Assembly constituency number and name | Constituency group | pending |
| F6-03 | 1 | composite | Parliamentary constituency number and name | Constituency group | pending |
| F6-04 | 1 | image | Recent unsigned passport-size photograph | Standalone | pending |
| F6-05 | 1 | text | Official-language given name | Standalone | pending |
| F6-06 | 1 | text | Official-language surname | Standalone | pending |
| F6-07 | 1 | text | English given name in block letters | Standalone | pending |
| F6-08 | 1 | text | English surname in block letters | Standalone | pending |
| F6-09 | 1 | choice | Relative type | Standalone | pending |
| F6-10 | 1 | text | Relative name in official language | Standalone | pending |
| F6-11 | 1 | text | Relative name in English in block letters | Standalone | pending |
| F6-12 | 1 | text | Mobile number | Standalone | pending |
| F6-13 | 1 | text | Email ID | Standalone | pending |
| F6-14 | 1 | composite | Aadhaar choice and number | Identity group | pending |
| F6-15 | 1 | choice | Gender | Standalone | pending |
| F6-16 | 1 | date | Date of birth | Standalone | pending |
| F6-17 | 1 | choice | Date-of-birth proof choice | Standalone | pending |
| F6-18 | 1 | text | Other date-of-birth document | Standalone | pending |
| F6-19 | 1 | composite | Present ordinary-residence address | Address group | pending |
| F6-20 | 2 | choice | Residence proof choice | Standalone | pending |
| F6-21 | 2 | text | Other residence document | Standalone | pending |
| F6-22 | 2 | choice | Disability category | Standalone | pending |
| F6-23 | 2 | text | Other disability description | Standalone | pending |
| F6-24 | 2 | composite | Disability percentage and certificate attached | Disability group | pending |
| F6-25 | 2 | composite | Existing family member name, relationship, and EPIC number | Identity group | pending |
| F6-26 | 2 | composite | Declaration place of birth | Birthplace group | pending |
| F6-27 | 2 | text | Residence since month and year | Standalone | pending |
| F6-28 | 2 | text | Enclosed age-proof document | Standalone | pending |
| F6-29 | 2 | composite | Declaration date and place | Date + place group | pending |
| F6-30 | 2 | signature | Applicant signature or left-hand thumb impression | Standalone | pending |
| F6-31 | 2 | composite | Acknowledgement number and date | Acknowledgement group | pending |
| F6-32 | 2 | text | Received applicant name | Standalone | pending |
| F6-33 | 2 | signature | ERO/AERO/BLO signature | Standalone | pending |

Counts: 15 text, 9 composite, 5 choice, 2 signature, 1 image, 1 date.

## Medpiper seeded targets (12)

These are signature-slot observations, not editable fields. "Group" is the
signer-role row for the slot. The `identity` field is redacted.

| ID | Page | Type | Role | Expected ink | State |
|---|---:|---|---|---|---|
| page-1-signature-slot-1 | 1 | existing-signature-ink | Partner | present | pending |
| page-1-signature-slot-2 | 1 | existing-signature-ink | Director | present | pending |
| page-1-signature-slot-3 | 1 | existing-signature-ink | Director | present | pending |
| page-2-signature-slot-1 | 2 | missing-signature-slot | Partner | missing | pending |
| page-2-signature-slot-2 | 2 | existing-signature-ink | Director | present | pending |
| page-2-signature-slot-3 | 2 | existing-signature-ink | Director | present | pending |
| page-3-signature-slot-1 | 3 | missing-signature-slot | Partner | missing | pending |
| page-3-signature-slot-2 | 3 | existing-signature-ink | Director | present | pending |
| page-3-signature-slot-3 | 3 | existing-signature-ink | Director | present | pending |
| page-20-signature-slot-1 | 20 | missing-signature-slot | Partner | missing | pending |
| page-20-signature-slot-2 | 20 | existing-signature-ink | Director | present | pending |
| page-20-signature-slot-3 | 20 | existing-signature-ink | Director | present | pending |

Counts: 9 existing ink, 3 missing slots (the Partner row on pages 2, 3, 20).
Pages 1, 2, 3, and 20 are the only pages with seeded slots; check every other
page for missed signature slots or false positives.

## Reviewer checklist

**Before the session**

1. Set the reviewer name: `export PDF_FIELD_LAB_REVIEWER=<name>`.
2. Start the local server and upload the PDF (Section 1 of
   `review-session.md`). Open the renders listed above for an independent view.
3. Confirm the source hash prefix matches the record before you review.

**For each seeded target**

4. Confirm the box covers the writable area, not the printed label. For
   composites, check every child part (for example F6-02, F6-14, F6-19,
   F6-24, F6-25, F6-26, F6-29, F6-31).
5. Confirm the type: text, date, choice, image, signature, or composite. For
   choice targets, check the option set and whether it is single-select or
   multi-select.
6. Confirm the label and group name. Note any target that the detector missed
   or invented.
7. Record one decision per target:
   - **Accept** (`a`) when region, type, and label are right → `agreement`.
   - **Reject** (`x`) when the target is invented → `false-positive`.
   - **Move or resize** (arrows nudge 1 pt; Shift+arrow 5 pt) when the box is
     wrong → `geometry-correction`.
   - **Add manually** (`+ Add target`) for a real missed target →
     `detector-miss`.
   - Use `review-correction` when you restore or change an earlier decision.
8. Also check pages and regions with no seeded target for missed fields and
   note abstention decisions.

**For Medpiper specifically**

9. Check only slot geometry and ink presence; do not type, copy, or describe
   the signer's identity or signature image.
10. Confirm the 9 present and 3 missing slots, and flag any other page that
    looks like it has a signature block.

**After the review**

11. Download `review-candidates.jsonl` and `review-receipts.jsonl` from the
    sidebar links. Keep both files as the session evidence.
12. The agent-draft candidates are already ingested with
    `scripts/build_label_repository.py`. Keep the records `pending` until the
    human visual review receipt exists. Promote to `verified` only with
    reviewer, timestamp, disagreements, review receipt, and training approval
    recorded.
13. Do not commit rendered Medpiper pages, signature pixels, or entered values.
