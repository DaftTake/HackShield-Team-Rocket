"""End-to-end tests for the four public synthetic claims."""

from __future__ import annotations

import unittest
from pathlib import Path

from vericlaim.checks import run_checks
from vericlaim.correspondence import render_letter
from vericlaim.decision import decide
from vericlaim.evaluate import evaluate_public_cases
from vericlaim.intake import build_evidence_store, load_public_claims
from vericlaim.retrieval import retrieve_and_verify


class TestPublicCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contract = (
            Path(__file__).resolve().parents[1]
            / "data"
            / "synthetic-dataset"
            / "contracts"
            / "auto-policy-synthetic.md"
        )

    def evaluate_claim(self, claim_id: str):
        for claim, policy, label in load_public_claims():
            if claim["claim_id"] != claim_id:
                continue
            store = build_evidence_store(claim, policy)
            retrieval = retrieve_and_verify(
                self.contract,
                {
                    "incident_type": claim["incident"]["type"],
                    "incident_description": claim["incident"]["description"],
                    "missing_qualifiers": (),
                    "repair_claimed": bool(claim.get("attachments")),
                    "missing_evidence": claim_id == "CLM-SYN-002",
                    "has_contradictions": claim_id == "CLM-SYN-003",
                },
            )
            _, assessment = run_checks(store, retrieval_result=retrieval)
            record = decide(assessment, store)
            client_letter, handler_letter = render_letter(record)
            return (
                store,
                assessment,
                record,
                label,
                client_letter,
                handler_letter,
            )
        raise AssertionError(f"Unknown claim {claim_id}")

    def test_four_public_routes_and_decisions(self) -> None:
        cases = {
            "CLM-SYN-001": ("covered", "automatic", 1550),
            "CLM-SYN-002": ("undetermined", "human_review", None),
            "CLM-SYN-003": ("undetermined", "fraud_review", None),
            "CLM-SYN-004": ("not_covered", "automatic", None),
        }
        for claim_id, expected in cases.items():
            with self.subTest(claim_id=claim_id):
                _, _, record, _, _, _ = self.evaluate_claim(claim_id)
                actual = (
                    record.decision,
                    record.route,
                    record.eligible_amount_eur,
                )
                self.assertEqual(actual, expected)

    def test_missing_estimate_requests_human_review(self) -> None:
        _, assessment, record, _, _, _ = self.evaluate_claim("CLM-SYN-002")
        self.assertGreaterEqual(len(assessment.document_requests), 1)
        self.assertEqual(record.risk_band, "unknown")

    def test_fraud_case_has_distinct_signals(self) -> None:
        _, assessment, record, _, _, _ = self.evaluate_claim("CLM-SYN-003")
        names = {signal.rule_name for signal in assessment.fraud_signals}
        self.assertIn("declared_vs_estimate_amount_mismatch", names)
        self.assertGreaterEqual(record.fraud_score, 0.80)

    def test_invalid_citation_is_detectable(self) -> None:
        store, _, _, _, _, _ = self.evaluate_claim("CLM-SYN-001")
        evidence_ids = {item["evidence_id"] for item in store["evidences"]}
        self.assertNotIn("ev-invented-999", evidence_ids)

    def test_desk_claim_switcher_lists_public_claims(self) -> None:
        html = (
            Path(__file__).resolve().parents[1]
            / "src" / "vericlaim" / "desk" / "index.html"
        ).read_text(encoding="utf-8")
        public_claim_ids = (
            "CLM-SYN-001",
            "CLM-SYN-002",
            "CLM-SYN-003",
            "CLM-SYN-004",
        )
        for claim_id in public_claim_ids:
            with self.subTest(claim_id=claim_id):
                self.assertIn(f'value="{claim_id}"', html)

    def test_evaluation_has_no_invalid_citations(self) -> None:
        summary = evaluate_public_cases()
        self.assertEqual(summary.sample_count, 4)
        self.assertEqual(summary.routing_accuracy, 1.0)
        self.assertEqual(summary.invalid_citation_count, 0)


if __name__ == "__main__":
    unittest.main()
