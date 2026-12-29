"""Set up and score the extraction seeded-error study (FFL-EXT-009).

Setup builds a synthetic invoice and one local review session with three
plausible wrong suggestions (date, amount, invoice number). Score reads the
reviewer's decisions from the session and combines them with review time and
remediation notes from the record file. All study files stay in a local
working directory, never in the repository.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pdf_field_lab.extract_study import create_seeded_session, score_study


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="build the study invoice and seed one session")
    setup.add_argument("--workdir", type=Path, default=Path("/tmp/ffl-seeded-error-study"),
                       help="local directory for the PDF, answer key, and record")
    setup.add_argument("--reviewer", default="", help="named human reviewer")
    setup.add_argument("--started-at", default="",
                       help="ISO-8601 review start time (optional; fill before review)")

    score = sub.add_parser("score", help="score persisted review states and record notes")
    score.add_argument("--key", type=Path,
                       default=Path("/tmp/ffl-seeded-error-study/study-key.json"))
    score.add_argument("--record", type=Path,
                       default=Path("/tmp/ffl-seeded-error-study/study-record.json"))
    score.add_argument("--session-dir", type=Path, default=None,
                       help="session directory (default: app temp sessions plus session_id)")
    score.add_argument("--output", type=Path, default=None,
                       help="optional path to write the result JSON")
    args = parser.parse_args()

    if args.command == "setup":
        key = create_seeded_session(
            args.workdir,
            reviewer=args.reviewer,
            started_at=args.started_at,
            label_store=args.workdir / "labels",
        )
        summary = {
            "schema": key["schema"],
            "session_id": key["session_id"],
            "pdf_path": key["pdf_path"],
            "key_path": str(args.workdir / "study-key.json"),
            "record_path": str(args.workdir / "study-record.json"),
            "seeded_keys": [item["key"] for item in key["seeded_errors"]],
        }
        print(json.dumps(summary, indent=2))
        return 0

    result = score_study(args.key, args.record, session_dir=args.session_dir)
    text = json.dumps(result, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
