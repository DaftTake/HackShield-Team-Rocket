"""Verify the intake contract and the peer integration fixture."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from vericlaim.calls import CallAction
from vericlaim.intake import snapshot
from vericlaim.intake_contract import handoff, validate_intake
from vericlaim.store import callback_snapshot


class HandoffTests(unittest.TestCase):
    """Test intake independently of decisions and evaluation labels."""

    def test_golden_snapshot(self) -> None:
        """Regenerate the shared snapshot directly from the source files."""
        fixture = Path("tests/fixtures/CLM-SYN-001.intake.json")
        expected = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(handoff(snapshot(Path("data"), "CLM-SYN-001")),
                         expected)

    def test_reject_invalid_evidence(self) -> None:
        """Reject invalid types, enum values, IDs and confidence."""
        for field, value in (("source_type", "unknown"), ("confidence", True),
                             ("confidence", 1.1), ("evidence_id", "bad id"),
                             ("attributes", []), ("source_ref", "")):
            with self.subTest(field=field, value=value):
                data = json.loads(json.dumps(snapshot(Path("data"),
                                                      "CLM-SYN-001")))
                data["evidences"][0][field] = value
                with self.assertRaises(ValueError):
                    validate_intake(data)

    def test_duplicate_evidence(self) -> None:
        """Require unambiguous references within one claim."""
        data = snapshot(Path("data"), "CLM-SYN-002")
        data["evidences"].append(data["evidences"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate evidence"):
            validate_intake(data)

    def test_export_current_call_revision(self) -> None:
        """Keep only active evidence and exclude internal handoff messages."""
        with TemporaryDirectory() as tmp:
            root = Path("data")
            db = Path(tmp) / "case.sqlite"
            key = "CLM-SYN-002"
            base = handoff(snapshot(root, key))
            call_id = str(uuid4())
            opened = callback_snapshot(root, key, db, action=CallAction(
                "start", call_id, call_id))
            self.assertEqual(handoff(opened), base)
            turn_id = str(uuid4())
            old = callback_snapshot(root, key, db, action=CallAction(
                "turn", turn_id, call_id, "Old statement", "typed"))
            new = callback_snapshot(root, key, db, action=CallAction(
                "turn", str(uuid4()), call_id, "New statement", "typed",
                replaces=turn_id))
            self.assertNotEqual(handoff(old)["snapshot_hash"],
                                handoff(new)["snapshot_hash"])
            self.assertNotIn("Old statement", json.dumps(handoff(new)))
            self.assertNotIn("call_history", handoff(new))
            self.assertEqual(handoff(callback_snapshot(root, key, db)),
                             handoff(new))

    def test_replay_saved_revision(self) -> None:
        """Replay old evidence after a correction without loading any files."""
        from vericlaim.store import read_revision

        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "case.sqlite"
            key = "CLM-SYN-003"
            original = callback_snapshot(Path("data"), key, db)
            digest = str(original["snapshot_hash"])
            call_id = str(uuid4())
            callback_snapshot(Path("data"), key, db, action=CallAction(
                "start", call_id, call_id))
            callback_snapshot(Path("data"), key, db, action=CallAction(
                "turn", str(uuid4()), call_id, "A later statement", "typed"))
            self.assertEqual(read_revision(db, key, digest), handoff(original))
            with self.assertRaisesRegex(ValueError, "No matching"):
                read_revision(db, "CLM-SYN-001", digest)
