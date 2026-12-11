"""Keep confirmed caller statements, their revisions and callback handoffs."""

import re
import sqlite3
from dataclasses import dataclass
from uuid import UUID

from .intake import Evidence, fact, iso_date, money, string


@dataclass(frozen=True)
class CallAction:
    """Identify one retryable handler action and its intended call."""

    kind: str
    event_id: str
    call_id: str
    text: str = ""
    origin: str = ""
    replaces: str = ""
    owner: str = ""


def prepare_calls(db: sqlite3.Connection) -> None:
    """Create the append-only handler timeline on first use."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS call_events (
            seq INTEGER PRIMARY KEY, claim_id TEXT NOT NULL,
            event_id TEXT NOT NULL UNIQUE, call_id TEXT NOT NULL,
            kind TEXT NOT NULL, text TEXT NOT NULL, origin TEXT NOT NULL,
            replaces TEXT NOT NULL, owner TEXT NOT NULL,
            recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS call_claim "
               "ON call_events(claim_id, seq)")


def timeline(db: sqlite3.Connection, claim_id: str) -> list[dict[str, str]]:
    """Read one claim's events in their committed order."""
    return [dict(row) for row in db.execute("""
        SELECT event_id, call_id, kind, text, origin, replaces, owner,
               recorded_at FROM call_events WHERE claim_id = ? ORDER BY seq
    """, (claim_id,))]


def active_call(events: list[dict[str, str]]) -> str:
    """Return the current open call ID, or an empty string after handoff."""
    if events and events[-1]["kind"] != "end":
        return events[-1]["call_id"]
    return ""


def apply_action(db: sqlite3.Connection, claim_id: str,
                 events: list[dict[str, str]], action: CallAction) -> None:
    """Validate call ownership, idempotency and correction ancestry."""
    if str(UUID(action.event_id)) != action.event_id:
        raise ValueError("Use a canonical UUID for the event")
    values = (claim_id, action.call_id, action.kind, action.text,
              action.origin, action.replaces, action.owner)
    previous = db.execute("""
        SELECT claim_id, call_id, kind, text, origin, replaces, owner
        FROM call_events WHERE event_id = ?
    """, (action.event_id,)).fetchone()
    if previous is not None:
        if tuple(previous) != values:
            raise ValueError("Event ID already used for another action")
        return
    current = active_call(events)
    if action.kind != "turn" and (action.origin or action.replaces):
        raise ValueError("Only a statement can revise another statement")
    if action.kind != "end" and action.owner:
        raise ValueError("Select an owner when closing the call")
    if action.kind == "start":
        if current or action.call_id != action.event_id:
            raise ValueError("Refresh the claim before starting a call")
    elif not current or current != action.call_id:
        raise ValueError("This call is closed or belongs to another claim")
    elif action.kind == "turn":
        if action.origin not in {"typed", "dictated", "demo"}:
            raise ValueError("Unknown transcript source")
        if action.replaces:
            candidates = {e["event_id"] for e in events
                          if e["call_id"] == current and e["kind"] == "turn"}
            superseded = {e["replaces"] for e in events}
            if action.replaces not in candidates - superseded:
                raise ValueError("Select a current statement from this call")
    elif action.kind == "end":
        if action.owner not in {"Handler", "Client", "Garage"}:
            raise ValueError("Select an owner for the next action")
    else:
        raise ValueError("Unknown call action")
    if action.kind != "start":
        string(action.text)
        if len(action.text) > 4000:
            raise ValueError("Use at most 4000 characters")
    db.execute("""
        INSERT INTO call_events
        (event_id, claim_id, call_id, kind, text, origin, replaces, owner)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (action.event_id, *values))


def reported_value(text: str) -> tuple[str, object] | None:
    """Parse an explicit affirmative amount or ISO date from one utterance."""
    phrase = text.strip().rstrip(".").strip()
    amount = re.fullmatch(
        r"(?:the |my )?(?:repair )?estimate (?:is|was) "
        r"(?:EUR (\d+(?:[.,]\d{1,2})?)|(\d+(?:[.,]\d{1,2})?) (?:EUR|euros))",
        phrase, re.IGNORECASE,
    )
    incident = re.fullmatch(
        r"(?:the |my )?(?:accident|collision) (?:was|happened) on "
        r"(\d{4}-\d{2}-\d{2})", phrase, re.IGNORECASE,
    )
    try:
        if amount:
            return "reported_total_minor", money(amount[1] or amount[2])
        if incident:
            return "reported_incident_date", iso_date(incident[1])
    except ValueError:
        pass
    return None


def statement_facts(events: list[dict[str, str]]) -> list[Evidence]:
    """Expose current confirmed statements, retaining originals in history."""
    superseded = {e["replaces"] for e in events if e["kind"] == "turn"}
    facts: list[Evidence] = []
    for e in events:
        if e["kind"] != "turn" or e["event_id"] in superseded:
            continue
        source_type = "audio" if e["origin"] == "dictated" else "form"
        item = fact("caller_statement", e["text"], source_type,
                    f"call/{e['call_id']}#turn={e['event_id']}")
        item["evidence_id"] = "ev-turn-" + e["event_id"]
        item["claim"] = "Caller stated: " + e["text"]
        item["attributes"].update(speaker="caller", origin=e["origin"],
                                  recorded_at=e["recorded_at"],
                                  replaces=e["replaces"], reported=True)
        facts.append(item)
        parsed = reported_value(e["text"])
        if parsed:
            field, value = parsed
            derived = fact(field, value, source_type, item["source_ref"])
            derived["evidence_id"] += "-" + e["event_id"]
            derived["claim"] = f"Caller reported {field}: {value}"
            derived["attributes"].update(reported=True, speaker="caller",
                                         parent_id=item["evidence_id"])
            facts.append(derived)
    return facts


def next_question(facts: list[Evidence], requests: list[dict[str, object]],
                  issues: list[str]) -> dict[str, object] | None:
    """Offer one intake clarification tied to the current supporting facts."""
    by_id = {e["evidence_id"]: e["attributes"]["value"] for e in facts}
    if "ev-incident-type" not in by_id:
        return {"text": "Can you confirm the incident type?",
                "citations": ["ev-description"]}
    if by_id["ev-incident-type"] != "collision":
        return None
    if issues:
        status = requests[-1]["status"] if requests else "needed"
        if issues == ["No supported text estimate"]:
            text = ("Do you have the sending date or garage reference?"
                    if status == "requested" else
                    "Can you provide a readable repair estimate?")
        else:
            text = "Can you clarify which readable estimate covers this event?"
        return {"text": text, "citations": ["ev-attachment-inventory"]}
    for item in reversed(facts):
        attrs = item["attributes"]
        if attrs.get("field") == "reported_incident_date":
            if attrs["value"] != by_id.get("ev-incident-date"):
                return {"text": "Which incident date should we verify?",
                        "citations": [item["evidence_id"], "ev-incident-date"]}
        if attrs.get("field") == "reported_total_minor":
            if attrs["value"] != by_id.get("ev-estimate-total-minor"):
                return {"text": "Does that amount refer to a newer estimate?",
                        "citations": [item["evidence_id"],
                                      "ev-estimate-total-minor"]}
    declared = by_id.get("ev-declared-minor")
    total = by_id.get("ev-estimate-total-minor")
    if declared != total and isinstance(total, int):
        return {"text": f"The estimate lists EUR {total / 100:,.2f}. "
                        "Is there a revised estimate?",
                "citations": ["ev-declared-minor", "ev-estimate-total-minor"]}
    return None
