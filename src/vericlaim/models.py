"""Small typed records shared by the VeriClaim MVP."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


Decision = Literal["covered", "not_covered", "undetermined"]
Route = Literal["automatic", "human_review", "fraud_review", "technical_review"]


@dataclass(frozen=True)
class DecisionRecord:
    claim_id: str
    snapshot_revision: int
    rule_version: str
    decision: Decision
    route: Route
    fraud_score: float
    risk_band: Literal["low", "medium", "high", "unknown"]
    risk_assessable: bool
    fraud_signals: tuple[dict[str, object], ...]
    confidence: float
    reason_codes: tuple[str, ...]
    eligible_amount_eur: int | None
    citations: tuple[str, ...]
    clause_ids: tuple[str, ...]
    needs_human_review: bool
    explanation: str


@dataclass(frozen=True)
class LetterDraft:
    claim_id: str
    decision_revision: int
    audience: Literal["client", "handler"]
    subject: str
    body: str


@dataclass(frozen=True)
class EvaluationRecord:
    claim_id: str
    decision: Decision
    route: Route
    fraud_risk: Literal["low", "medium", "high", "unknown"]
    eligible_amount_eur: int | None
    citations: tuple[str, ...]
    confidence: float
    elapsed_ms: float
    invalid_citations: tuple[str, ...] = ()


@dataclass
class EvaluationSummary:
    sample_count: int
    routing_accuracy: float | None
    route_counts: dict[str, int] = field(default_factory=dict)
    invalid_citation_count: int = 0
    mean_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    records: tuple[EvaluationRecord, ...] = ()
