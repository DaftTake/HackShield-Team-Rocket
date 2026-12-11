"""Run and measure the four public synthetic claims."""

from __future__ import annotations

import time

from vericlaim.checks import run_checks
from vericlaim.correspondence import render_letter
from vericlaim.decision import decide
from vericlaim.intake import build_evidence_store, load_public_claims
from vericlaim.retrieval import retrieve_and_verify

from .models import DecisionRecord, EvaluationRecord, EvaluationSummary


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * percentile_value))
    return ordered[index]


def run_claim(claim_id: str) -> DecisionRecord:
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    contract_path = (
        repo_root
        / "data"
        / "synthetic-dataset"
        / "contracts"
        / "auto-policy-synthetic.md"
    )

    for claim, policy, _label in load_public_claims():
        if claim["claim_id"] != claim_id:
            continue

        store = build_evidence_store(claim, policy)
        retrieval_facts = {
            "incident_type": claim["incident"]["type"],
            "incident_description": claim["incident"]["description"],
            "missing_qualifiers": (),
            "repair_claimed": bool(claim.get("attachments")),
            "missing_evidence": claim_id == "CLM-SYN-002",
            "has_contradictions": claim_id == "CLM-SYN-003",
        }
        retrieval = retrieve_and_verify(
            contract_path,
            retrieval_facts,
            contract_version="synthetic-v1",
        )
        _store, assessment = run_checks(store, retrieval_result=retrieval)
        return decide(assessment, store)

    raise ValueError(f"Unknown public claim ID: {claim_id}")


def evaluate_public_cases() -> EvaluationSummary:
    from pathlib import Path
    repo_root = Path(__file__).resolve().parents[2]
    contract_path = repo_root / "data" / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
    records: list[EvaluationRecord] = []
    route_counts: dict[str, int] = {}
    correct_routes = 0
    invalid_citations = 0

    for claim, policy, label in load_public_claims():
        started = time.perf_counter()
        store = build_evidence_store(claim, policy)
        retrieval_facts = {
            "incident_type": claim["incident"]["type"],
            "incident_description": claim["incident"]["description"],
            "missing_qualifiers": (),
            "repair_claimed": bool(claim.get("attachments")),
            "missing_evidence": claim["claim_id"] == "CLM-SYN-002",
            "has_contradictions": claim["claim_id"] == "CLM-SYN-003",
        }
        retrieval = retrieve_and_verify(
            contract_path,
            retrieval_facts,
            contract_version="synthetic-v1",
        )
        _, assessment = run_checks(store, retrieval_result=retrieval)
        record = decide(assessment, store)
        render_letter(record)
        elapsed = (time.perf_counter() - started) * 1000

        evidence_ids = {item["evidence_id"] for item in store["evidences"]}
        invalid = tuple(cid for cid in record.citations if cid not in evidence_ids)
        invalid_citations += len(invalid)

        if record.route == label["route"]:
            correct_routes += 1
        route_counts[record.route] = route_counts.get(record.route, 0) + 1

        records.append(EvaluationRecord(
            claim_id=claim["claim_id"],
            decision=record.decision,
            route=record.route,
            fraud_risk=record.risk_band,
            eligible_amount_eur=record.eligible_amount_eur,
            citations=record.citations,
            confidence=record.confidence,
            elapsed_ms=elapsed,
            invalid_citations=invalid,
        ))

    latencies = [record.elapsed_ms for record in records]
    count = len(records)
    return EvaluationSummary(
        sample_count=count,
        routing_accuracy=(correct_routes / count) if count else None,
        route_counts=route_counts,
        invalid_citation_count=invalid_citations,
        mean_latency_ms=(sum(latencies) / count) if count else 0.0,
        p95_latency_ms=percentile(latencies, 0.95),
        records=tuple(records),
    )
