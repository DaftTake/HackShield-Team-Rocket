"""Check source-linked intake for the supplied synthetic claims."""

import unittest
from pathlib import Path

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
