"""Unit tests for deterministic contract clause retrieval (Person B — Milestone 1)."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from vericlaim.retrieval import (
    ClauseCandidate,
    ClauseVerificationError,
    ContractClauseIndex,
    ContractVersionMismatchError,
    FTS5UnavailableError,
    ensure_fts5_available,
    normalize_and_expand_query,
    parse_contract_clauses,
    retrieve_and_verify,
    to_contract_evidence_item,
    verify_clause_applicability,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "data" / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
EVIDENCE_ID_RE = re.compile(r"^ev-[a-z0-9-]+$")


class TestContractParsing(unittest.TestCase):
    def test_parses_all_five_clauses_with_exact_text_and_anchors(self) -> None:
        clauses = parse_contract_clauses(CONTRACT_PATH, contract_version="synthetic-v1")
        self.assertEqual([c.clause_id for c in clauses], ["C-01", "C-02", "C-03", "C-04", "C-05"])

        expected_hash = hashlib.sha256(CONTRACT_PATH.read_bytes()).hexdigest()
        for clause in clauses:
            self.assertEqual(clause.contract_version, "synthetic-v1")
            self.assertEqual(clause.contract_hash, expected_hash)
            self.assertEqual(clause.source_anchor, f"auto-policy-synthetic.md#{clause.clause_id}")
            self.assertGreater(clause.line_end, clause.line_start)

        by_id = {c.clause_id: c for c in clauses}
        self.assertEqual(by_id["C-01"].title, "Collision damage")
        self.assertEqual(
            by_id["C-01"].body,
            "Collision damage is covered when the incident occurs between the policy "
            "effective dates and the reported damage is consistent with the declared event.",
        )
        self.assertEqual(by_id["C-05"].title, "Deductible")
        self.assertEqual(
            by_id["C-05"].body,
            "When a covered claim is accepted, the deductible stated in the policy is "
            "subtracted from the eligible repair amount.",
        )

    def test_negations_and_exceptions_preserved(self) -> None:
        clauses = {c.clause_id: c for c in parse_contract_clauses(CONTRACT_PATH)}
        self.assertIn("without an insured collision", clauses["C-02"].body)
        self.assertIn("Missing evidence does not prove fraud", clauses["C-03"].body)
        self.assertIn("not, by itself, proof of fraud", clauses["C-04"].body)


class TestFTS5AndBM25Ranking(unittest.TestCase):
    def setUp(self) -> None:
        self.clauses = parse_contract_clauses(CONTRACT_PATH, contract_version="synthetic-v1")
        self.contract_hash = self.clauses[0].contract_hash
        self.index = ContractClauseIndex()
        self.index.index_clauses(self.clauses)

    def tearDown(self) -> None:
        self.index.close()

    def test_fts5_unavailable_raises_explicit_error_without_fallback(self) -> None:
        fake_conn = mock.MagicMock()
        fake_conn.execute.side_effect = sqlite3.OperationalError("no such module: fts5")
        with mock.patch("vericlaim.retrieval.sqlite3.connect", return_value=fake_conn):
            with self.assertRaises(FTS5UnavailableError):
                ensure_fts5_available()

    def test_collision_query_retrieves_c01_within_top_3(self) -> None:
        hits = self.index.search_single_query(
            "collision damage covered",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertLessEqual(len(hits), 3)
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0].clause.clause_id, "C-01")
        self.assertLess(hits[0].bm25_score, 0.0)  # SQLite BM25 ascending (more negative = better)

    def test_deductible_query_retrieves_c05(self) -> None:
        hits = self.index.search_single_query(
            "deductible",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertEqual([h.clause.clause_id for h in hits], ["C-05"])

    def test_mechanical_failure_query_retrieves_c02(self) -> None:
        hits = self.index.search_single_query(
            "mechanical failure",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0].clause.clause_id, "C-02")

    def test_french_synonyms_retrieve_english_clauses_and_preserve_negation_meta(self) -> None:
        deductible_q = normalize_and_expand_query("franchise", name="fr-deductible")
        deductible_hits = self.index.search_single_query(
            deductible_q,
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
        )
        self.assertEqual(deductible_hits[0].clause.clause_id, "C-05")

        mech_q = normalize_and_expand_query("panne mécanique sans collision", name="fr-mech")
        self.assertIn("sans collision", mech_q.negations_present)
        self.assertIn("sans collision", mech_q.qualifiers_present)
        mech_hits = self.index.search_single_query(
            mech_q,
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
        )
        self.assertEqual(mech_hits[0].clause.clause_id, "C-02")

        coll_q = normalize_and_expand_query("dommages collision", name="fr-collision")
        coll_hits = self.index.search_single_query(
            coll_q,
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
        )
        self.assertIn("C-01", [h.clause.clause_id for h in coll_hits])

        coll_cov_q = normalize_and_expand_query("dommages collision couvert", name="fr-collision-covered")
        coll_cov_hits = self.index.search_single_query(
            coll_cov_q,
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
        )
        self.assertEqual([h.clause.clause_id for h in coll_cov_hits], ["C-01", "C-02", "C-05"])

    def test_apostrophe_normalization_for_french_queries(self) -> None:
        for raw_query in ("date d'effet", "date d’effet", "dates d'effet"):
            parsed = normalize_and_expand_query(raw_query, name="fr-effective-dates")
            self.assertIn("effective", parsed.expanded_terms)
            self.assertIn("dates", parsed.expanded_terms)
            self.assertNotIn("d", parsed.expanded_terms)

            hits = self.index.search_single_query(
                parsed,
                contract_version="synthetic-v1",
                contract_hash=self.contract_hash,
                top_k=3,
            )
            self.assertEqual(hits[0].clause.clause_id, "C-01")

    def test_c03_and_c04_retrieval_queries(self) -> None:
        c03_hits = self.index.search_single_query(
            "missing evidence human review",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertIn("C-03", [h.clause.clause_id for h in c03_hits])

        c03_fr_hits = self.index.search_single_query(
            "preuve manquante",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertEqual(c03_fr_hits[0].clause.clause_id, "C-03")

        c04_hits = self.index.search_single_query(
            "material contradictions fraud review",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertEqual(c04_hits[0].clause.clause_id, "C-04")

        c04_fr_hits = self.index.search_single_query(
            "fraude contradiction",
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertEqual(c04_fr_hits[0].clause.clause_id, "C-04")

    def test_top_k_3_truncates_broad_query_and_index_is_idempotent(self) -> None:
        broad = "collision mechanical evidence contradictions deductible"
        hits = self.index.search_single_query(
            broad,
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertEqual(len(hits), 3)

        # Re-indexing the same clauses must be idempotent and keep identical scores.
        self.index.index_clauses(self.clauses)
        hits_after = self.index.search_single_query(
            broad,
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        self.assertEqual(
            [(h.clause.clause_id, h.bm25_score) for h in hits],
            [(h.clause.clause_id, h.bm25_score) for h in hits_after],
        )

    def test_title_weighted_higher_than_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "weighted.md"
            p.write_text(
                "# Test\n\n"
                "## Clause C-01 - Alpha\n\n"
                "This clause mentions deductible inside the body text only.\n\n"
                "## Clause C-02 - Deductible\n\n"
                "This clause covers general policy subtraction rules only.\n",
                encoding="utf-8",
            )
            clauses = parse_contract_clauses(p, contract_version="weight-test")
            with ContractClauseIndex() as idx:
                idx.index_clauses(clauses)
                hits = idx.search_single_query(
                    "deductible",
                    contract_version="weight-test",
                    contract_hash=clauses[0].contract_hash,
                    top_k=3,
                )
            self.assertEqual([h.clause.clause_id for h in hits], ["C-02", "C-01"])
            self.assertLess(hits[0].bm25_score, hits[1].bm25_score)

    def test_deduplication_and_deterministic_tie_breaking(self) -> None:
        q1 = normalize_and_expand_query("collision damage", name="q1")
        q2 = normalize_and_expand_query("dommages collision", name="q2")
        run1 = self.index.search_queries(
            [q1, q2],
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        run2 = self.index.search_queries(
            [q1, q2],
            contract_version="synthetic-v1",
            contract_hash=self.contract_hash,
            top_k=3,
        )
        ids_1 = [c.clause.clause_id for c in run1]
        ids_2 = [c.clause.clause_id for c in run2]
        self.assertEqual(len(ids_1), len(set(ids_1)))
        self.assertEqual(ids_1, ids_2)
        self.assertEqual(set(run1[0].matched_queries), {"q1", "q2"})
        self.assertIn("q1", run1[0].query_ranks)
        self.assertIn("q2", run1[0].query_ranks)

        # Explicit tie-breaker test with identical title/body across C-02 and C-01.
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "ties.md"
            p.write_text(
                "# Tie\n\n"
                "## Clause C-02 - Identical\n\nSame collision text.\n\n"
                "## Clause C-01 - Identical\n\nSame collision text.\n",
                encoding="utf-8",
            )
            tie_clauses = parse_contract_clauses(p, contract_version="tie-v1")
            with ContractClauseIndex() as idx:
                idx.index_clauses(tie_clauses)
                tie_hits = idx.search_single_query(
                    "collision",
                    contract_version="tie-v1",
                    contract_hash=tie_clauses[0].contract_hash,
                    top_k=3,
                )
            self.assertEqual([h.clause.clause_id for h in tie_hits], ["C-01", "C-02"])
            self.assertEqual(tie_hits[0].bm25_score, tie_hits[1].bm25_score)


class TestApplicabilityAndVersionIsolation(unittest.TestCase):
    def test_applicability_verification_respects_qualifiers_without_making_decisions(self) -> None:
        # Collision case: C-02 ("without an insured collision") MUST NOT be marked applicable.
        collision_res = retrieve_and_verify(
            CONTRACT_PATH,
            facts={
                "incident_type": "collision",
                "has_collision": True,
                "has_repair_estimate": True,
                "policy_effective_dates_valid": True,
                "damage_consistent": True,
            },
            queries=["collision damage mechanical failure deductible"],
        )
        applicable_ids = {v.clause.clause_id for v in collision_res.verified_clauses if v.applicable}
        self.assertIn("C-01", applicable_ids)
        self.assertIn("C-05", applicable_ids)
        self.assertNotIn("C-02", applicable_ids)

        c02_verified = next(v for v in collision_res.verified_clauses if v.clause.clause_id == "C-02")
        self.assertFalse(c02_verified.applicable)
        self.assertIn("without an insured collision", c02_verified.missing_qualifiers)

        # Mechanical failure without collision: C-02 IS applicable, C-05 deductible is NOT.
        mech_res = retrieve_and_verify(
            CONTRACT_PATH,
            facts={
                "incident_type": "mechanical_failure",
                "incident_description": "Engine failure without a collision.",
                "has_collision": False,
                "without_collision": True,
                "has_repair_estimate": True,
            },
        )
        mech_applicable = {v.clause.clause_id for v in mech_res.verified_clauses if v.applicable}
        self.assertEqual(mech_applicable, {"C-02"})

        # Verify retrieval never fabricates a decision attribute.
        self.assertFalse(hasattr(mech_res, "decision"))
        self.assertFalse(hasattr(mech_res, "route"))

    def test_verify_clause_applicability_handles_not_no_without_and_sans_negations(self) -> None:
        clauses = parse_contract_clauses(CONTRACT_PATH, contract_version="synthetic-v1")
        contract_hash = clauses[0].contract_hash
        cands = [ClauseCandidate(c, -1.0, i + 1, ("q",)) for i, c in enumerate(clauses)]

        for desc in (
            "Engine failure, not a collision.",
            "Engine failure with no collision.",
            "Engine failure without collision.",
            "Panne moteur sans collision.",
        ):
            verified, _ = verify_clause_applicability(
                cands,
                clauses,
                facts={"incident_type": "mechanical_failure", "incident_description": desc},
                expected_contract_version="synthetic-v1",
                expected_contract_hash=contract_hash,
            )
            c02 = next(v for v in verified if v.clause.clause_id == "C-02")
            self.assertTrue(c02.applicable, msg=f"Expected C-02 applicable for: {desc}")
            self.assertTrue(c02.prerequisites_satisfied)

        # Even if text mentions 'no collision', an explicit has_collision=True conflict must block C-02.
        conflicted, _ = verify_clause_applicability(
            cands,
            clauses,
            facts={
                "incident_type": "mechanical_failure",
                "incident_description": "Engine failure with no collision.",
                "has_collision": True,
            },
            expected_contract_version="synthetic-v1",
            expected_contract_hash=contract_hash,
        )
        c02_conflicted = next(v for v in conflicted if v.clause.clause_id == "C-02")
        self.assertFalse(c02_conflicted.applicable)

    def test_wrong_contract_versions_are_not_mixed(self) -> None:
        v1_clauses = parse_contract_clauses(CONTRACT_PATH, contract_version="v1")
        v1_hash = v1_clauses[0].contract_hash

        with tempfile.TemporaryDirectory() as tmpdir:
            v2_path = Path(tmpdir) / "auto-policy-v2.md"
            v2_path.write_text(
                "# Synthetic Auto Policy v2\n\n"
                "## Clause C-09 - Cyber glass special\n\n"
                "Unique v2 token xyzzycollision deductible coverage.\n",
                encoding="utf-8",
            )
            v2_clauses = parse_contract_clauses(v2_path, contract_version="v2")
            v2_hash = v2_clauses[0].contract_hash
            self.assertNotEqual(v1_hash, v2_hash)

            with ContractClauseIndex() as idx:
                idx.index_clauses(v1_clauses)
                idx.index_clauses(v2_clauses)

                v1_hits = idx.search_single_query(
                    "xyzzycollision collision deductible",
                    contract_version="v1",
                    contract_hash=v1_hash,
                    top_k=5,
                )
                self.assertTrue(all(h.clause.contract_version == "v1" for h in v1_hits))
                self.assertNotIn("C-09", {h.clause.clause_id for h in v1_hits})

                v2_hits = idx.search_single_query(
                    "xyzzycollision",
                    contract_version="v2",
                    contract_hash=v2_hash,
                    top_k=5,
                )
                self.assertEqual([h.clause.clause_id for h in v2_hits], ["C-09"])

            # Mixing a v2 candidate into v1 verification must fail explicitly.
            wrong_candidate = ClauseCandidate(
                clause=v2_clauses[0],
                bm25_score=-1.0,
                rank=1,
                matched_queries=("q",),
            )
            with self.assertRaises(ContractVersionMismatchError):
                verify_clause_applicability(
                    [wrong_candidate],
                    v1_clauses,
                    facts={"incident_type": "collision"},
                    expected_contract_version="v1",
                    expected_contract_hash=v1_hash,
                )

    def test_tampered_clause_text_rejected_and_evidence_item_valid(self) -> None:
        clauses = parse_contract_clauses(CONTRACT_PATH, contract_version="v1")
        tampered = replace(clauses[0], body="Invented coverage text.")
        tampered_cand = ClauseCandidate(
            clause=tampered,
            bm25_score=-1.0,
            rank=1,
            matched_queries=("q",),
        )
        with self.assertRaises(ClauseVerificationError):
            verify_clause_applicability(
                [tampered_cand],
                clauses,
                facts={"incident_type": "collision"},
                expected_contract_version="v1",
                expected_contract_hash=clauses[0].contract_hash,
            )

        res = retrieve_and_verify(
            CONTRACT_PATH,
            facts={
                "incident_type": "collision",
                "has_collision": True,
                "has_repair_estimate": True,
                "policy_effective_dates_valid": True,
                "damage_consistent": True,
            },
        )
        c01 = next(v for v in res.verified_clauses if v.clause.clause_id == "C-01")
        ev = to_contract_evidence_item(c01, claim_id="CLM-SYN-001")
        self.assertRegex(ev["evidence_id"], EVIDENCE_ID_RE)
        self.assertEqual(ev["evidence_id"], "ev-contract-c-01")
        self.assertEqual(ev["source_type"], "contract")
        self.assertEqual(ev["source_ref"], "auto-policy-synthetic.md#C-01")
        self.assertEqual(ev["attributes"]["quote"], clauses[0].body)
        self.assertEqual(ev["attributes"]["claim_id"], "CLM-SYN-001")
        self.assertTrue(ev["attributes"]["applicable"])
        self.assertTrue(ev["attributes"]["prerequisites_satisfied"])
        self.assertEqual(ev["attributes"]["missing_qualifiers"], [])

    def test_c01_remains_citable_when_prerequisites_unmet_or_disputed(self) -> None:
        # CLM-SYN-003 style: collision incident with material contradictions (damage_consistent=False).
        syn003_res = retrieve_and_verify(
            CONTRACT_PATH,
            facts={
                "incident_type": "collision",
                "has_collision": True,
                "has_repair_estimate": True,
                "policy_effective_dates_valid": True,
                "damage_consistent": False,
                "has_contradictions": True,
            },
        )
        by_id = {v.clause.clause_id: v for v in syn003_res.verified_clauses}
        self.assertIn("C-01", by_id)
        self.assertIn("C-04", by_id)
        self.assertTrue(by_id["C-01"].applicable)
        self.assertFalse(by_id["C-01"].prerequisites_satisfied)
        self.assertEqual(
            by_id["C-01"].missing_qualifiers,
            ("reported damage consistent with declared event",),
        )
        self.assertTrue(by_id["C-04"].applicable)
        self.assertTrue(by_id["C-04"].prerequisites_satisfied)

        ev_c01 = to_contract_evidence_item(by_id["C-01"], claim_id="CLM-SYN-003")
        self.assertTrue(ev_c01["attributes"]["applicable"])
        self.assertFalse(ev_c01["attributes"]["prerequisites_satisfied"])

        # Unverified collision facts (effective dates and damage consistency not yet checked):
        # C-01 is citable as the governing clause, but prerequisites_satisfied MUST be False.
        partial_res = retrieve_and_verify(
            CONTRACT_PATH,
            facts={"incident_type": "collision", "has_collision": True},
        )
        c01_partial = next(v for v in partial_res.verified_clauses if v.clause.clause_id == "C-01")
        self.assertTrue(c01_partial.applicable)
        self.assertFalse(c01_partial.prerequisites_satisfied)
        self.assertEqual(
            set(c01_partial.missing_qualifiers),
            {
                "incident within policy effective dates",
                "reported damage consistent with declared event",
            },
        )

    def test_c03_missing_evidence_and_full_corpus_fallback(self) -> None:
        # CLM-SYN-002 style: missing_evidence=True retrieves and verifies C-03.
        res_002 = retrieve_and_verify(
            CONTRACT_PATH,
            facts={
                "incident_type": "collision",
                "has_collision": True,
                "missing_evidence": True,
            },
        )
        applicable_002 = {v.clause.clause_id for v in res_002.verified_clauses if v.applicable}
        self.assertIn("C-03", applicable_002)

        # Narrow query matching only C-01/C-02 ('collision' without 'deductible') should
        # recover C-05 via full-corpus fallback while keeping bm25_recall_ids separate.
        facts = {
            "incident_type": "collision",
            "has_collision": True,
            "has_repair_estimate": True,
            "policy_effective_dates_valid": True,
            "damage_consistent": True,
        }
        with_fallback = retrieve_and_verify(
            CONTRACT_PATH,
            facts=facts,
            queries=["collision"],
            include_full_corpus_fallback=True,
        )
        self.assertNotIn("C-05", with_fallback.bm25_recall_ids)
        self.assertIn("C-05", with_fallback.fallback_recovered_ids)
        c05 = next(v for v in with_fallback.verified_clauses if v.clause.clause_id == "C-05")
        self.assertEqual(c05.retrieval_method, "full_scan_fallback")
        self.assertIsNone(c05.bm25_score)

        without_fallback = retrieve_and_verify(
            CONTRACT_PATH,
            facts=facts,
            queries=["collision"],
            include_full_corpus_fallback=False,
        )
        self.assertEqual(without_fallback.fallback_recovered_ids, ())
        self.assertNotIn("C-05", {v.clause.clause_id for v in without_fallback.verified_clauses})

    def test_same_version_label_with_changed_contract_hash_is_isolated(self) -> None:
        clauses_a = parse_contract_clauses(CONTRACT_PATH, contract_version="synthetic-v1")
        hash_a = clauses_a[0].contract_hash

        with tempfile.TemporaryDirectory() as tmpdir:
            edited_path = Path(tmpdir) / "auto-policy-edited.md"
            edited_path.write_text(
                "# Edited Policy\n\n"
                "## Clause C-08 - Hail damage\n\n"
                "Unique hashb hail coverage clause.\n",
                encoding="utf-8",
            )
            clauses_b = parse_contract_clauses(edited_path, contract_version="synthetic-v1")
            hash_b = clauses_b[0].contract_hash
            self.assertNotEqual(hash_a, hash_b)

            with ContractClauseIndex() as idx:
                idx.index_clauses(clauses_a)
                idx.index_clauses(clauses_b)

                hits_a = idx.search_single_query(
                    "hashb collision",
                    contract_version="synthetic-v1",
                    contract_hash=hash_a,
                    top_k=5,
                )
                self.assertEqual({h.clause.clause_id for h in hits_a}, {"C-01", "C-02"})
                self.assertTrue(all(h.clause.contract_hash == hash_a for h in hits_a))
                self.assertNotIn("C-08", {h.clause.clause_id for h in hits_a})

                hits_b = idx.search_single_query(
                    "hashb collision",
                    contract_version="synthetic-v1",
                    contract_hash=hash_b,
                    top_k=5,
                )
                self.assertEqual([h.clause.clause_id for h in hits_b], ["C-08"])
                self.assertTrue(all(h.clause.contract_hash == hash_b for h in hits_b))

            wrong_hash_cand = ClauseCandidate(
                clause=clauses_b[0],
                bm25_score=-1.0,
                rank=1,
                matched_queries=("q",),
            )
            with self.assertRaises(ContractVersionMismatchError):
                verify_clause_applicability(
                    [wrong_hash_cand],
                    clauses_a,
                    facts={"incident_type": "collision"},
                    expected_contract_version="synthetic-v1",
                    expected_contract_hash=hash_a,
                )

    def test_error_paths_for_parsing_querying_and_searching(self) -> None:
        with self.assertRaises(FileNotFoundError):
            parse_contract_clauses(REPO_ROOT / "data" / "does-not-exist.md")

        with self.assertRaises(ValueError):
            normalize_and_expand_query("de la et of the")

        with ContractClauseIndex() as idx:
            idx.index_clauses(parse_contract_clauses(CONTRACT_PATH))
            with self.assertRaises(ValueError):
                idx.search_single_query(
                    "collision",
                    contract_version="synthetic-v1",
                    contract_hash="0" * 64,
                    top_k=0,
                )

        with tempfile.TemporaryDirectory() as tmpdir:
            no_clauses = Path(tmpdir) / "empty.md"
            no_clauses.write_text("# No headings here\nJust text.\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_contract_clauses(no_clauses)

            dup_clauses = Path(tmpdir) / "dup.md"
            dup_clauses.write_text(
                "## Clause C-01 - One\n\nBody one.\n\n"
                "## Clause C-01 - Duplicate\n\nBody two.\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                parse_contract_clauses(dup_clauses)

            empty_body = Path(tmpdir) / "nobody.md"
            empty_body.write_text("## Clause C-01 - Empty\n\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_contract_clauses(empty_body)


if __name__ == "__main__":
    unittest.main()
