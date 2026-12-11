# VeriClaim Hackathon Report

## Team

| Field | Details |
|---|---|
| Team name | HackShield-Team-Rocket |
| Group members and emails | Hamza Laaz — laazhamza502@gmail.com; Walid Abbad — abbad.walid123@gmail.com |
| Project repository | Local fork/worktree on branch `Hamza` |
| Report date | 2026-12-11 |

## 1. Project description

VeriClaim is a local prototype for traceable automobile-claim intake and decision support. It combines synthetic claim and policy forms, a repair estimate, evidence from an optional image-style attachment, a contract clause index, deterministic completeness and discrepancy checks, and a blind decision function.

The system produces:

- A structured EvidenceStore snapshot.
- Contract and factual citations.
- An explainable fraud-risk score.
- Covered, excluded, human-review, or fraud-review routes.
- A deductible-adjusted payout where applicable.
- A draft client letter and handler evidence copy.
- A local browser desk for review and callback actions.

## 2. Implemented architecture and workflow

```text
Synthetic JSON claim and policy files
              |
              v
Intake and source adapters
              |
              v
EvidenceStore evidence items
              |
              v
SQLite FTS5/BM25 clause retrieval
              |
              v
Provenance, completeness, consistency and fraud checks
              |
              v
Blind deterministic arbiter
              |
              v
Decision + route + cited explanation + letter
              |
              v
CLI output, JSON results and local web desk
```

The implemented modules include:

- `intake.py`: fixture loading, policy joins and estimate parsing.
- `retrieval.py`: Markdown clause parsing, SQLite FTS5 indexing, BM25 ranking and applicability verification.
- `checks.py`: source validation, missing evidence, policy dates, consistency and fraud signals.
- `decision.py`: priority-based blind decision routing.
- `correspondence.py`: route-specific cited letter templates.
- `evaluate.py`: public-case evaluation and timing metrics.
- `ui.py` and `desk/`: local HTTP claims desk.
- `store.py`, `calls.py`, and `attachments.py`: callback requests, evidence revisions and SQLite state.

The arbiter receives a validated snapshot and does not directly load raw attachments or run retrieval tools.

## 3. Datasets used and sources

The starter repository supplied all datasets. No external personal or real-world customer data was used.

| Dataset | Use | Source |
|---|---|---|
| Synthetic claims JSON | Claim incident, policy, amount and attachment metadata | `data/synthetic-dataset/claims.json` |
| Synthetic policies JSON | Coverage, dates and deductible | `data/synthetic-dataset/policies.json` |
| Synthetic contract | Collision coverage, exclusions and deductible clauses | `data/synthetic-dataset/contracts/auto-policy-synthetic.md` |
| Public labels | Development routes and expected decisions | `data/synthetic-dataset/expected-results.json` |
| Sample claim | Demonstration estimate and image fixtures | `data/sample-claim/` |
| Callback estimate | Additional desk callback fixture | `data/demo-callback/estimate-002.txt` |

VehiDE was identified as an optional external image dataset, but images were not downloaded or used in the verified public-case run.

## 4. Models, algorithms and technologies

- Python 3.10 or newer.
- Python standard library HTTP server and SQLite.
- SQLite FTS5/BM25 contract retrieval.
- Accent-folded reviewed French/English vocabulary expansion.
- Deterministic rule-based completeness and fraud signals.
- JSON Schema validation through `jsonschema`.
- Pydantic/dataclass-style typed records.
- HTML, CSS and JavaScript local web desk.
- Optional Whisper-style dictation through `numpy` and `pywhispercpp`, not included in public-case metrics.

No external LLM or billed API is used in the default submitted workflow.

## 5. Modifications from the starter project

The starter repository contained documentation and retrieval/check modules. The implementation added:

- A package entry point and CLI.
- Individual and batch claim execution.
- Public-claim evidence adaptation.
- A blind priority-based decision record.
- Human-review and fraud-review routing.
- Deductible calculation and EUR payout output.
- Cited client and handler letter templates.
- Public-case, degraded-input and invalid-citation tests.
- JSON example and evaluation outputs.
- A local claims desk UI integrated from the Walid branch.
- SQLite callback/request tracking in the desk workflow.
- Optional dictation isolation from the typed-input desk path.
- Installation and submission documentation.

## 6. Experimental protocol

The public labels in `expected-results.json` were used for an end-to-end smoke evaluation, not for a held-out statistical study. The development protocol was:

1. Parse all public claim and policy fixtures.
2. Construct a separate EvidenceStore snapshot for each claim.
3. Index the shared five-clause contract for every run.
4. Retrieve and verify applicable clauses.
5. Run deterministic checks and the blind decision function.
6. Compare the route with the supplied public label.
7. Reject or report evidence IDs that do not exist in the snapshot.
8. Record the unit tests and processing latency.

