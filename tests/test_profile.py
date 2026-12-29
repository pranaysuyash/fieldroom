from pathlib import Path

import pdfplumber

from pdf_field_lab.profiles.form6 import FORM6_SHA256, form6_fields, matches_form6
from pdf_field_lab.models import BBox, FieldSpec
from pdf_field_lab.semantic_detect import _reconstruct_raw_boxes


FIXTURE = Path(__file__).parents[1] / "data" / "samples" / "RAr0Lq2Avu.pdf"


def test_form6_profile_has_all_reviewed_targets():
    fields = form6_fields()
    assert len(fields) == 33
    assert [field.id for field in fields] == [f"F6-{i:02d}" for i in range(1, 34)]
    assert all(field.review_required for field in fields)


def test_field_kind_has_a_stable_browser_component():
    expected = {
        "text": "text-field",
        "date": "date-field",
        "choice": "choice-group",
        "image": "photo-dropzone",
        "signature": "signature-pad",
        "composite": "composite-field",
    }
    for kind, component in expected.items():
        target = FieldSpec("test", 1, "Test", kind, BBox(0, 0, 10, 10), "overlay")
        assert target.component == component


def test_form6_fingerprint_matches_fixture():
    assert matches_form6(FIXTURE)
    assert len(FORM6_SHA256) == 64


def test_form6_dob_proof_options_align_with_printed_checkboxes():
    fields = {field.id: field for field in form6_fields()}
    options = {item["value"]: BBox(**item["bbox"]) for item in fields["F6-17"].options}
    with pdfplumber.open(FIXTURE) as pdf:
        printed = [
            box for box in _reconstruct_raw_boxes(list(pdf.pages[0].rects))
            if 660 <= box.y <= 710
        ]

    def iou(first: BBox, second: BBox) -> float:
        x0 = max(first.x, second.x)
        y0 = max(first.y, second.y)
        x1 = min(first.x + first.width, second.x + second.width)
        y1 = min(first.y + first.height, second.y + second.height)
        intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
        union = first.width * first.height + second.width * second.height - intersection
        return intersection / union if union else 0.0

    for value, expected in options.items():
        assert max(iou(expected, box) for box in printed) >= 0.85, value
