"""Command-line entry point for synthetic claim intake."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .intake import snapshot
from .intake_contract import handoff
from .store import callback_snapshot, read_revision


def main() -> int:
    """Emit a claim snapshot or report an intake failure on stderr."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claim", default="CLM-SYN-001")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--case-db", type=Path,
                        help="SQLite file for callback request history")
    parser.add_argument("--mark-requested", action="store_true",
                        help="Record that the handler asked for the estimate")
    parser.add_argument("--handoff", action="store_true",
                        help="Export validated decision-worker input")
    parser.add_argument("--revision", metavar="HASH",
                        help="Replay a saved intake revision from --case-db")
    args = parser.parse_args()
    if args.mark_requested and args.case_db is None:
        parser.error("--mark-requested requires --case-db")
    if args.revision and (args.case_db is None or args.mark_requested):
        parser.error("--revision requires --case-db and a read-only operation")
    result: dict[str, object]
    try:
        if args.revision:
            result = read_revision(args.case_db, args.claim, args.revision)
        elif args.case_db is None:
            result = dict(snapshot(args.data, args.claim))
        else:
            result = callback_snapshot(args.data, args.claim, args.case_db,
                                       args.mark_requested)
        if args.handoff:
            result = handoff(result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print(f"Intake failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
