"""Deterministic blind decision function for validated EvidenceStore snapshots."""

from __future__ import annotations

from vericlaim.checks import CheckAssessment

from .models import DecisionRecord

RULE_VERSION = "vericlaim-synthetic-v1"


def decide(
    assessment: CheckAssessment,
    evidence_store: dict[str, object],
) -> DecisionRecord:
    """Route and decide from an assessment snapshot without reading raw sources."""
    active_evidence = evidence_store.get("evidences")
    evidence_ids = {
        item["evidence_id"]
        for item in active_evidence
        if isinstance(item, dict) and isinstance(item.get("evidence_id"), str)
    } if isinstance(active_evidence, list) else set()

    citations = tuple(sorted(set(assessment.cited_evidence_ids) & evidence_ids))
    clause_ids = tuple(sorted(set(assessment.applicable_clause_ids)))

    if not assessment.provenance_valid:
        return DecisionRecord(
            assessment.claim_id, assessment.snapshot_revision, RULE_VERSION,
            "undetermined", "technical_review", assessment.fraud_score,
            assessment.risk_band, assessment.risk_assessable,
            tuple({"rule_name": s.rule_name, "contribution": s.contribution,
                   "explanation": s.explanation} for s in assessment.fraud_signals),
            min(assessment.confidence, 0.69), assessment.reason_codes,
            None, citations, clause_ids, True,
            "The evidence snapshot failed provenance validation and requires technical human review.",
        )

    if assessment.risk_band == "high" and assessment.risk_assessable:
        return DecisionRecord(
            assessment.claim_id, assessment.snapshot_revision, RULE_VERSION,
            "undetermined", "fraud_review", assessment.fraud_score,
            assessment.risk_band, assessment.risk_assessable,
            tuple({"rule_name": s.rule_name, "contribution": s.contribution,
                   "explanation": s.explanation} for s in assessment.fraud_signals),
            min(assessment.confidence, 0.69), assessment.reason_codes,
            None, citations, ("C-01", "C-04"), True,
            "Material evidence conflicts require fraud review. No automatic accusation or denial is made.",
        )

    if assessment.exclusion_established:
        return DecisionRecord(
            assessment.claim_id, assessment.snapshot_revision, RULE_VERSION,
            "not_covered", "automatic", assessment.fraud_score,
            assessment.risk_band, assessment.risk_assessable,
            tuple(), min(assessment.confidence, 1.0), assessment.reason_codes,
            None, citations, ("C-02",), False,
            "Mechanical failure without an insured collision is excluded under the applicable collision cover.",
        )

    if assessment.missing_fields or assessment.consistency_status != "consistent":
        return DecisionRecord(
            assessment.claim_id, assessment.snapshot_revision, RULE_VERSION,
            "undetermined", "human_review", assessment.fraud_score,
            assessment.risk_band, assessment.risk_assessable,
            tuple({"rule_name": s.rule_name, "contribution": s.contribution,
                   "explanation": s.explanation} for s in assessment.fraud_signals),
            min(assessment.confidence, 0.69), assessment.reason_codes,
            None, citations, tuple(cid for cid in clause_ids if cid in {"C-01", "C-03", "C-04", "C-05"}), True,
            "Required evidence or a material ambiguity has not been resolved.",
        )

    if (
        assessment.coverage_active is True
        and assessment.coverage_type_covered is True
        and assessment.verified_repair_amount_minor is not None
        and assessment.deductible_minor is not None
        and "C-01" in clause_ids
        and "C-05" in clause_ids
    ):
        payout = max(0, assessment.verified_repair_amount_minor - assessment.deductible_minor) // 100
        return DecisionRecord(
            assessment.claim_id, assessment.snapshot_revision, RULE_VERSION,
            "covered", "automatic", assessment.fraud_score,
            assessment.risk_band, assessment.risk_assessable,
            tuple(), min(assessment.confidence, 1.0), assessment.reason_codes,
            payout, citations, ("C-01", "C-05"), False,
            "The eligible repair amount is covered after applying the deductible.",
        )

    return DecisionRecord(
        assessment.claim_id, assessment.snapshot_revision, RULE_VERSION,
        "undetermined", "human_review", assessment.fraud_score,
        assessment.risk_band, assessment.risk_assessable,
        tuple(), min(assessment.confidence, 0.69), assessment.reason_codes,
        None, citations, clause_ids, True,
        "The available evidence does not satisfy every automatic decision requirement.",
    )