The public suite contains only four cases, so the reported percentages are smoke-test results, not generalization estimates.

## 7. Test cases and results

| Claim | Scenario | Expected | Implemented | Result |
|---|---|---|---|---|
| CLM-SYN-001 | Complete collision | Covered, automatic, EUR 1,550 | Covered, automatic, EUR 1,550 | Correct |
| CLM-SYN-002 | Missing repair estimate | Human review, unknown risk | Human review, unknown risk | Correct |
| CLM-SYN-003 | Material amount/time inconsistency | Fraud review | Fraud review, high risk | Correct |
| CLM-SYN-004 | Engine failure without collision | Exclusion, automatic | Not covered, automatic | Correct |

Additional verified tests cover:

- Clause parsing and exact text/anchors.
- FTS5 and BM25 ranking.
- French vocabulary and negation handling.
- Contract version/hash isolation.
- Applicability qualifiers.
- Missing evidence review.
- Invalid-citation detection.
- Public routing and payout.

Final test result: **25 tests passed**, including 20 retrieval tests and 5 public-case/MVP tests.

## 8. Evaluation metrics

A representative verification run measured:

| Metric | Result |
|---|---:|
| Public cases | 4 |
| Public route accuracy | 100% (4/4) |
| Automatic routes | 2 |
| Human-review routes | 1 |
| Fraud-review routes | 1 |
| Invalid accepted citations | 0 |
| Mean processing time | 3.123 ms |
| P95 processing time | 4.537 ms |
| Estimated billed API cost | EUR 0 in local default mode |

Timing is process-local and excludes machine boot, dependency installation and model download.

## 9. Correct predictions, errors and false positives

### Correct prediction example

CLM-SYN-001 produced a covered, automatic result with EUR 1,550 payout: EUR 1,850 repair estimate minus EUR 300 deductible, under C-01 and C-05.

### Missing-evidence example

CLM-SYN-002 was routed to human review because a readable repair estimate was absent. It did not become a denial or fraud finding.

### Fraud-review example

CLM-SYN-003 was routed to fraud review for the EUR 9,800 versus EUR 1,850 amount conflict and the estimate-versus-incident date conflict. The system preserves uncertainty and does not present fraud as a certainty.

### Exclusion example

CLM-SYN-004 was excluded under C-02 because the incident was mechanical failure without an insured collision.

No observed false positive was present in the four public smoke cases. A held-out set and a binary fraud label set are required to compute false-positive rate, precision, recall and F1 for fraud.

## 10. Fraud and human-review performance

The public dataset provides one fraud-review label, one missing-evidence human-review label and two automatic routes. Therefore:

- Fraud-review case routing: 1/1 observed public case.
- Human-review case routing: 1/1 observed public case.
- Automatic-decision precision on the public labels: 2/2 observed automatic routes.
- Human-review rate: 25% of the public sample.
- Binary fraud precision, recall and F1: undefined with this label count.
- False-positive and false-negative counts: not statistically meaningful without held-out labeled variants.

## 11. System limitations

- Public labels are visible development fixtures, not a representative hidden test set.
- The implementation is primarily deterministic; no external LLM is used by default.
- The public UI does not yet provide a complete blind-arbiter replay in every callback.
- Dictation is optional and requires a downloaded model and compatible speech packages.
- OCR for image-only PDFs is not implemented.
- SQLite revision/callback state is functional for the desk but is not the full production persistence layer.
- The image/svg evidence in the demo is synthetic and not authenticated damage evidence.
- The PDF report and source code do not include personal real claims or secrets.

## 12. Challenges and future improvements

Challenges included resolving a mixed branch implementation, preserving source references, keeping the Hamza evaluator compatible with the Walid desk, and avoiding unsupported `python`/`python3` assumptions.

Future improvements:

- Add held-out variants and compute a real fraud confusion matrix.
- Add separate decision, citation-support and extraction exact-match metrics.
- Add OCR and stronger PDF/image parsing.
- Add blind-arbiter replay tests.
- Add revision and reviewer override persistence.
- Add API and UI integration tests.
- Add multiple repeated runs for statistically stable latency percentiles.
- Add optional LLM-generated wording with strict output and citation validation.
- Add exact team roster metadata from the challenge registration.

## 13. Security and confidentiality

- No passwords or API keys are committed.
- `.env` and runtime databases are ignored.
- The dataset is synthetic and fictional.
- Raw model weights and runtime databases are not source-controlled.
- The desk listens only on `127.0.0.1` by default.

## 14. Submission commands

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m vericlaim.cli evaluate
python -m vericlaim.cli run --claim CLM-SYN-001
python -m vericlaim.cli desk --port 8765
python -m unittest discover -s tests -v
```

Expected web URL: `http://127.0.0.1:8765`.
