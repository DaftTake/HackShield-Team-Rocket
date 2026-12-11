"""Cited templates for client and handler correspondence."""

from __future__ import annotations

from .models import DecisionRecord, LetterDraft


def render_letter(record: DecisionRecord) -> tuple[LetterDraft, LetterDraft]:
    citation_text = ", ".join(record.clause_ids) or "no verified clause"

    if record.decision == "covered":
        subject = f"Claim {record.claim_id}: coverage decision"
        body = (
            f"Your claim {record.claim_id} is covered under {citation_text}. "
            f"The eligible amount is EUR {record.eligible_amount_eur} after the applicable deductible."
        )
    elif record.decision == "not_covered":
        subject = f"Claim {record.claim_id}: coverage decision"
        body = (
            "The reported event is excluded under clause C-02. If a collision contributed to the damage, "
            "please provide that information so the handler can reassess the claim."
        )
    elif record.route == "fraud_review":
        subject = f"Claim {record.claim_id}: review required"
        body = (
            "Material inconsistencies are being reviewed. Please confirm the incident date and which repair estimate "
            "applies. A handler will assess the evidence; this is not an automatic fraud finding."
        )
    else:
        subject = f"Claim {record.claim_id}: additional evidence required"
        body = (
            "Your claim remains open while required evidence is obtained or an ambiguity is clarified. "
            "Please provide the outstanding repair or policy information through the claims handler."
        )

    handler_body = body + "\nHandler evidence: " + ", ".join(record.citations)
    return LetterDraft(record.claim_id, record.snapshot_revision, "client", subject, body), LetterDraft(
        record.claim_id, record.snapshot_revision, "handler", subject, handler_body
    )
