"""Exercise repeat contacts against the same claim register."""

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vericlaim.store import callback_snapshot


class CallbackTests(unittest.TestCase):
    """Verify durable estimate requests across independent intake runs."""

    def test_two_contacts_and_replacement(self) -> None:
        """An unreadable arrival stays open until a readable replacement."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            batch = root / "synthetic-dataset"
            shutil.copytree("data/synthetic-dataset", batch)
            database = root / "cases.sqlite"
            claim_id = "CLM-SYN-002"

            def statuses(mark: bool = False) -> list[str]:
                """Return this claim's transition sequence after one run."""
                result = callback_snapshot(root, claim_id, database, mark)
                history = result["estimate_request_history"]
                assert isinstance(history, list)
                return [row["status"] for row in history]

            self.assertEqual(statuses(), ["needed"])
            open_request = ["needed", "requested"]
            self.assertEqual(statuses(True), open_request)
            self.assertEqual(statuses(True), open_request)
            form = batch / "claims.json"
            claims = json.loads(form.read_text(encoding="utf-8"))
            claims[1]["attachments"].append("replacement.txt")
            form.write_text(json.dumps(claims), encoding="utf-8")
            estimate = batch / "replacement.txt"
            estimate.write_text("unreadable", encoding="utf-8")
            updated = [*open_request, "requested"]
            self.assertEqual(statuses(), updated)
            estimate.write_text("Reference: DEV-002\nZone: front bumper\n"
                                "Montant total TTC: 4200 EUR\n"
                                "Date du devis: 2026-11-21", encoding="utf-8")
            self.assertEqual(statuses(), [*updated, "verified"])
            self.assertEqual(statuses(), [*updated, "verified"])
            with self.assertRaises(ValueError):
                statuses(True)
            other = callback_snapshot(root, "CLM-SYN-004", database)
            self.assertEqual(other["estimate_request_history"], [])
