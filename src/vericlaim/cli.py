"""Command-line interface for VeriClaim."""

from __future__ import annotations

import argparse
import json

from vericlaim.evaluate import evaluate_public_cases


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vericlaim")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("evaluate", help="run the four public synthetic claims")
    desk_parser = sub.add_parser("desk", help="start the local web claims desk")
    desk_parser.add_argument("--port", type=int, default=8765)
    run_parser = sub.add_parser("run", help="run one synthetic claim")
    run_parser.add_argument("--claim", required=True, help="public claim ID")
    args = parser.parse_args(argv)

    if args.command == "desk":
        from vericlaim.ui import main as desk_main

        return desk_main(["--port", str(args.port)])

    if args.command == "run":
        from vericlaim.evaluate import run_claim

        record = run_claim(args.claim)
        print(json.dumps({
            "claim_id": record.claim_id,
            "decision": record.decision,
            "route": record.route,
            "fraud_score": record.fraud_score,
            "risk_band": record.risk_band,
            "eligible_amount_eur": record.eligible_amount_eur,
            "citations": list(record.citations),
            "confidence": record.confidence,
            "needs_human_review": record.needs_human_review,
            "explanation": record.explanation,
        }, indent=2, ensure_ascii=False))
        return 0

    if args.command == "evaluate":
        summary = evaluate_public_cases()
        output = {
            "sample_count": summary.sample_count,
            "routing_accuracy": summary.routing_accuracy,
            "route_counts": summary.route_counts,
            "invalid_citation_count": summary.invalid_citation_count,
            "mean_latency_ms": round(summary.mean_latency_ms, 3),
            "p95_latency_ms": round(summary.p95_latency_ms, 3),
            "records": [
                {
                    "claim_id": r.claim_id,
                    "decision": r.decision,
                    "route": r.route,
                    "fraud_risk": r.fraud_risk,
                    "eligible_amount_eur": r.eligible_amount_eur,
                    "citations": list(r.citations),
                    "confidence": r.confidence,
                    "elapsed_ms": round(r.elapsed_ms, 3),
                    "invalid_citations": list(r.invalid_citations),
                }
                for r in summary.records
            ],
        }
        print(json.dumps(output, indent=2, ensure_ascii=False))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
