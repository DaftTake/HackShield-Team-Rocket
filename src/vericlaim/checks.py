"""Deterministic completeness, provenance, consistency, and explainable fraud-risk checks.

This module validates evidence items, checks policy date activity separately from
coverage-type compatibility, tracks missing or unusable documents, evaluates
context-aware material discrepancies, and computes explainable fraud risk scores.
It never computes final payouts or makes coverage decisions.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Sequence

from vericlaim.retrieval import RetrievalResult, VerifiedClause

_EVIDENCE_ID_RE = re.compile(r"^ev-[a-z0-9-]+$")
_VALID_SOURCE_TYPES: frozenset[str] = frozenset({"form", "image", "pdf", "audio", "contract"})
_UNUSABLE_QUALITY_STATUSES: frozenset[str] = frozenset(
    {"low_quality", "unreadable", "unsupported", "extraction_failed"}
)
_NEGATED_COLLISION_RE = re.compile(
    r"\b(?:"
    r"without(?:\s+(?:an?|any|insured))?\s+collision|"
    r"no(?:\s+(?:insured))?\s+collision|"
    r"not(?:\s+(?:a|an|any|insured))?\s+collision|"
    r"sans(?:\s+(?:une?|aucune))?\s+collision|"
    r"aucune\s+collision|"
    r"pas\s+de\s+collision"
    r")\b"
)

_RELIABLE_CONFIDENCE_FLOOR = 0.70
_FRAUD_REVIEW_THRESHOLD = 0.80
_ESTIMATE_PREDATES_WEIGHT = 0.45
_AMOUNT_MISMATCH_WEIGHT = 0.45
_AMOUNT_MISMATCH_ABS_MINOR = 50_000  # EUR 500.00
_AMOUNT_MISMATCH_REL_RATIO = 0.25

_COVERAGE_ALIASES: dict[str, str] = {
    "dommages collision": "collision_damage",
    "collision damage": "collision_damage",
    "collision_damage": "collision_damage",
    "collision": "collision_damage",
    "responsabilite civile": "third_party_liability",
    "third party liability": "third_party_liability",
    "third_party_liability": "third_party_liability",
    "vol": "theft",
    "theft": "theft",
    "bris de glace": "glass",
    "glass": "glass",
}


@dataclass(frozen=True)
class DocumentRequest:
    """Tracked request for a missing or unusable claim document."""

    request_id: str
    claim_id: str
    expected_role: str
    status: Literal[
        "needed",
        "requested",
        "received",
        "verified",
        "unusable",
        "superseded",
        "withdrawn",
    ]
    owner: Literal["policyholder", "garage", "handler"]
    reason: str
    required_by_clause: str | None = None
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FraudSignalDetail:
    """Structured explainable fraud-risk rule signal."""

    rule_name: str
    contribution: float
    threshold: str
    operand_evidence_ids: tuple[str, ...]
    explanation: str
    decision_relevant: bool = True


@dataclass(frozen=True)
class CheckAssessment:
    """Structured output of deterministic checks consumed by decision.py and correspondence.py."""

    claim_id: str
    snapshot_revision: int
    provenance_valid: bool
    provenance_errors: tuple[str, ...]
    missing_fields: tuple[str, ...]
    unusable_evidence_ids: tuple[str, ...]
    document_requests: tuple[DocumentRequest, ...]
    consistency_status: Literal["consistent", "ambiguous", "inconsistent"]
    consistency_issues: tuple[str, ...]
    fraud_score: float
    risk_band: Literal["low", "medium", "high", "unknown"]
    risk_assessable: bool
    fraud_signals: tuple[FraudSignalDetail, ...]
    # Verified factual assessment (NOT a final coverage decision):
    exclusion_established: bool
    # Separated policy date activity vs. coverage-type compatibility:
    coverage_active: bool | None
    coverage_type_covered: bool | None
    verified_repair_amount_minor: int | None
    deductible_minor: int | None
    currency: str | None
    confidence: float
    applicable_clause_ids: tuple[str, ...]
    cited_evidence_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]


def _fold_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _parse_iso_date(raw: Any) -> datetime.date | None:
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw.strip()):
        return None
    try:
        return datetime.date.fromisoformat(raw.strip())
    except ValueError:
        return None


def _normalize_incident_type(raw_type: Any, description: str) -> str:
    folded_type = _fold_accents(str(raw_type or "").strip())
    folded_desc = _fold_accents(description)
    if (
        "mechanical" in folded_type
        or "panne mecanique" in folded_type
        or "panne moteur" in folded_type
    ):
        return "mechanical_failure"
    if "collision" in folded_type or "choc" in folded_type:
        return "collision"
    if not folded_type:
        if (
            "engine failure" in folded_desc
            or "panne mecanique" in folded_desc
            or "panne moteur" in folded_desc
        ):
            return "mechanical_failure"
        if "collision" in folded_desc or "choc" in folded_desc or "stationnement" in folded_desc:
            return "collision"
    return folded_type or "unknown"


def _normalize_coverages(raw_coverages: Any) -> tuple[str, ...]:
    if raw_coverages is None:
        return ()
    items = [raw_coverages] if isinstance(raw_coverages, str) else list(raw_coverages)
    normalized: list[str] = []
    for item in items:
        key = _fold_accents(str(item).strip())
        if not key:
            continue
        mapped = _COVERAGE_ALIASES.get(key, key.replace(" ", "_"))
        if mapped not in normalized:
            normalized.append(mapped)
    return tuple(normalized)


def _extract_amount_minor(attrs: Mapping[str, Any], *, minor_key: str = "amount_minor", eur_key: str = "amount_eur") -> tuple[int | None, str | None]:
    currency = attrs.get("currency")
    norm_currency = str(currency).upper().strip() if isinstance(currency, str) and currency.strip() else None

    if isinstance(attrs.get(minor_key), int) and not isinstance(attrs.get(minor_key), bool):
        return int(attrs[minor_key]), norm_currency or "EUR"
    eur_val = attrs.get(eur_key)
    if isinstance(eur_val, (int, float)) and not isinstance(eur_val, bool):
        return int(round(float(eur_val) * 100)), norm_currency or "EUR"
    return None, norm_currency


def _infer_field(item: Mapping[str, Any]) -> str | None:
    attrs = item.get("attributes")
    if not isinstance(attrs, Mapping):
        return None
    explicit = attrs.get("field")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()

    source_type = item.get("source_type")
    if "incident_date" in attrs:
        return "incident_date"
    if "incident_type" in attrs:
        return "incident_type"
    if "incident_description" in attrs:
        return "incident_description"
    if "estimate_date" in attrs:
        return "estimate_date"
    if "effective_from" in attrs or "effective_to" in attrs:
        return "policy_effective_dates"
    if "deductible_minor" in attrs or "deductible_eur" in attrs:
        return "policy_deductible"
    if "coverage" in attrs or "coverages" in attrs:
        return "policy_coverage"
    if "policy_id" in attrs:
        return "policy_id"
    if "amount_minor" in attrs or "amount_eur" in attrs:
        if source_type == "pdf":
            return "estimate_total"
        if source_type == "form":
            return "declared_amount"
    if source_type == "image" and ("severity" in attrs or "damage_detected" in attrs):
        return "damage_severity"
    if source_type == "image" and ("zone" in attrs or "zones" in attrs):
        return "damage_zone"
    if "clause_id" in attrs and source_type == "contract":
        return "contract_clause"
    return None


def validate_evidence_provenance(evidence_store: Mapping[str, Any]) -> list[str]:
    """Validate EvidenceStore structure, provenance, IDs, and cross-claim isolation."""
    errors: list[str] = []
    claim_id = evidence_store.get("claim_id")
    if not isinstance(claim_id, str) or not claim_id.strip():
        errors.append("EvidenceStore 'claim_id' must be a non-empty string.")
        claim_id = ""

    domain = evidence_store.get("domain")
    if domain != "auto":
        errors.append(f"EvidenceStore 'domain' must be 'auto', got {domain!r}.")

    evidences = evidence_store.get("evidences")
    if not isinstance(evidences, list):
        errors.append("EvidenceStore 'evidences' must be a list.")
        return errors

    seen_ids: set[str] = set()
    for idx, item in enumerate(evidences):
        if not isinstance(item, Mapping):
            errors.append(f"Evidence item at index {idx} must be an object.")
            continue

        ev_id = item.get("evidence_id")
        if not isinstance(ev_id, str) or not _EVIDENCE_ID_RE.match(ev_id):
            errors.append(f"Evidence item[{idx}] has invalid evidence_id {ev_id!r}.")
        elif ev_id in seen_ids:
            errors.append(f"Duplicate evidence_id {ev_id!r} in snapshot.")
        else:
            seen_ids.add(ev_id)

        source_type = item.get("source_type")
        if source_type not in _VALID_SOURCE_TYPES:
            errors.append(f"Evidence {ev_id or idx!r} has unsupported source_type {source_type!r}.")

        source_ref = item.get("source_ref")
        if not isinstance(source_ref, str) or not source_ref.strip():
            errors.append(f"Evidence {ev_id or idx!r} is missing a non-empty source_ref.")

        claim_text = item.get("claim")
        if not isinstance(claim_text, str) or not claim_text.strip():
            errors.append(f"Evidence {ev_id or idx!r} is missing a non-empty claim text.")

        conf = item.get("confidence")
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not (0.0 <= float(conf) <= 1.0):
            errors.append(f"Evidence {ev_id or idx!r} has out-of-range confidence {conf!r}.")

        attrs = item.get("attributes")
        if attrs is not None:
            if not isinstance(attrs, Mapping):
                errors.append(f"Evidence {ev_id or idx!r} attributes must be an object.")
            else:
                item_claim_id = attrs.get("claim_id")
                if item_claim_id is not None and claim_id and str(item_claim_id) != claim_id:
                    errors.append(
                        f"Cross-claim contamination: evidence {ev_id!r} belongs to "
                        f"claim {item_claim_id!r}, expected {claim_id!r}."
                    )

    return errors


def _collect_active_facts(evidence_store: Mapping[str, Any]) -> dict[str, Any]:
    """Parse active (non-superseded, same-claim) evidence items into typed lists."""
    store_claim_id = str(evidence_store.get("claim_id") or "")
    evidences = evidence_store.get("evidences") or []

    parsed: dict[str, Any] = {
        "incident_dates": [],
        "incident_types": [],
        "incident_descriptions": [],
        "declared_amounts": [],
        "estimate_totals": [],
        "estimate_dates": [],
        "damage_severities": [],
        "damage_zones": [],
        "policy_ids": [],
        "policy_coverages": [],
        "policy_effective_dates": [],
        "policy_deductibles": [],
        "missing_attachments": [],
        "item_qualities": [],
        "contract_clauses": [],
        "collision_flags": [],
        "without_collision_flags": [],
        "all_texts": [],
    }

    for item in evidences:
        if not isinstance(item, Mapping):
            continue
        attrs = item.get("attributes") if isinstance(item.get("attributes"), Mapping) else {}
        item_claim_id = attrs.get("claim_id")
        if item_claim_id is not None and store_claim_id and str(item_claim_id) != store_claim_id:
            # Exclude foreign-claim evidence from active domain calculations.
            continue
        if attrs.get("fact_status") == "superseded":
            continue

        ev_id = str(item.get("evidence_id") or "")
        conf = float(item.get("confidence")) if isinstance(item.get("confidence"), (int, float)) else 0.0
        source_type = str(item.get("source_type") or "")
        claim_text = str(item.get("claim") or "")
        field_name = _infer_field(item)

        if source_type != "contract" and claim_text:
            parsed["all_texts"].append((ev_id, source_type, claim_text))

        if "has_collision" in attrs and attrs["has_collision"] is not None:
            parsed["collision_flags"].append((ev_id, bool(attrs["has_collision"]), conf))
        if "without_collision" in attrs and attrs["without_collision"] is not None:
            parsed["without_collision_flags"].append((ev_id, bool(attrs["without_collision"]), conf))

        entry = {"evidence_id": ev_id, "confidence": conf, "source_type": source_type, "claim": claim_text, "attrs": attrs}

        if field_name == "incident_date":
            parsed["incident_dates"].append(entry)
        elif field_name == "incident_type":
            parsed["incident_types"].append(entry)
        elif field_name == "incident_description":
            parsed["incident_descriptions"].append(entry)
        elif field_name == "declared_amount":
            parsed["declared_amounts"].append(entry)
        elif field_name == "estimate_total":
            parsed["estimate_totals"].append(entry)
        elif field_name == "estimate_date":
            parsed["estimate_dates"].append(entry)
        elif field_name == "damage_severity":
            parsed["damage_severities"].append(entry)
        elif field_name == "damage_zone":
            parsed["damage_zones"].append(entry)
        elif field_name == "policy_id":
            parsed["policy_ids"].append(entry)
        elif field_name == "policy_coverage":
            parsed["policy_coverages"].append(entry)
        elif field_name == "policy_effective_dates":
            parsed["policy_effective_dates"].append(entry)
        elif field_name == "policy_deductible":
            parsed["policy_deductibles"].append(entry)
        elif field_name == "missing_attachment":
            parsed["missing_attachments"].append(entry)
        elif field_name == "item_quality":
            parsed["item_qualities"].append(entry)
        elif field_name == "contract_clause":
            parsed["contract_clauses"].append(entry)

    return parsed


def _assess_collision_signals(parsed: Mapping[str, Any]) -> dict[str, Any]:
    """Determine explicit collision vs. explicit no-collision evidence without assuming False."""
    raw_type = next((e["attrs"].get("incident_type") for e in parsed["incident_types"] if e["attrs"].get("incident_type")), "")
    descriptions = [
        str(e["attrs"].get("incident_description") or e["claim"])
        for e in parsed["incident_descriptions"]
    ]
    if not descriptions:
        descriptions = [
            str(e["claim"]) for e in parsed["incident_types"] if e["claim"]
        ]
    combined_desc = " ".join(descriptions)
    incident_type = _normalize_incident_type(raw_type, combined_desc)

    explicit_true = any(flag is True for _, flag, _ in parsed["collision_flags"])
    explicit_false = any(flag is False for _, flag, _ in parsed["collision_flags"]) or any(
        flag is True for _, flag, _ in parsed["without_collision_flags"]
    )

    folded_desc = _fold_accents(combined_desc)
    folded_non_contract_claims = _fold_accents(
        " ".join(text for _, stype, text in parsed["all_texts"] if stype in {"form", "audio"})
    )
    text_no_collision = bool(
        _NEGATED_COLLISION_RE.search(folded_desc)
        or _NEGATED_COLLISION_RE.search(folded_non_contract_claims)
    )

    # Check if an image explicitly detected impact damage (not merely missing/no-damage).
    image_shows_damage = any(
        (
            e["attrs"].get("damage_detected") is True
            or str(e["attrs"].get("severity") or "").lower() in {"minor", "moderate", "severe"}
        )
        for e in parsed["damage_severities"]
    )

    collision_conflict = bool(
        (explicit_true and (explicit_false or text_no_collision))
        or (incident_type == "mechanical_failure" and (explicit_true or image_shows_damage))
    )

    # Missing has_collision MUST remain None unless explicit verified no-collision exists.
    if explicit_true:
        has_collision: bool | None = True
    elif (explicit_false or text_no_collision) and not collision_conflict:
        has_collision = False
    elif incident_type == "collision":
        has_collision = True
    else:
        has_collision = None

    explicit_no_collision_verified = (
        incident_type == "mechanical_failure"
        and has_collision is False
        and (explicit_false or text_no_collision)
        and not collision_conflict
    )

    return {
        "incident_type": incident_type,
        "incident_description": combined_desc,
        "has_collision": has_collision,
        "without_collision": True if explicit_no_collision_verified else None,
        "explicit_no_collision_verified": explicit_no_collision_verified,
        "collision_conflict": collision_conflict,
    }


def _evaluate_policy(parsed: Mapping[str, Any], incident_type: str) -> dict[str, Any]:
    """Evaluate policy effective dates (coverage_active) separately from coverage compatibility."""
    inc_date_entry = next(iter(parsed["incident_dates"]), None)
    inc_date_raw = inc_date_entry["attrs"].get("incident_date") if inc_date_entry else None
    inc_date_ambiguous = bool(inc_date_entry and inc_date_entry["attrs"].get("date_ambiguous"))
    inc_date = None if inc_date_ambiguous else _parse_iso_date(inc_date_raw)

    eff_entry = next(iter(parsed["policy_effective_dates"]), None)
    eff_from = _parse_iso_date(eff_entry["attrs"].get("effective_from")) if eff_entry else None
    eff_to = _parse_iso_date(eff_entry["attrs"].get("effective_to")) if eff_entry else None
    dates_present_flag = eff_entry["attrs"].get("dates_present") if eff_entry else None

    coverage_active: bool | None
    if eff_entry is not None and dates_present_flag is False:
        coverage_active = None
    elif inc_date is not None and eff_from is not None and eff_to is not None:
        coverage_active = eff_from <= inc_date <= eff_to
    else:
        coverage_active = None

    cov_entry = next(iter(parsed["policy_coverages"]), None)
    raw_cov = None
    if cov_entry:
        raw_cov = cov_entry["attrs"].get("coverages") if "coverages" in cov_entry["attrs"] else cov_entry["attrs"].get("coverage")
    coverages = _normalize_coverages(raw_cov)

    coverage_type_covered: bool | None
    if not coverages or incident_type == "unknown":
        coverage_type_covered = None
    elif incident_type == "collision":
        coverage_type_covered = "collision_damage" in coverages
    elif incident_type == "mechanical_failure":
        coverage_type_covered = "mechanical_failure" in coverages
    else:
        coverage_type_covered = incident_type in coverages

    ded_entry = next(iter(parsed["policy_deductibles"]), None)
    deductible_minor: int | None = None
    ded_currency: str | None = None
    if ded_entry:
        deductible_minor, ded_currency = _extract_amount_minor(
            ded_entry["attrs"], minor_key="deductible_minor", eur_key="deductible_eur"
        )

    return {
        "incident_date": inc_date,
        "incident_date_entry": inc_date_entry,
        "incident_date_ambiguous": inc_date_ambiguous,
        "effective_from": eff_from,
        "effective_to": eff_to,
        "effective_entry": eff_entry,
        "coverage_active": coverage_active,
        "coverages": coverages,
        "coverage_entry": cov_entry,
        "coverage_type_covered": coverage_type_covered,
        "deductible_minor": deductible_minor,
        "deductible_currency": ded_currency,
        "deductible_entry": ded_entry,
    }


def _evaluate_discrepancies(
    parsed: Mapping[str, Any],
    policy_info: Mapping[str, Any],
    *,
    suppress_collision_valuation_rules: bool,
) -> dict[str, Any]:
    """Compare reliable typed operands for estimate date and amount discrepancies."""
    signals: list[FraudSignalDetail] = []
    consistency_issues: list[str] = []
    reason_codes: list[str] = []
    seen_signal_keys: set[tuple[Any, ...]] = set()

    usable_estimates: list[dict[str, Any]] = []
    for entry in parsed["estimate_totals"]:
        amt_minor, curr = _extract_amount_minor(entry["attrs"])
        if amt_minor is not None:
            usable_estimates.append(
                {
                    **entry,
                    "amount_minor": amt_minor,
                    "currency": curr,
                    "tax_basis": str(entry["attrs"].get("tax_basis") or "unknown").upper(),
                    "is_prior_quote": bool(entry["attrs"].get("is_prior_quote", False)),
                }
            )

    # Detect conflicting multiple estimate totals.
    distinct_est_amounts = {(e["amount_minor"], e["currency"]) for e in usable_estimates}
    multiple_conflicting_estimates = len(distinct_est_amounts) > 1
    if multiple_conflicting_estimates:
        consistency_issues.append("Multiple repair estimates report conflicting totals.")
        reason_codes.append("AMBIGUOUS_MULTIPLE_ESTIMATES")

    verified_repair_amount_minor: int | None = None
    estimate_currency: str | None = None
    primary_estimate = usable_estimates[0] if len(distinct_est_amounts) == 1 and usable_estimates else None
    if primary_estimate is not None:
        verified_repair_amount_minor = primary_estimate["amount_minor"]
        estimate_currency = primary_estimate["currency"]

    # Check currency compatibility between estimate and policy deductible.
    ded_curr = policy_info["deductible_currency"]
    if estimate_currency and ded_curr and estimate_currency != ded_curr:
        consistency_issues.append(
            f"Currency mismatch between repair estimate ({estimate_currency}) and policy deductible ({ded_curr})."
        )
        reason_codes.append("CURRENCY_MISMATCH")

    # Estimate date vs. incident date rule.
    inc_date: datetime.date | None = policy_info["incident_date"]
    inc_entry = policy_info["incident_date_entry"]
    for est_date_entry in parsed["estimate_dates"]:
        if est_date_entry["attrs"].get("is_prior_quote") or est_date_entry["attrs"].get("date_ambiguous"):
            continue
        est_date = _parse_iso_date(est_date_entry["attrs"].get("estimate_date"))
        if est_date is None or inc_date is None or inc_entry is None:
            continue
        if est_date_entry["confidence"] < _RELIABLE_CONFIDENCE_FLOOR or inc_entry["confidence"] < _RELIABLE_CONFIDENCE_FLOOR:
            continue
        if est_date < inc_date:
            pair_key = ("estimate_predates_incident", est_date.isoformat(), inc_date.isoformat())
            if pair_key in seen_signal_keys:
                continue
            seen_signal_keys.add(pair_key)
            operands = tuple(sorted({est_date_entry["evidence_id"], inc_entry["evidence_id"]}))
            if suppress_collision_valuation_rules:
                signals.append(
                    FraudSignalDetail(
                        rule_name="estimate_predates_incident",
                        contribution=0.0,
                        threshold="suppressed for uncontested C-02 mechanical exclusion",
                        operand_evidence_ids=operands,
                        explanation=(
                            f"Estimate date {est_date.isoformat()} predates incident date "
                            f"{inc_date.isoformat()}, but valuation timing is immaterial under C-02."
                        ),
                        decision_relevant=False,
                    )
                )
            else:
                signals.append(
                    FraudSignalDetail(
                        rule_name="estimate_predates_incident",
                        contribution=_ESTIMATE_PREDATES_WEIGHT,
                        threshold="estimate_date < incident_date",
                        operand_evidence_ids=operands,
                        explanation=(
                            f"Repair estimate date ({est_date.isoformat()}) predates reported "
                            f"incident date ({inc_date.isoformat()})."
                        ),
                        decision_relevant=True,
                    )
                )
                consistency_issues.append(
                    f"Repair estimate date {est_date.isoformat()} predates incident date {inc_date.isoformat()}."
                )
                reason_codes.append("ESTIMATE_PREDATES_INCIDENT")

    # Declared amount vs. comparable repair estimate rule.
    if primary_estimate is not None and not suppress_collision_valuation_rules:
        est_minor = primary_estimate["amount_minor"]
        est_curr = primary_estimate["currency"]
        est_tax = primary_estimate["tax_basis"]
        for dec_entry in parsed["declared_amounts"]:
            dec_minor, dec_curr = _extract_amount_minor(dec_entry["attrs"])
            if dec_minor is None:
                continue
            dec_tax = str(dec_entry["attrs"].get("tax_basis") or "unknown").upper()

            if dec_curr and est_curr and dec_curr != est_curr:
                consistency_issues.append(
                    f"Currency mismatch between declared amount ({dec_curr}) and repair estimate ({est_curr})."
                )
                reason_codes.append("CURRENCY_MISMATCH")
                continue

            if dec_tax != "UNKNOWN" and est_tax != "UNKNOWN" and dec_tax != est_tax:
                consistency_issues.append(
                    f"Tax basis mismatch ({dec_tax} vs {est_tax}) prevents direct amount comparison."
                )
                reason_codes.append("TAX_BASIS_MISMATCH")
                continue

            if (
                dec_entry["confidence"] < _RELIABLE_CONFIDENCE_FLOOR
                or primary_estimate["confidence"] < _RELIABLE_CONFIDENCE_FLOOR
            ):
                continue

            diff = abs(dec_minor - est_minor)
            if est_minor > 0 and diff > _AMOUNT_MISMATCH_ABS_MINOR and (diff / est_minor) > _AMOUNT_MISMATCH_REL_RATIO:
                pair_key = ("declared_vs_estimate_amount_mismatch", dec_minor, est_minor, est_curr)
                if pair_key in seen_signal_keys:
                    continue
                seen_signal_keys.add(pair_key)
                operands = tuple(sorted({dec_entry["evidence_id"], primary_estimate["evidence_id"]}))
                signals.append(
                    FraudSignalDetail(
                        rule_name="declared_vs_estimate_amount_mismatch",
                        contribution=_AMOUNT_MISMATCH_WEIGHT,
                        threshold="abs_diff > 500 EUR and rel_diff > 25%",
                        operand_evidence_ids=operands,
                        explanation=(
                            f"Declared amount ({dec_minor / 100:.2f} {est_curr}) differs materially from "
                            f"verified estimate ({est_minor / 100:.2f} {est_curr})."
                        ),
                        decision_relevant=True,
                    )
                )
                consistency_issues.append(
                    f"Declared amount ({dec_minor / 100:.2f} {est_curr}) contradicts repair estimate ({est_minor / 100:.2f} {est_curr})."
                )
                reason_codes.append("AMOUNT_MISMATCH")

    return {
        "usable_estimates": usable_estimates,
        "multiple_conflicting_estimates": multiple_conflicting_estimates,
        "verified_repair_amount_minor": verified_repair_amount_minor,
        "currency": estimate_currency or ded_curr,
        "signals": signals,
        "consistency_issues": consistency_issues,
        "reason_codes": reason_codes,
    }


def _build_document_requests(
    claim_id: str,
    parsed: Mapping[str, Any],
    *,
    incident_type: str,
    exclusion_established: bool,
    usable_estimates: Sequence[Mapping[str, Any]],
    existing_requests: Sequence[DocumentRequest],
) -> tuple[list[DocumentRequest], list[str], list[str]]:
    """Collect missing-field names, unusable evidence IDs, and deduplicated DocumentRequests."""
    requests_by_key: dict[tuple[str, str], DocumentRequest] = {}
    for req in existing_requests:
        if req.claim_id == claim_id and req.status not in {"verified", "superseded", "withdrawn"}:
            requests_by_key[(req.expected_role, req.required_by_clause or "")] = req

    missing_fields: list[str] = []
    unusable_ids: list[str] = []

    def _add_request(
        role: str,
        status: Literal["needed", "unusable"],
        owner: Literal["policyholder", "garage", "handler"],
        reason: str,
        clause: str | None,
        ev_ids: tuple[str, ...],
    ) -> None:
        key = (role, clause or "")
        if key in requests_by_key:
            prior = requests_by_key[key]
            merged_ids = tuple(dict.fromkeys([*prior.evidence_ids, *ev_ids]))
            requests_by_key[key] = DocumentRequest(
                request_id=prior.request_id,
                claim_id=claim_id,
                expected_role=role,
                status=status if status == "unusable" else prior.status,
                owner=prior.owner,
                reason=reason if status == "unusable" else prior.reason,
                required_by_clause=prior.required_by_clause,
                evidence_ids=merged_ids,
            )
            return
        digest = hashlib.sha256(f"{claim_id}:{role}:{clause or ''}".encode("utf-8")).hexdigest()[:8]
        requests_by_key[key] = DocumentRequest(
            request_id=f"req-{digest}",
            claim_id=claim_id,
            expected_role=role,
            status=status,
            owner=owner,
            reason=reason,
            required_by_clause=clause,
            evidence_ids=ev_ids,
        )

    # Check explicit unusable item_quality records.
    unusable_estimate_ids: list[str] = []
    for entry in parsed["item_qualities"]:
        attrs = entry["attrs"]
        usable = attrs.get("usable")
        q_status = str(attrs.get("quality_status") or "")
        if usable is False or q_status in _UNUSABLE_QUALITY_STATUSES:
            unusable_ids.append(entry["evidence_id"])
            role = str(attrs.get("expected_role") or ("estimate" if "estimate" in str(attrs.get("source_path") or "").lower() else "attachment"))
            if role == "estimate":
                unusable_estimate_ids.append(entry["evidence_id"])
            _add_request(
                role=role,
                status="unusable",
                owner="policyholder",
                reason=str(attrs.get("reason") or f"Attachment quality status is {q_status or 'unusable'}."),
                clause="C-03",
                ev_ids=(entry["evidence_id"],),
            )

    # Check explicit missing_attachment inventory observations.
    for entry in parsed["missing_attachments"]:
        attrs = entry["attrs"]
        role = str(attrs.get("expected_role") or "estimate")
        if role == "estimate" and "estimate_total" not in missing_fields:
            missing_fields.append("estimate_total")
        elif role != "estimate" and role not in missing_fields:
            missing_fields.append(role)
        _add_request(
            role=role,
            status="needed",
            owner=attrs.get("owner") if attrs.get("owner") in {"policyholder", "garage", "handler"} else "policyholder",
            reason=entry["claim"] or f"Missing required {role} evidence.",
            clause=str(attrs.get("required_by_clause") or "C-03"),
            ev_ids=(entry["evidence_id"],),
        )

    # Collision claims without any usable estimate require estimate_total under C-03.
    if not exclusion_established and incident_type == "collision" and not usable_estimates:
        if "estimate_total" not in missing_fields:
            missing_fields.append("estimate_total")
        if unusable_estimate_ids:
            _add_request(
                role="estimate",
                status="unusable",
                owner="policyholder",
                reason="Repair estimate is unreadable or unusable; please provide a readable copy.",
                clause="C-03",
                ev_ids=tuple(unusable_estimate_ids),
            )
        else:
            _add_request(
                role="estimate",
                status="needed",
                owner="policyholder",
                reason="Repair estimate is required to verify collision repair amount under C-03.",
                clause="C-03",
                ev_ids=(),
            )

    return list(requests_by_key.values()), missing_fields, unusable_ids


def build_retrieval_facts(evidence_store: Mapping[str, Any]) -> dict[str, Any]:
    """Extract normalized facts from an EvidenceStore for retrieval.py."""
    parsed = _collect_active_facts(evidence_store)
    collision = _assess_collision_signals(parsed)
    policy_info = _evaluate_policy(parsed, collision["incident_type"])
    discrepancy = _evaluate_discrepancies(
        parsed,
        policy_info,
        suppress_collision_valuation_rules=collision["explicit_no_collision_verified"],
    )
    requests, missing_fields, unusable_ids = _build_document_requests(
        str(evidence_store.get("claim_id") or ""),
        parsed,
        incident_type=collision["incident_type"],
        exclusion_established=collision["explicit_no_collision_verified"],
        usable_estimates=discrepancy["usable_estimates"],
        existing_requests=(),
    )

    has_contradictions = any(s.decision_relevant and s.contribution > 0.0 for s in discrepancy["signals"]) or collision["collision_conflict"]
    missing_evidence = bool(missing_fields or unusable_ids or requests)

    return {
        "incident_type": collision["incident_type"],
        "incident_description": collision["incident_description"],
        "has_collision": collision["has_collision"],
        "without_collision": collision["without_collision"],
        "coverage": ",".join(policy_info["coverages"]),
        "has_repair_estimate": bool(discrepancy["usable_estimates"]),
        "repair_claimed": bool(parsed["declared_amounts"] or discrepancy["usable_estimates"]),
        "missing_evidence": missing_evidence,
        "has_contradictions": has_contradictions,
        "policy_effective_dates_valid": policy_info["coverage_active"],
        "damage_consistent": not has_contradictions,
    }


def _extract_verified_clauses(
    parsed: Mapping[str, Any],
    retrieval_result: RetrievalResult | None,
) -> list[VerifiedClause | dict[str, Any]]:
    if retrieval_result is not None:
        return list(retrieval_result.verified_clauses)
    clauses: list[dict[str, Any]] = []
    for entry in parsed["contract_clauses"]:
        attrs = entry["attrs"]
        clauses.append(
            {
                "clause_id": str(attrs.get("clause_id") or ""),
                "applicable": bool(attrs.get("applicable", True)),
                "prerequisites_satisfied": bool(attrs.get("prerequisites_satisfied", True)),
                "evidence_id": entry["evidence_id"],
            }
        )
    return clauses


def run_checks(
    evidence_store: Mapping[str, Any],
    *,
    retrieval_result: RetrievalResult | None = None,
    snapshot_revision: int = 1,
    existing_requests: Sequence[DocumentRequest] = (),
) -> tuple[dict[str, Any], CheckAssessment]:
    """Run deterministic provenance, completeness, policy, discrepancy, and fraud checks.

    Returns ``(schema_compliant_evidence_store, CheckAssessment)``.
    """
    claim_id = str(evidence_store.get("claim_id") or "")
    provenance_errors = validate_evidence_provenance(evidence_store)
    provenance_valid = len(provenance_errors) == 0

    parsed = _collect_active_facts(evidence_store)
    collision = _assess_collision_signals(parsed)
    incident_type = collision["incident_type"]
    policy_info = _evaluate_policy(parsed, incident_type)

    verified_clauses = _extract_verified_clauses(parsed, retrieval_result)
    c02_record = next(
        (
            vc
            for vc in verified_clauses
            if (vc.clause.clause_id if isinstance(vc, VerifiedClause) else vc["clause_id"]) == "C-02"
        ),
        None,
    )
    c02_verified = True
    if c02_record is not None:
        if isinstance(c02_record, VerifiedClause):
            c02_verified = c02_record.applicable and c02_record.prerequisites_satisfied
        else:
            c02_verified = c02_record["applicable"] and c02_record["prerequisites_satisfied"]

    # Verified factual assessment ONLY (not a coverage decision).
    # Requires explicit verified no-collision evidence; missing has_collision NEVER qualifies.
    exclusion_established = (
        collision["explicit_no_collision_verified"]
        and c02_verified
        and provenance_valid
    )

    discrepancy = _evaluate_discrepancies(
        parsed,
        policy_info,
        suppress_collision_valuation_rules=exclusion_established,
    )
    requests, missing_fields, unusable_ids = _build_document_requests(
        claim_id,
        parsed,
        incident_type=incident_type,
        exclusion_established=exclusion_established,
        usable_estimates=discrepancy["usable_estimates"],
        existing_requests=existing_requests,
    )

    reason_codes: list[str] = list(discrepancy["reason_codes"])
    consistency_issues: list[str] = list(discrepancy["consistency_issues"])

    if not provenance_valid:
        consistency_issues.extend(provenance_errors)
        reason_codes.append("PROVENANCE_INVALID")

    if collision["collision_conflict"]:
        consistency_issues.append("Conflicting evidence on whether a collision occurred.")
        reason_codes.append("COLLISION_CONFLICT")

    if policy_info["incident_date"] is None:
        missing_fields.append("incident_date")
        if policy_info["incident_date_ambiguous"]:
            consistency_issues.append("Reported incident date is ambiguous and requires confirmation.")
            reason_codes.append("AMBIGUOUS_INCIDENT_DATE")

    if policy_info["coverage_active"] is False:
        consistency_issues.append("Incident date falls outside policy effective dates.")
        reason_codes.append("POLICY_INACTIVE_ON_INCIDENT_DATE")
    elif policy_info["coverage_active"] is None and not exclusion_established:
        # Missing effective dates block automatic collision coverage checks.
        if policy_info["effective_from"] is None or policy_info["effective_to"] is None:
            if "policy_effective_dates" not in missing_fields:
                missing_fields.append("policy_effective_dates")

    if not exclusion_established and incident_type == "collision" and policy_info["deductible_minor"] is None:
        if "policy_deductible" not in missing_fields:
            missing_fields.append("policy_deductible")

    # Missing collision confirmation for mechanical failure with missing collision evidence.
    if incident_type == "mechanical_failure" and collision["has_collision"] is None and not collision["collision_conflict"]:
        missing_fields.append("collision_involvement_confirmation")
        consistency_issues.append(
            "Mechanical failure reported without explicit confirmation on whether a collision occurred."
        )
        reason_codes.append("MISSING_COLLISION_CONFIRMATION")

    # Image ambiguity check (e.g., CLM-SYN-002 front bumper SVG showing no notable damage).
    if incident_type == "collision" and parsed["damage_severities"]:
        has_positive_damage = any(
            (
                e["attrs"].get("damage_detected") is True
                or str(e["attrs"].get("severity") or "").lower() in {"minor", "moderate", "severe"}
            )
            for e in parsed["damage_severities"]
        )
        if not has_positive_damage:
            consistency_issues.append(
                "Supplied damage image shows no notable damage for the declared collision."
            )
            reason_codes.append("AMBIGUOUS_DAMAGE_EVIDENCE")

    if missing_fields and "MISSING_EVIDENCE" not in reason_codes:
        reason_codes.append("MISSING_EVIDENCE")
    if unusable_ids and "UNUSABLE_ATTACHMENT" not in reason_codes:
        reason_codes.append("UNUSABLE_ATTACHMENT")
    if exclusion_established and "EXCLUSION_FACT_VERIFIED" not in reason_codes:
        reason_codes.append("EXCLUSION_FACT_VERIFIED")

    # Fraud score = bounded sum of distinct decision-relevant signals.
    signals: list[FraudSignalDetail] = discrepancy["signals"]
    fraud_score = min(
        1.0,
        round(sum(s.contribution for s in signals if s.decision_relevant), 4),
    )

    has_inconsistent = bool(
        not provenance_valid
        or collision["collision_conflict"]
        or policy_info["coverage_active"] is False
        or any(s.decision_relevant and s.contribution > 0.0 for s in signals)
    )
    has_ambiguous = bool(
        missing_fields
        or unusable_ids
        or discrepancy["multiple_conflicting_estimates"]
        or "CURRENCY_MISMATCH" in reason_codes
        or "TAX_BASIS_MISMATCH" in reason_codes
        or "AMBIGUOUS_DAMAGE_EVIDENCE" in reason_codes
        or "AMBIGUOUS_INCIDENT_DATE" in reason_codes
    )

    if has_inconsistent:
        consistency_status: Literal["consistent", "ambiguous", "inconsistent"] = "inconsistent"
    elif has_ambiguous:
        consistency_status = "ambiguous"
    else:
        consistency_status = "consistent"

    # Risk band & assessability.
    if fraud_score >= _FRAUD_REVIEW_THRESHOLD:
        risk_band: Literal["low", "medium", "high", "unknown"] = "high"
        risk_assessable = True
    elif missing_fields or unusable_ids or discrepancy["multiple_conflicting_estimates"]:
        risk_band = "unknown"
        risk_assessable = False
    elif fraud_score > 0.0 or consistency_status == "inconsistent":
        risk_band = "medium"
        risk_assessable = True
    else:
        risk_band = "low"
        risk_assessable = True

    # Applicable clause IDs (citable clauses from retrieval or store, excluding negated C-02 on collision).
    applicable_clauses: list[str] = []
    for vc in verified_clauses:
        if isinstance(vc, VerifiedClause):
            cid = vc.clause.clause_id
            is_app = vc.applicable
        else:
            cid = vc["clause_id"]
            is_app = vc["applicable"]
        if is_app and cid and cid not in applicable_clauses:
            applicable_clauses.append(cid)

    # Decisive evidence confidence (minimum across decisive active evidence; 0.0 if required items missing).
    decisive_confs: list[float] = []
    cited_ev_ids: list[str] = []
    for key in ("incident_dates", "incident_types", "policy_coverages", "policy_effective_dates"):
        for e in parsed[key]:
            decisive_confs.append(e["confidence"])
            if e["evidence_id"] not in cited_ev_ids:
                cited_ev_ids.append(e["evidence_id"])
    if not exclusion_established:
        for e in discrepancy["usable_estimates"]:
            decisive_confs.append(e["confidence"])
            if e["evidence_id"] not in cited_ev_ids:
                cited_ev_ids.append(e["evidence_id"])
        for e in parsed["policy_deductibles"]:
            decisive_confs.append(e["confidence"])
            if e["evidence_id"] not in cited_ev_ids:
                cited_ev_ids.append(e["evidence_id"])
        for e in parsed["damage_severities"]:
            if e["evidence_id"] not in cited_ev_ids:
                cited_ev_ids.append(e["evidence_id"])
    for sig in signals:
        for op_id in sig.operand_evidence_ids:
            if op_id not in cited_ev_ids:
                cited_ev_ids.append(op_id)
    for e in parsed["contract_clauses"]:
        if e["evidence_id"] not in cited_ev_ids:
            cited_ev_ids.append(e["evidence_id"])

    if missing_fields or unusable_ids or not provenance_valid or not decisive_confs:
        confidence = 0.0
    else:
        confidence = round(min(decisive_confs), 4)

    # Build strictly schema-compliant EvidenceStore dict (no unapproved top-level keys).
    formatted_signals = [
        f"[{sig.rule_name} +{sig.contribution:.2f}] {sig.explanation} "
        f"(operands: {', '.join(sig.operand_evidence_ids)})"
        for sig in signals
        if sig.decision_relevant
    ]
    updated_store: dict[str, Any] = {
        "claim_id": claim_id,
        "domain": evidence_store.get("domain", "auto"),
        "evidences": copy.deepcopy(list(evidence_store.get("evidences") or [])),
        "fraud": {
            "score": fraud_score,
            "signals": formatted_signals,
        },
        "consistency": {
            "status": consistency_status,
            "issues": list(dict.fromkeys(consistency_issues)),
        },
    }

    assessment = CheckAssessment(
        claim_id=claim_id,
        snapshot_revision=snapshot_revision,
        provenance_valid=provenance_valid,
        provenance_errors=tuple(provenance_errors),
        missing_fields=tuple(dict.fromkeys(missing_fields)),
        unusable_evidence_ids=tuple(dict.fromkeys(unusable_ids)),
        document_requests=tuple(requests),
        consistency_status=consistency_status,
        consistency_issues=tuple(dict.fromkeys(consistency_issues)),
        fraud_score=fraud_score,
        risk_band=risk_band,
        risk_assessable=risk_assessable,
        fraud_signals=tuple(signals),
        exclusion_established=exclusion_established,
        coverage_active=policy_info["coverage_active"],
        coverage_type_covered=policy_info["coverage_type_covered"],
        verified_repair_amount_minor=(
            None if "CURRENCY_MISMATCH" in reason_codes else discrepancy["verified_repair_amount_minor"]
        ),
        deductible_minor=policy_info["deductible_minor"],
        currency=discrepancy["currency"],
        confidence=confidence,
        applicable_clause_ids=tuple(applicable_clauses),
        cited_evidence_ids=tuple(cited_ev_ids),
        reason_codes=tuple(dict.fromkeys(reason_codes)),
    )
    return updated_store, assessment
