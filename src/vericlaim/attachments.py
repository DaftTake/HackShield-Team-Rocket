"""Accept a callback estimate when the claim has no estimate on file."""

import hashlib
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict

from .intake import Evidence, IntakeSnapshot, extract_estimate


class Upload(TypedDict):
    """Carry one small document supplied by the handler."""

    name: str
    content: bytes


def receive_estimate(db: sqlite3.Connection, claim: IntakeSnapshot,
                     upload: Upload | None) -> None:
    """Verify a new attachment and restore accepted evidence on callbacks."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS received_estimates (
            claim_id TEXT PRIMARY KEY, name TEXT NOT NULL,
            digest TEXT NOT NULL, content BLOB NOT NULL, facts TEXT NOT NULL
        )
    """)
    key = claim["claim_id"]
    row = db.execute("SELECT name, digest, facts FROM received_estimates "
                     "WHERE claim_id = ?", (key,)).fetchone()
    incoming = claim["estimate_issues"] == ["No supported text estimate"]
    if upload is not None:
        name = Path(upload["name"]).name
        suffix = Path(name).suffix.lower()
        content = upload["content"]
        if suffix not in {".txt", ".pdf"} or not 0 < len(content) <= 2**21:
            raise ValueError("Choose a TXT or PDF estimate up to 2 MiB")
        digest = hashlib.sha256(content).hexdigest()
        if row is not None and digest != row["digest"]:
            raise ValueError("Clarify the existing estimate revision")
        if not incoming:
            raise ValueError("Review the estimate already in the claim file")
        if row is None:
            ref = f"received/{key}/{digest}/{name}"
            with TemporaryDirectory() as temp:
                path = Path(temp) / ("estimate" + suffix)
                path.write_bytes(content)
                extracted = extract_estimate(path, ref)
                if extracted.issues:
                    raise ValueError("; ".join(extracted.issues))
                facts = extracted.facts
            db.execute("INSERT INTO received_estimates VALUES(?, ?, ?, ?, ?)",
                       (key, name, digest, content, json.dumps(facts)))
            row = {"name": name, "facts": json.dumps(facts)}
    if row is None:
        return
    if not incoming:
        issue = "Check batch and callback estimates before selecting a version"
        claim["estimate_issues"].append(issue)
        claim["intake_issues"].append(issue)
        claim["consistency"]["issues"] = [*claim["intake_issues"],
                                          "Assessment pending"]
        return
    stored: list[Evidence] = json.loads(row["facts"])
    claim["evidences"].extend(stored)
    claim["intake_issues"].remove("No supported text estimate")
    claim["estimate_issues"].clear()
    claim["consistency"]["issues"] = [*claim["intake_issues"],
                                      "Assessment pending"]
