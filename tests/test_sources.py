"""Check original document excerpts, claim scoping, and revision freshness."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from vericlaim.calls import CallAction
from vericlaim.source_view import inspect_source
from vericlaim.store import callback_snapshot


class SourceTests(unittest.TestCase):
    """Read the same four source formats exposed by the desk inspector."""

    def test_public_sources(self) -> None:
        """Resolve every supplied evidence ID back to its original source."""
        root = Path("data")
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.sqlite"
            keys = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003",
                    "CLM-SYN-004", "CLM-DEMO-001"]
            for key in keys:
                data = callback_snapshot(root, key, db)
                items = data["evidences"]
                assert isinstance(items, list)
                for item in items:
                    excerpt = inspect_source(root, db, key,
                                             item["evidence_id"],
                                             str(data["snapshot_hash"]))
                    self.assertEqual(item["source_ref"], excerpt["source_ref"])
                    self.assertTrue(excerpt["excerpt"])
            key = keys[0]
            revision = str(callback_snapshot(root, key, db)["snapshot_hash"])
            deductible = inspect_source(root, db, key, "ev-deductible-minor",
                                        revision)
            self.assertEqual(json.loads(deductible["excerpt"]), 300)
            with self.assertRaisesRegex(ValueError, "absent"):
                inspect_source(root, db, key, "ev-made-up", revision)

    def test_callback_and_stale_sources(self) -> None:
        """Read a PDF line and call turn from durable callback storage."""
        root = Path("data")
        key = "CLM-SYN-002"
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.sqlite"
            call_id, turn_id = str(uuid4()), str(uuid4())
            old = callback_snapshot(root, key, db, action=CallAction(
                "start", call_id, call_id))
            data = callback_snapshot(root, key, db, action=CallAction(
                "turn", turn_id, call_id, "The repair estimate is EUR 9800.",
                "typed"), upload={"name": "estimate.pdf", "content": Path(
                    "tests/fixtures/repair-estimate.pdf").read_bytes()})
            rev = str(data["snapshot_hash"])
            total = inspect_source(root, db, key, "ev-estimate-total-minor",
                                   rev)
            self.assertEqual(total["excerpt"], "Montant total TTC: 1850 EUR")
            turn = inspect_source(root, db, key, "ev-turn-" + turn_id, rev)
            self.assertEqual(turn["excerpt"],
                             "The repair estimate is EUR 9800.")
            with self.assertRaisesRegex(ValueError, "Evidence changed"):
                inspect_source(root, db, key, "ev-incident-date",
                               str(old["snapshot_hash"]))
