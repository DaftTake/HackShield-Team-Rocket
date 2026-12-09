"""Check source-linked intake for the supplied synthetic claims."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vericlaim.intake import IntakeError, snapshot


class IntakeTests(unittest.TestCase):
    """Exercise the first integration milestone using the actual fixtures."""

    def test_approval_inputs(self) -> None:
        """Read the repair amount and deductible from independent sources."""
        data = snapshot(Path("data"), "CLM-SYN-001")
        items = data["evidences"]
        assert isinstance(items, list)
        fields = {item["attributes"]["field"]: item for item in items}
        self.assertEqual(fields["estimate_total_minor"]["attributes"]["value"],
                         185000)
        self.assertEqual(fields["deductible_minor"]["attributes"]["value"],
                         30000)
        self.assertTrue(fields["estimate_total_minor"]["source_ref"]
                        .endswith("repair-estimate.txt#line=5"))
        self.assertEqual(data["intake_issues"], [])

    def test_missing_estimate(self) -> None:
        """Keep the claim available when its estimate is missing."""
        data = snapshot(Path("data"), "CLM-SYN-002")
        self.assertEqual(data["intake_issues"], ["No supported text estimate"])

    def test_unknown_claim(self) -> None:
        """Reject an unmatched identifier before joining policy data."""
        with self.assertRaises(IntakeError):
            snapshot(Path("data"), "unknown")

    def test_partial_estimate(self) -> None:
        """Keep supported facts when duplicate totals prevent valuation."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree("data/sample-claim", root / "sample-claim")
            estimate = root / "sample-claim/repair-estimate.txt"
            with estimate.open("a", encoding="utf-8") as source:
                source.write("\nMontant total TTC: 2800 EUR\n")
            data = snapshot(root, "CLM-DEMO-001")
        fields = {item["attributes"]["field"] for item in data["evidences"]}
        self.assertIn("repair_zone", fields)
        self.assertIn("estimate_date", fields)
        self.assertNotIn("estimate_total_minor", fields)
        self.assertEqual(len(data["estimate_issues"]), 1)
        self.assertIn("Ambiguous Montant total TTC",
                      data["estimate_issues"][0])
