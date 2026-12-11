"""Generate the VeriClaim PDF submission report."""

from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak


ROOT = Path(__file__).resolve().parents[1]
EVALUATION = ROOT / "results" / "evaluation.json"
OUTPUT = ROOT / "report.pdf"


def bullets(text_items: list[str]) -> list[Paragraph]:
    return [Paragraph(f"- {item}", getSampleStyleSheet()["BodyText"])
            for item in text_items]


def build() -> None:
    data = json.loads(EVALUATION.read_text(encoding="utf-8"))
    doc = SimpleDocTemplate(
        str(OUTPUT),
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="VeriClaim HackShield Submission Report",
        author="HackShield-Team-Rocket",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="TitleCenter", parent=styles["Title"], alignment=TA_CENTER))
    styles.add(ParagraphStyle(name="Small", parent=styles["BodyText"], fontSize=8.5, leading=11))

    story: list[object] = [
        Paragraph("VeriClaim HackShield Submission Report", styles["TitleCenter"]),
        Spacer(1, 4 * mm),
        Paragraph("HackShield-Team-Rocket", styles["Heading2"]),
        Spacer(1, 3 * mm),
    ]

    team = [
        ["Team name", "HackShield-Team-Rocket"],
        ["Hamza Laaz", "laazhamza502@gmail.com"],
        ["Walid Abbad", "abbad.walid123@gmail.com"],
    ]
    team_table = Table([["Group member", "Email"]] + team, colWidths=[55 * mm, 105 * mm])
    team_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183153")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story += [team_table, Spacer(1, 5 * mm)]

    sections = [
        ("1. Project description", "VeriClaim is a local traceable motor-insurance claims prototype. It validates synthetic intake, extracts evidence, retrieves policy clauses, runs deterministic consistency and fraud checks, routes the claim, calculates an applicable deductible payout, and drafts cited correspondence. The local browser desk supports callbacks, source inspection, request history and document uploads."),
        ("2. Implemented architecture and workflow", "Synthetic JSON claim and policy files enter typed intake adapters. Source-specific evidence is written to an EvidenceStore. SQLite FTS5/BM25 retrieves and verifies contract clauses. Completeness, provenance and discrepancy checks feed a priority-based blind arbiter. The arbiter produces a decision, route, risk, confidence, evidence IDs and a letter draft. The claims desk exposes the same local implementation through an HTTP interface."),
        ("3. Datasets and sources", "Used starter synthetic claims, policies, the shared synthetic contract, public labels, sample SVG/TXT files and the synthetic callback estimate. VehiDE is documented as optional but was not downloaded or used in the verified public-case run. No real personal claim data was included."),
        ("4. Models, algorithms and technologies", "Python 3.10+, dataclasses, JSON Schema, SQLite FTS5/BM25, reviewed French/English vocabulary expansion, deterministic fraud rules, a pure blind arbiter, a standard-library HTTP desk and HTML/CSS/JavaScript. No external LLM or billed API is used in the default workflow. Dictation is optional and excluded from public-case metrics."),
        ("5. Modifications from the starter project", "Added an executable CLI, public-claim evidence adapters, blind routing, deductible payout, cited letters, public/degraded tests, JSON results, the Walid desk UI and callback state, optional dictation isolation, submission documentation and the report generator."),
        ("6. Experimental protocol", "Each public claim was loaded from its fixture, converted to an EvidenceStore, matched to its exact policy and contract version, checked, retrieved and decided. The output route was compared with the supplied public label. Invalid citations were checked against active evidence IDs. The 25-test suite was run in the project virtual environment."),
        ("7. Test cases", "CLM-SYN-001: covered and automatic, EUR 1,550. CLM-SYN-002: human review for missing repair evidence. CLM-SYN-003: fraud review for amount and date conflicts. CLM-SYN-004: automatic exclusion under C-02. Additional tests cover clause parsing, ranking, negation, version isolation, missing evidence and invalid citations."),
        ("8. Results and metrics", f"Public cases: {data['sample_count']}. Public route accuracy: {data['routing_accuracy']:.0%}. Automatic: {data['route_counts']['automatic']}; human review: {data['route_counts']['human_review']}; fraud review: {data['route_counts']['fraud_review']}. Invalid accepted citations: {data['invalid_citation_count']}. Mean processing time: {data['mean_latency_ms']:.3f} ms. P95 processing time: {data['p95_latency_ms']:.3f} ms. Default billed API cost: EUR 0."),
        ("9. Correct predictions and errors", "Correct: CLM-SYN-001 returned EUR 1,550 after the EUR 300 deductible. Missing evidence: CLM-SYN-002 remained under human review. Conflict: CLM-SYN-003 was sent to fraud review without asserting certainty. Exclusion: CLM-SYN-004 was declined under C-02. No false positive was observed in the four public smoke cases."),
        ("10. Fraud, decision and review performance", "Observed public fraud-review routing was 1/1 and observed human-review routing was 1/1. Automatic-decision precision was 2/2 among public automatic routes. Human-review rate was 25% of the four public cases. Binary fraud precision, recall, F1 and false-positive rate are undefined with only four visible labels and without a held-out binary label set."),
        ("11. Processing cost and limitations", "Timing is process-local and excludes machine boot, dependency installation and model download. The public cases are visible development fixtures, not a representative hidden set. OCR, live complete persistence, blind replay in every callback and production LLM integration are incomplete. Synthetic SVG/TXT evidence is not authenticated damage evidence."),
        ("12. Challenges and future improvements", "Challenges included dependency setup, mixed branch integration, source provenance, and preserving the evidence boundary. Future work: held-out variants, real fraud confusion matrix, extraction exact-match metrics, OCR, blind-arbiter replay tests, reviewer overrides, multi-run latency measurements and optional strictly validated LLM wording."),
        ("13. Security and confidentiality", "No passwords or API keys are committed. `.env`, virtual environments, runtime databases and generated package metadata are ignored or excluded. The synthetic desk listens on 127.0.0.1 by default. No real customer data or unauthorized dataset was committed."),
    ]

    for heading, body in sections:
        story.append(Paragraph(heading, styles["Heading2"]))
        story.append(Spacer(1, 1.5 * mm))
        story.append(Paragraph(body, styles["Small"]))
        story.append(Spacer(1, 2 * mm))

    story += [
        PageBreak(),
        Paragraph("Test evidence summary", styles["Heading1"]),
        Spacer(1, 3 * mm),
    ]

    result_rows = [["Claim", "Decision", "Route", "Risk", "Confidence", "Payout EUR"]]
    for record in data["records"]:
        result_rows.append([
            record["claim_id"], record["decision"], record["route"],
            record["fraud_risk"], str(record["confidence"]),
            str(record["eligible_amount_eur"]) if record["eligible_amount_eur"] is not None else "-",
        ])
    result_table = Table(result_rows, repeatRows=1, colWidths=[26 * mm, 25 * mm, 30 * mm, 27 * mm, 23 * mm, 25 * mm])
    result_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183153")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [
        result_table,
        Spacer(1, 5 * mm),
        Paragraph("Command used for tests", styles["Heading2"]),
        Paragraph("PYTHONPATH=src python3 -m unittest discover -s tests -v", styles["Code"]),
        Paragraph("Result: 25 tests passed.", styles["BodyText"]),
        Spacer(1, 2 * mm),
        Paragraph("Command used for evaluation", styles["Heading2"]),
        Paragraph("PYTHONPATH=src python3 -m vericlaim.cli evaluate", styles["Code"]),
        Spacer(1, 4 * mm),
        Paragraph("Submission note", styles["Heading2"]),
        Paragraph("Group member names and emails should be verified against the official challenge registration before delivery.", styles["Small"]),
    ]

    doc.build(story)
    print(OUTPUT)


if __name__ == "__main__":
    build()
