"""Exercise intake using a two-page synthetic estimate and degraded copies."""

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vericlaim.intake import snapshot


def pdf_case(root: Path) -> Path:
    """Prepare the supplied batch with one PDF attached to case 001."""
    batch = root / "synthetic-dataset"
    batch.mkdir()
    source = Path("data/synthetic-dataset")
    claims = json.loads((source / "claims.json").read_text(encoding="utf-8"))
    claims[0]["attachments"] = ["estimate.pdf"]
    (batch / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    shutil.copy(source / "policies.json", batch)
    return batch / "estimate.pdf"


class PdfIntakeTests(unittest.TestCase):
    """Check PDF provenance and graceful fallback to form and policy facts."""

    def test_second_page_total(self) -> None:
        """Retain the exact second-page total and its original source quote."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy("tests/fixtures/repair-estimate.pdf", pdf_case(root))
            data = snapshot(root, "CLM-SYN-001")
        self.assertEqual(data["intake_issues"], [])
        items = data["evidences"]
        assert isinstance(items, list)
        total = next(item for item in items
                     if item["evidence_id"] == "ev-estimate-total-minor")
        self.assertEqual(total["source_ref"],
                         "synthetic-dataset/estimate.pdf#page=2&line=1")
        self.assertEqual(total["attributes"]["value"], 185000)
        self.assertEqual(total["attributes"]["mime_type"], "application/pdf")
        self.assertEqual(total["attributes"]["quote"],
                         "Montant total TTC: 1850 EUR")

    def test_corrupt_pdf(self) -> None:
        """Keep the policy and report the broken document without a total."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pdf_case(root).write_bytes(b"%PDF-1.4\ntruncated")
            data = snapshot(root, "CLM-SYN-001")
        issues = data["intake_issues"]
        assert isinstance(issues, list)
        self.assertIn("Unusable estimate (estimate.pdf)", issues[0])
        items = data["evidences"]
        assert isinstance(items, list)
        ids = {item["evidence_id"] for item in items}
        self.assertIn("ev-deductible-minor", ids)
        self.assertNotIn("ev-estimate-total-minor", ids)
