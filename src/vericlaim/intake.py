"""Build source-linked evidence from the supplied synthetic claim layouts."""

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Callable, TypedDict

from .intake_contract import validate_intake
from .pdf import read_pages


class IntakeError(ValueError):
    """Indicate that a source cannot support the requested extraction."""


class Evidence(TypedDict):
    """Represent one fact at a verifiable location in a source."""

    evidence_id: str
    source_type: str
    source_ref: str
    claim: str
    confidence: float
    attributes: dict[str, object]


class IntakeSnapshot(TypedDict):
    """Carry extracted evidence and intake issues to downstream workers."""

    claim_id: str
    domain: str
    evidences: list[Evidence]
    stage: str
    intake_issues: list[str]
    estimate_issues: list[str]
    fraud: dict[str, object]
    consistency: dict[str, object]


def record(value: object) -> dict[str, object]:
    """Require a JSON object and return its named fields."""
    if not isinstance(value, dict):
        raise IntakeError("Expected a JSON object")
    return dict(value)


def find_row(
    path: Path, field: str, key: str,
) -> tuple[int, dict[str, object]] | None:
    """Read a JSON array, rejecting ambiguous identifiers."""
    with path.open(encoding="utf-8") as source:
        rows: object = json.load(source)
    if not isinstance(rows, list):
        raise IntakeError(f"{path.name} must contain an array")
    matches = [(i, row) for i, item in enumerate(rows)
               if (row := record(item)).get(field) == key]
    if len(matches) > 1:
        raise IntakeError(f"Duplicate {field}={key} in {path.name}")
    return matches[0] if matches else None


def string(value: object) -> str:
    """Return a nonempty text field after trimming whitespace."""
    if not isinstance(value, str) or not value.strip():
        raise IntakeError(f"Expected nonempty text, found {value!r}")
    return value.strip()


def iso_date(value: object) -> str:
    """Check and normalize a source date."""
    return date.fromisoformat(string(value)).isoformat()


def strings(value: object) -> list[str]:
    """Read a list of nonempty string entries."""
    if not isinstance(value, list):
        raise IntakeError("Expected a list of strings")
    return [string(item) for item in value]


def money(value: object) -> int:
    """Convert an unambiguous nonnegative EUR value to integer cents."""
    raw = str(value)
    if not re.fullmatch(r"[0-9]{1,12}([.,][0-9]{1,2})?", raw):
        raise IntakeError(f"Invalid EUR amount: {raw!r}")
    return int(Decimal(raw.replace(",", ".")) * 100)


def fact(field: str, value: object, kind: str, ref: str) -> Evidence:
    """Build one typed evidence item with its source location."""
    attrs: dict[str, object] = {"field": field, "value": value}
    if field.endswith("_minor"):
        attrs["currency"] = "EUR"
    return Evidence(evidence_id="ev-" + field.replace("_", "-"),
                    source_type=kind, source_ref=ref,
                    claim=f"{field}: {value}", confidence=1.0,
                    attributes=attrs)


@dataclass
class EstimateExtraction:
    """Expose supported facts alongside fields requiring clarification."""

    facts: list[Evidence]
    issues: list[str]


def extract_estimate(path: Path, ref: str) -> EstimateExtraction:
    """Extract labeled facts with TXT line or PDF page and line references."""
    is_pdf = path.suffix.lower() == ".pdf"
    if is_pdf:
        pages = read_pages(path)
    else:
        pages = [path.read_text(encoding="utf-8")]
    lines: list[tuple[str, str]] = []
    for page_no, page in enumerate(pages, 1):
        prefix = f"page={page_no}&" if is_pdf else ""
        for line_no, line in enumerate(page.splitlines(), 1):
            lines.append((f"{ref}#{prefix}line={line_no}", line))
    fields: list[tuple[str, str, Callable[[object], object]]] = [
        ("Reference", "estimate_reference", string),
        ("Zone", "repair_zone", string),
        ("Date du devis", "estimate_date", iso_date),
        ("Montant total TTC", "estimate_total_minor", money),
    ]
    result = EstimateExtraction([], [])
    for label, field, parse in fields:
        hits = [(location, line) for location, line in lines
                if line.partition(":")[0].strip() == label and ":" in line]
        if len(hits) != 1:
            reason = "Missing" if not hits else "Ambiguous"
            result.issues.append(f"{reason} {label} in {ref}")
            continue
        location, quote = hits[0]
        raw = quote.partition(":")[2].strip()
        try:
            if field == "estimate_total_minor":
                if not raw.endswith(" EUR"):
                    raise IntakeError("Expected a total in EUR")
                raw = raw.removesuffix(" EUR")
            value = parse(raw)
        except ValueError as exc:
            result.issues.append(f"Invalid {label} at {location}: {exc}")
            continue
        item = fact(field, value, "pdf", location)
        mime = "application/pdf" if is_pdf else "text/plain"
        item["attributes"].update(mime_type=mime, quote=quote)
        result.facts.append(item)
    return result


