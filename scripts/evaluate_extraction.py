"""Run the controlled extraction seed evaluation and print or write JSON."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from pdf_field_lab.extract_eval import evaluate_seed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None,
                        help="optional path to write the JSON report")
    parser.add_argument("--workdir", type=Path, default=None,
                        help="directory for generated synthetic PDFs (default: temp)")
    args = parser.parse_args()
    if args.workdir is not None:
        report = evaluate_seed(args.workdir)
    else:
        with tempfile.TemporaryDirectory(prefix="ffl-extraction-eval-") as tmp:
            report = evaluate_seed(Path(tmp))
    text = json.dumps(report, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
