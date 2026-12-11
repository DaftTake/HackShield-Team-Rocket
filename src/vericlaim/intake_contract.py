"""Validate intake evidence before handing it to the decision worker."""

import hashlib
import json
import math
import sysconfig
from functools import lru_cache
from pathlib import Path
from typing import Mapping

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None


@lru_cache(maxsize=1)
def validator() -> object:
    """Load the canonical EvidenceStore schema from the checkout or wheel."""
    filename = "evidence-store.schema.json"
    source = Path(__file__).resolve().parents[2] / "contracts" / filename
    if not source.is_file():
        prefix = Path(sysconfig.get_path("data"))
        source = prefix / "share/vericlaim" / filename
    with source.open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    if Draft202012Validator is None:
        return schema
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_intake(snapshot: Mapping[str, object]) -> None:
    """Check schema, unique IDs, source references and finite confidence."""
    schema_validator = validator()
    if Draft202012Validator is None:
        if not isinstance(snapshot, dict):
            raise ValueError("Expected an EvidenceStore object")
        for required in (
            "claim_id",
            "domain",
            "evidences",
            "fraud",
            "consistency",
        ):
            if required not in snapshot:
                raise ValueError(
                    f"EvidenceStore missing required field: {required}"
                )
        if snapshot.get("domain") != "auto":
            raise ValueError("EvidenceStore domain must be 'auto'")
    else:
        error = next(schema_validator.iter_errors(snapshot), None)
        if error is not None:
            path = "/".join(str(part) for part in error.absolute_path)
            raise ValueError(f"EvidenceStore /{path}: {error.message}")
    items = snapshot["evidences"]
    if not isinstance(items, list):
        raise ValueError("Expected an evidence list")
    seen: set[str] = set()
    for item in items:
        key = item["evidence_id"]
        if key in seen:
            raise ValueError(f"Duplicate evidence ID: {key}")
        seen.add(key)
        ref = item.get("source_ref")
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(f"Missing source reference for {key}")
        if not math.isfinite(item["confidence"]):
            raise ValueError(f"Invalid confidence for {key}")


def handoff(snapshot: Mapping[str, object]) -> dict[str, object]:
    """Export intake fields with a stable revision fingerprint."""
    keys = ("claim_id", "domain", "evidences", "stage", "intake_issues",
            "estimate_issues", "fraud", "consistency")
    validate_intake(snapshot)
    result = {key: snapshot[key] for key in keys}
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False)
    result["snapshot_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return result
