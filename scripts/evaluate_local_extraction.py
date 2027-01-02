"""Evaluate extraction on one permitted local document (aggregate output only).

The document and optional gold manifest stay local. The report contains only
counts, hashes, and metrics; it never prints raw extracted values or source text.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pdf_field_lab.extract_eval import evaluate_local_document


def _load_gold(path: Path | None) -> list[dict] | None:
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("gold", [])
    if not isinstance(data, list):
        raise SystemExit("gold manifest must be a JSON list or an object with a 'gold' list")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", type=Path, required=True,
                        help="permitted local PDF; never copied into the repository")
    parser.add_argument("--family", default="local-document",
                        help="document family label for the split view")
    parser.add_argument("--split", choices=("development", "held_out"), default="held_out",
                        help="development or held_out split label")
    parser.add_argument("--gold", type=Path, default=None,
                        help="optional JSON gold manifest with raw/normalized values")
    parser.add_argument("--skip-ocr", action="store_true",
                        help="skip the rendered OCR comparison pass")
    parser.add_argument("--ocr-dpi", type=int, default=300,
                        help="render DPI for the main OCR pass (default 300)")
    parser.add_argument("--ocr-psm", type=int, default=4,
                        help="Tesseract page segmentation mode for the main OCR pass (default 4)")
    parser.add_argument("--output", type=Path, default=None,
                        help="optional path to write the aggregate JSON report")
    args = parser.parse_args()
    if not args.document.is_file():
        raise SystemExit(f"document not found: {args.document}")
    report = evaluate_local_document(
        args.document,
        family=args.family,
        split=args.split,
        gold=_load_gold(args.gold),
        evaluate_ocr=not args.skip_ocr,
        ocr_dpi=args.ocr_dpi,
        ocr_psm=args.ocr_psm,
    )
    text = json.dumps(report, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
