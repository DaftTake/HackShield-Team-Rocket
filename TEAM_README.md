# VeriClaim team README

**Walid owns the path from a claim and a conversation to verified facts. His peer owns the path from those facts to a cited decision.** Both halves meet at the EvidenceStore. This follows the Person A / Person B split in the roadmap and gives the two coding assistants separate files and an early integration test. [Implementation roadmap](ROADMAP.md)

## Who builds what

| | Walid · Person A · stronger AI model | Peer · Person B · Antigravity |
|---|---|---|
| First task | Read case 001 from disk, join its policy, and extract the incident, repair amount, estimate date, repair zone and deductible with source locations. | Use an agreed example of 001 evidence to retrieve C-01 and C-05, apply the deductible and return a cited EUR 1,550 approval. |
| Core features | Form and policy adapters, TXT/PDF extraction, intake validation, worker scheduling, evidence storage and revisions, missing-document tracking, CLI and handler screen. | Contract indexing and BM25 retrieval, clause applicability, consistency and fraud checks, decision routing, citation validation, review reasons and client letter drafts. |
| Call experience | Record or replay a turn, transcribe it, preserve corrections, show a sourced question, and save the handoff for the next call. Use the stronger model to debug ambiguous speech and cross-worker integration. | Produce a structured issue with the conflicting facts, relevant clause and evidence IDs. Supply the question or letter template the handler screen displays. |
| Files to own under `src/vericlaim/` | `intake.py`, `workers/`, `models.py`, `orchestrator.py`, `store.py`, `cli.py`, `ui.py`. Own package setup and the launch instructions. | `retrieval.py`, `checks.py`, `validation.py`, `decision.py`, `correspondence.py`, `evaluate.py`. Own the decision schema, evaluation report and example decision. |
| Tests to own | Input adapters, missing and unreadable files, speech corrections, duplicate events, and the two-call demo. | Four official routes, clause retrieval, blind arbiter replay, invalid citations, letters and held-out evaluation. |

The module paths above are planned. Each assistant should check what already exists on its branch before creating files. Walid drives the final integration. His peer verifies the results from a fresh checkout.

## What to agree on before coding separately

1. Start from the [generated CLM-SYN-001 handoff](tests/fixtures/CLM-SYN-001.intake.json). Reproduce it with `make run ARGS="--claim CLM-SYN-001 --handoff"`. Open the supplied EvidenceStore schema and sample evidence together. The sample file illustrates the format for **CLM-DEMO-001**. The integration fixture for **CLM-SYN-001** uses its own claim, policy and attachments. [Schema](contracts/evidence-store.schema.json) · [Format example](data/sample-claim/expected-evidence-store.json) · [Synthetic case pack](data/synthetic-dataset/README.md)
2. Agree on field names, currency representation, source references, and how an unknown value is encoded. Walid owns the shared Python types. Propose any interface change with one input/output example so the other person can update their side.
3. Walid hands over a claim-scoped snapshot with sourced facts and document status. His peer's retrieval and checks add verified clause evidence, risk signals and consistency findings. The final arbiter consumes the validated snapshot alone. Its return value includes decision, route, risk, confidence, citations, explanation and eligible amount when applicable. Walid's UI renders that result. [Architecture](ARCHITECTURE.en.md) · [Expected output](RESULTS_EXPECTATIONS.md)

## Integration checkpoints

| When | What both of you should be able to run or show |
|---|---|
| First merge | Run 001 from the original files. Follow EUR 1,850 in the estimate and EUR 300 in the policy to the EUR 1,550 eligible amount, with C-01 and C-05. Both sides use the same snapshot format. |
| Before polishing the UI | Run all four public cases. Show automatic approval for 001, human review for missing evidence in 002, fraud review for documented contradictions in 003, and low-risk exclusion for 004. Remove an attachment and verify that the app explains what is missing. |
| Before presenting | Replay two contacts on 002 with an estimate arriving between them. Verify that the handler sees the new evidence and the old request closes after validation. Publish measured results, check the draft letter against its evidence, and rehearse the 5–8 minute demo. |

Use the public expected results only in evaluation. Keep a few synthetic variants aside until the rules are frozen. Start both development branches from the same team commit containing this README and the roadmap. Check the shared fixture into that common base as soon as you agree on it. [Judging protocol](EVALUATOR_GUIDE.md) · [Submission checklist](SUBMISSION.md) · [Branch guidance](COLLABORATION.md)

## First prompt for each coding assistant

**Walid**

> Read TEAM_README.md, ROADMAP.md and the EvidenceStore schema. I own Person A. Start with the CLM-SYN-001 intake and extraction path. Produce source-linked claim and policy facts plus the repair estimate facts that Person B needs. Verify them against the original files. My first milestone is a reproducible snapshot I can hand to my peer. Then add missing-document handling and the call workflow.

**Peer using Antigravity**

> Read TEAM_README.md, ROADMAP.md sections 5–7, EVALUATOR_GUIDE.md and RESULTS_EXPECTATIONS.md. I own Person B. Start from the agreed CLM-SYN-001 snapshot. Retrieve passages from the supplied contract, verify that they apply, and produce a cited EUR 1,550 decision. Test that a fabricated or irrelevant citation blocks the output. If the shared fixture is pending, work on contract retrieval against the five supplied clauses first. Then implement the other three official routes and their tests.