@dataclass(frozen=True)
class ClaimSources:
    """Keep form and policy records paired with their exact source pointers."""

    claim: dict[str, object]
    policy: dict[str, object]
    folder: Path
    form: str
    policy_ref: str
    embedded: bool


def load_sources(root: Path, claim_id: str) -> ClaimSources:
    """Resolve an exact claim ID across the supported starter layouts."""
    batch = root / "synthetic-dataset"
    batch_file = batch / "claims.json"
    row = (find_row(batch_file, "claim_id", claim_id)
           if batch_file.is_file() else None)
    sample = root / "claim.json"
    if not sample.is_file():
        sample = root / "sample-claim" / "claim.json"
    if sample.is_file():
        with sample.open(encoding="utf-8") as source:
            form = record(json.load(source))
        if form.get("claim_id") == claim_id:
            if row is not None:
                raise IntakeError(f"Ambiguous claim ID: {claim_id}")
            if form.get("domain") != "auto":
                raise IntakeError("Expected an auto claim")
            ref = sample.relative_to(root).as_posix() + "#"
            return ClaimSources(form, record(form.get("policy")),
                                sample.parent, ref, ref + "/policy", True)
    if row is None:
        raise IntakeError(f"Unknown claim ID: {claim_id}")
    i, claim = row
    key = string(claim.get("policy_id"))
    policy_row = find_row(batch / "policies.json", "policy_id", key)
    if policy_row is None:
        raise IntakeError(f"Unknown policy ID: {key}")
    j, policy = policy_row
    return ClaimSources(claim, policy, batch,
                        f"synthetic-dataset/claims.json#/{i}",
                        f"synthetic-dataset/policies.json#/{j}", False)


def snapshot(root: Path, claim_id: str) -> IntakeSnapshot:
    """Build evidence from either form layout, recording missing fields."""
    root = root.resolve()
    sources = load_sources(root, claim_id)
    claim, policy = sources.claim, sources.policy
    form, pol = sources.form, sources.policy_ref
    incident = record(claim.get("incident"))
    amount_record = incident if sources.embedded else claim
    amount_ref = form + ("/incident" if sources.embedded else "")
    coverage = policy.get("coverage")
    cover_list = ([string(coverage)] if isinstance(coverage, str)
                  else strings(coverage))
    policy_id = string(policy.get("policy_id"))
    facts = [
        fact("policy_id", policy_id, "form",
             (pol if sources.embedded else form) + "/policy_id"),
        fact("incident_date", iso_date(incident.get("date")), "form",
             form + "/incident/date"),
        fact("description", string(incident.get("description")), "form",
             form + "/incident/description"),
        fact("declared_minor",
             money(amount_record.get("estimated_amount_eur")), "form",
             amount_ref + "/estimated_amount_eur"),
        fact("coverage", cover_list, "contract",
             pol + "/coverage"),
        fact("deductible_minor", money(policy.get("deductible_eur")),
             "contract", pol + "/deductible_eur"),
    ]
    issues: list[str] = []
    if incident.get("type") is None:
        issues.append("Confirm incident type")
    else:
        facts.append(fact("incident_type", string(incident["type"]), "form",
                          form + "/incident/type"))
    dates: dict[str, str] = {}
    for field in ("effective_from", "effective_to"):
        if policy.get(field) is None:
            issues.append(f"Missing policy {field}")
        else:
            dates[field] = iso_date(policy[field])
            facts.append(fact(field, dates[field], "contract",
                              pol + "/" + field))
    if len(dates) == 2 and dates["effective_from"] > dates["effective_to"]:
        raise IntakeError("Policy validity dates are reversed")
    raw_attachments = claim.get("attachments", [])
    if sources.embedded:
        if not isinstance(raw_attachments, list):
            raise IntakeError("Expected attachment records")
        attachments = [string(record(item).get("path"))
                       for item in raw_attachments]
    else:
        attachments = strings(raw_attachments)
    facts.append(fact("attachment_inventory", attachments, "form",
                      form + "/attachments"))
    estimates = [p for p in attachments
                 if Path(p).suffix.lower() in {".txt", ".pdf"}]
    estimate_issues: list[str] = []
    if len(estimates) == 1:
        try:
            path = (sources.folder / estimates[0]).resolve()
            ref = path.relative_to(root).as_posix()
            extracted = extract_estimate(path, ref)
            facts.extend(extracted.facts)
            estimate_issues.extend(extracted.issues)
        except (OSError, ValueError, RuntimeError) as exc:
            estimate_issues.append(
                f"Unusable estimate ({estimates[0]}): {exc}")
    else:
        estimate_issues.append("No supported text estimate" if not estimates
                               else "Multiple estimates require clarification")
    issues.extend(estimate_issues)
    result: IntakeSnapshot = {
        "claim_id": claim_id, "domain": "auto", "evidences": facts,
        "stage": "intake", "intake_issues": issues,
        "estimate_issues": estimate_issues,
        "fraud": {"score": 0.0, "assessable": False, "signals": []},
        "consistency": {"status": "ambiguous",
                        "issues": [*issues, "Assessment pending"]},
    }
    validate_intake(result)
    return result
