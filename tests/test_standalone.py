"""Exercise embedded policies through the same entry points as batch claims."""

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vericlaim.intake import IntakeError, snapshot
from vericlaim.store import callback_snapshot


class StandaloneTests(unittest.TestCase):
    """Verify exact identity, source pointers and independent intake issues."""

    def test_starter_claim(self) -> None:
        """Read nested values and flag the missing dates and incident type."""
        with TemporaryDirectory() as temp:
            result = callback_snapshot(Path("data"), "CLM-DEMO-001",
                                       Path(temp) / "desk.sqlite")
        issues = result["intake_issues"]
        self.assertEqual(issues, ["Confirm incident type",
                                  "Missing policy effective_from",
                                  "Missing policy effective_to"])
        self.assertEqual(result["estimate_request_history"], [])
        self.assertEqual(result["estimate_issues"], [])
        sample = snapshot(Path("data"), "CLM-DEMO-001")
        fields = {e["attributes"]["field"]: e for e in sample["evidences"]}
        self.assertEqual(fields["declared_minor"]["source_ref"],
                         "sample-claim/claim.json#/incident/"
                         "estimated_amount_eur")
        self.assertEqual(fields["coverage"]["attributes"]["value"],
                         ["dommages collision"])
        self.assertEqual(fields["deductible_minor"]["attributes"]["value"],
                         30000)
        self.assertEqual(fields["estimate_total_minor"]["attributes"]["value"],
                         185000)
        self.assertNotIn("effective_from", fields)

    def test_upload_preserves_unrelated_policy_issue(self) -> None:
        """Close only the request satisfied by the incoming estimate."""
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "claim.json"
            sample = Path("data/sample-claim")
            claim = json.loads((sample / "claim.json").read_text())
            claim["incident"]["type"] = "collision"
            claim["attachments"] = []
            path.write_text(json.dumps(claim), encoding="utf-8")
            key = claim["claim_id"]
            db = root / "case.sqlite"
            callback_snapshot(root, key, db, mark_requested=True)
            content = (sample / "repair-estimate.txt").read_bytes()
            updated = callback_snapshot(root, key, db, upload={
                "name": "quote.txt", "content": content})
            self.assertEqual(updated["intake_issues"], [
                "Missing policy effective_from",
                "Missing policy effective_to"])
            self.assertEqual(updated["estimate_issues"], [])
            history = updated["estimate_request_history"]
            assert isinstance(history, list)
            self.assertEqual(history[-1]["status"], "verified")
            self.assertIsNone(updated["suggestion"])

    def test_ambiguous_reference(self) -> None:
        """Reject an identifier found in both layouts."""
        with TemporaryDirectory() as temp:
            root = Path(temp)
            batch = "synthetic-dataset"
            shutil.copytree(Path("data") / batch, root / batch)
            (root / "claim.json").write_text('{"claim_id":"CLM-SYN-001"}',
                                             encoding="utf-8")
            with self.assertRaisesRegex(IntakeError, "Ambiguous claim ID"):
                snapshot(root, "CLM-SYN-001")
