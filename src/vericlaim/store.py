"""Track repair-estimate requests across contacts on a synthetic claim."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .attachments import Upload, receive_estimate
from .calls import (CallAction, active_call, apply_action, next_question,
                    prepare_calls,
                    statement_facts, timeline)
from .intake import IntakeSnapshot, snapshot
from .intake_contract import handoff


def update_request(
    db: sqlite3.Connection, claim: IntakeSnapshot, mark_requested: bool,
) -> list[dict[str, object]]:
    """Append a transition when the estimate request or its reason changes."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS estimate_events (
            id INTEGER PRIMARY KEY,
            claim_id TEXT NOT NULL,
            status TEXT NOT NULL,
            reason TEXT NOT NULL,
            source_ref TEXT NOT NULL,
            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    rows = db.execute("""
        SELECT status, reason, source_ref, recorded_at
        FROM estimate_events WHERE claim_id = ? ORDER BY id
    """, (claim["claim_id"],)).fetchall()
    history = [dict(row) for row in rows]
    previous = history[-1] if history else {}
    facts = {item["evidence_id"]: item for item in claim["evidences"]}
    incident = facts.get("ev-incident-type")
    if incident is None:
        if mark_requested:
            raise ValueError("Confirm incident type before requesting a quote")
        return history
    collision = incident["attributes"]["value"] == "collision"
    total = facts.get("ev-estimate-total-minor")
    if collision and (total is None or claim["estimate_issues"]):
        status = "needed"
        if mark_requested or previous.get("status") == "requested":
            status = "requested"
        reason = "; ".join(claim["estimate_issues"])
        source = facts["ev-attachment-inventory"]["source_ref"]
    elif mark_requested:
        raise ValueError("This claim has no outstanding estimate request")
    elif not history:
        return []
    elif collision and total is not None:
        status = "verified"
        reason = "Required estimate fields were extracted"
        source = total["source_ref"]
    else:
        status = "withdrawn"
        reason = "Collision estimate request no longer applies"
        source = facts["ev-incident-type"]["source_ref"]

    entry = {"status": status, "reason": reason, "source_ref": source}
    if any(previous.get(key) != value for key, value in entry.items()):
        db.execute("""
            INSERT INTO estimate_events (claim_id, status, reason, source_ref)
            VALUES (?, ?, ?, ?)
        """, (claim["claim_id"], status, reason, source))
        timestamp = db.execute("SELECT recorded_at FROM estimate_events "
                               "WHERE id = last_insert_rowid()").fetchone()
        history.append({**entry, "recorded_at": timestamp["recorded_at"]})
    return history


def callback_snapshot(
    root: Path, claim_id: str, database: Path, mark_requested: bool = False,
    action: CallAction | None = None, upload: Upload | None = None,
) -> dict[str, object]:
    """Serialize intake updates and return this claim's request history."""
    with closing(sqlite3.connect(database)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        claim = snapshot(root, claim_id)
        receive_estimate(db, claim, upload)
        history = update_request(db, claim, mark_requested)
        prepare_calls(db)
        events = timeline(db, claim_id)
        if action is not None:
            apply_action(db, claim_id, events, action)
            events = timeline(db, claim_id)
        claim["evidences"].extend(statement_facts(events))
        checked = handoff(claim)
        db.execute("""
            CREATE TABLE IF NOT EXISTS intake_revisions (
                claim_id TEXT NOT NULL, hash TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (claim_id, hash)
            )
        """)
        db.execute("INSERT OR IGNORE INTO intake_revisions VALUES (?, ?, ?)",
                   (claim_id, checked["snapshot_hash"], json.dumps(checked)))
    return {**checked, "estimate_request_history": history,
            "call_history": events, "active_call": active_call(events),
            "suggestion": next_question(claim["evidences"], history,
                                        claim["estimate_issues"])}


def read_revision(
    database: Path, claim_id: str, digest: str,
) -> dict[str, object]:
    """Replay and validate a previously saved handoff without raw files."""
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        row = db.execute("SELECT payload FROM intake_revisions "
                         "WHERE claim_id = ? AND hash = ?",
                         (claim_id, digest)).fetchone()
    if row is None:
        raise ValueError("No matching saved revision for this claim")
    payload = json.loads(row[0])
    if not isinstance(payload, dict):
        raise ValueError("Invalid saved revision")
    checked = handoff(payload)
    if checked["snapshot_hash"] != digest or checked["claim_id"] != claim_id:
        raise ValueError("Saved revision fingerprint mismatch")
    return checked
