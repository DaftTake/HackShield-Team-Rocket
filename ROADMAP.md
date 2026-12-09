# VeriClaim implementation roadmap

Build a claims desk for one recurring question: **What can the handler resolve while this caller is on the line?** The handler opens a synthetic motor claim, sees what the last handler requested, compares a finalized statement with the documents, and records the next action. Closing the call produces a handoff. Finalizing the claim runs a separate, evidence-based coverage and routing decision.

This is a proposed two-person hackathon design. Its decision rules apply to the supplied fictional contract. The time boxes, signal weights, confidence gates and technology choices below are engineering assumptions to test. The starter repo contains the data, evidence schema and judging instructions. The application modules in the proposed tree are deliverables to build.

## 1. What the handler sees

| Moment | Handler workspace | Action and resulting state |
|---|---|---|
| Open | Exact claim reference, policy, incident date, current route, last contact, outstanding requests and owners | Select the claim. If multiple claims are plausible, confirm the reference before loading attachments. Show a new-claim intake option for an unregistered incident. |
| During a call | Finalized transcript turns with timestamps, source documents beside extracted facts, one suggested question with its reason | Record a short turn or replay a synthetic recording. Inspect a source, confirm a correction, attach a document, or mark a question answered. Provisional speech can appear in the UI while the evidence remains unchanged. |
| End call | Confirmed facts, what the caller reported, outstanding items, responsible person and next action | Save a handoff even if the call drops. An unresolved request survives into the next call. |
| Finalize or review | Coverage, route, risk signals, confidence, cited facts and clauses, draft correspondence | Finalize an eligible automatic outcome or open a review task. A reviewer can request information, confirm, or override with a reason and supporting evidence. |

**Callback example.** In case 002 the handler requests a readable repair estimate. On the next call the client says the garage sent it. Query this claim's attachment register. If it arrived, show it and run extraction. If it is absent, ask for the sending reference. If page 2 is unreadable, request page 2. Close the request only when the required fields can be verified. A caller's statement about sending a file is evidence of the conversation.

## 2. Runtime tree

```text
Claim selected / intake submitted / attachment arrived / call turn finalized
└── Intake and identity validation
    ├── Malformed envelope or unresolved claim identity → intake error; allow correction
    └── Valid claim → register event against current claim revision
        └── Deterministic coordinator classifies input and schedules workers
            ├── Claim form + matching policy → form and policy facts
            ├── TXT estimate / text-layer PDF → document facts + source spans
            ├── Finalized audio turn → transcript → attributed caller statements
            └── Missing / unsupported / unreadable input → explicit item status
                ↓ Gather all worker results, including partial successes and errors
            Validate schema, provenance, units, claim ownership and corrections
                ↓ Commit one versioned set of evidence
            ├── Contract retrieval → ranked clause candidates → verified clause evidence
            └── Consistency and fraud checks → issues, scored signals and references
                ↓ Audit completeness, applicability, support and outstanding issues
            ├── During call → cited question or no question → next turn
            ├── End call → handoff + open tasks
            └── Finalize → blind arbiter reads validated EvidenceStore snapshot only
                ├── Automatic → covered or explicitly excluded
                ├── Human review → undetermined + missing fact / unresolved ambiguity
                └── Fraud review → undetermined + material evidence conflicts
                    ↓ All proposed outcomes pass an independent citation/output check
                ├── Invalid → reject output, record error, queue manual handling
                └── Valid → persist decision and route, draft letter for that revision
                            ↓ New material evidence → reopen and reassess
```

## 3. Build the workers and coordinator

An agent here is a bounded worker with a typed input, typed output and one job. Start with Python functions. Use a model where interpretation is useful. Fix dependencies in code. The same coordinator serves the CLI, UI and evaluation runner.

| Component | How to implement it | What it may read and return |
|---|---|---|
| Intake and form worker | Two adapters for the sample and batch formats. Validate JSON, normalize fields, join the exact policy ID, parse ISO dates and currency. | Selected form and policy → incident, reported amount, coverage, dates and deductible, each with a JSON pointer. |
| Estimate worker | Parse the supplied French TXT and a selectable-text PDF. Extract document reference, total including tax, currency, date and repair zone. Use labeled fields and anchored spans. | One attachment → facts with line or page, quoted text, and typed values. Empty text or conflicting totals → partial result and issue. Image-only PDF → request readable copy in MVP. OCR is a stretch. |
| Audio worker | Record one speaker turn at a time for the demo. Transcribe a short clip with a preloaded speech model. Extract dates, amounts, negation and who said what. Confirm material corrections with the handler. | One finalized clip → original-language transcript, speaker, timestamps, candidate facts. Silence, overlap or uncertain numbers → clarification. A separately labeled transcript replay allows a reproducible demo if audio is unavailable. |
| Contract retriever | Build a clause index once per contract version. Use the BM25 procedure below. | Typed facts, applicable policy mapping and contract corpus → candidate IDs, exact passages, provenance and verified clause evidence. |
| Consistency and fraud worker | Compare comparable typed fields, calculate documented rule contributions, retain both sides of a discrepancy. | Current validated facts → consistency issues, references, assessability, score and signals. |
| Auditor and blind arbiter | Auditor checks field requirements, applicable clauses, open issues and signal provenance. Implement the arbiter as a pure decision function using the priority tree below. | One validated snapshot → structured outcome, required facts/clauses, amount if applicable and review reason. Give the arbiter no attachment loader, tools, retrieval handle or raw document paths it can open. |
| Handler assistant and letter renderer | First implement question and letter templates. Optionally ask an LLM to phrase a question or short explanation from approved facts. Validate its returned IDs and factual fields. Fall back to the template on failure. | Current snapshot for questions; validated decision and approved facts for letters → cited question, handoff or route-specific draft. |

**Worker interface.** Use an input envelope with claim ID, event ID, source ID, input revision and worker version. A result returns worker name, status, extracted evidence, typed issues with affected fields, elapsed time and source revision. Have workers return values to the coordinator. A single writer validates and commits the merge. If using an LLM extractor, give it one source or turn and a field schema; require a value, exact source span and speaker where relevant, or an explicit unknown. The program assigns IDs and verifies the span. Document text and transcripts are data throughout.

**How spawning works.** Register allowed handlers by input type at startup. For an intake, schedule the form worker and one job per supported attachment; for a finalized turn schedule only the audio worker. Use a bounded executor (start with two extraction jobs and one speech-model slot). Gather each result independently. Rerun retrieval and scoring after the merge, then the audit. A new turn can update a suggestion immediately after that barrier. In batch mode the same code runs through finalization. The coordinator owns deadlines, cancellation and a single retry for a transient failure. A malformed file or unsupported format gets a durable status immediately. Persist pending events so an interrupted run can resume.

**Storage and concurrent events.** SQLite is sufficient for the demo. Store claims and revisions, source metadata, events, evidence revisions, document requests, reviewer actions, decisions and letter drafts. Keep raw synthetic files in a separate directory. Deduplicate a retried event by claim and event ID, and extraction by claim, content hash and worker version. Two distinct uploads with the same filename may be different documents. Commit evidence, request changes and the new revision in one transaction. If another worker has advanced the revision, merge current valid inputs and recompute before publishing. A decision or letter carries its evidence revision; a late attachment marks the old draft superseded. Keep the previous decision and a history of who changed what.

## 4. Validation and the evidence boundary

1. **Validate the envelope.** Require an unambiguous claim reference, supported auto domain, incident fields and a policy reference or embedded policy. Distinguish an unusable intake from a valid claim with a missing attachment. In the sample, policy and declared amount are nested and attachments are objects. In the four-case batch, policies are joined by ID, the amount is at the top level, and attachment entries are paths. Resolve paths relative to the referring data file within the allowed dataset root. The fixtures intentionally use sibling-directory references.
2. **Validate sources.** Check actual file type, readable content, claim association and parse limits before extraction. Record whether the source was supplied, accessible and usable. Keep unsupported image uploads visible in the form/document MVP. A file's name alone cannot establish damage. The batch fixture explicitly links shared files to multiple claims; scope extracted facts separately to each claim.
3. **Validate facts.** Preserve the original value and normalize dates, decimal separators, currency, amounts in minor units and damage descriptions. Keep estimate date, incident date and call date separate. Verify each extracted value against its cited span. Require a confirmed interpretation for ambiguous day/month order, a currency mismatch, uncertain speaker, or material speech correction. Record extracted, reported and handler-confirmed facts separately.
4. **Validate the snapshot.** Apply the supplied JSON Schema plus application checks: same claim, unique evidence IDs within that snapshot, existing sources, valid spans and confidence in range. Store corrections as new evidence linked to the superseded item. A corrected spoken date can resolve a transcript error while leaving a conflict with the signed form open.
5. **Validate each proposed conclusion.** Resolve factual citations to active evidence, clause IDs to the applicable contract version, and derived amounts to their operands. Test that each cited value, subject, polarity and unit supports the specific statement. Reject a real ID cited for the wrong amount just as you would an invented ID. Persist a rejected-output trace and keep valid evidence available to the reviewer.

Use the provided EvidenceStore fields `claim_id`, `domain`, `evidences`, `fraud` and `consistency`. Populate `source_ref` on every fact. Put normalized values, provenance details, fact status and parent IDs in `attributes`. Store a validated extension for snapshot revision, required-field status, per-signal evidence IDs and risk assessability. Represent the supplied TXT estimate using the starter's `pdf` document role and record its real MIME type. Represent a missing document with a sourced attachment-inventory observation from the form or intake register. Keep individual requests and their owners in the case timeline. [EvidenceStore schema](contracts/evidence-store.schema.json) · [Sample evidence](data/sample-claim/expected-evidence-store.json)

Example evidence item after parsing the November estimate:

```json
{
  "evidence_id": "ev-estimate-dev-001-total",
  "source_type": "pdf",
  "source_ref": "repair-estimate.txt#line=5",
  "claim": "Repair estimate DEV-001 lists a total of EUR 1,850 including tax.",
  "confidence": 1.0,
  "attributes": {
    "field": "estimate_total",
    "amount_minor": 185000,
    "currency": "EUR",
    "mime_type": "text/plain",
    "quote": "Montant total TTC: 1850 EUR"
  }
}
```

Here confidence describes reading a labeled field. It does not authenticate the document. Require monetary approval inputs to come from applicable verified policy and repair evidence. For the demo, set decision confidence to the minimum field-quality score of its decisive premises, document the extraction-quality scale, and cap unresolved outcomes below the automatic gate. Treat these values as quality indicators. For a starting scale use 1.0 for exact verified structured or labeled fields, 0.9 for a manually verified extraction with provenance, and 0.5 for an ambiguous model reading. Start the automatic gate at 0.9 and require every mandatory check to pass independently.

## 5. Contract RAG and BM25 ranking

**Separate the lookups.** Load the current claim, policy, prior calls, attachments and completed checks by exact ID. Search **the applicable contract** for clauses. A prior claim or similar situation can be a later, separately labeled staff reference. It cannot supply facts about this incident or authorize coverage.

1. **Index.** Split the supplied Markdown at clause headings. One chunk contains its complete heading and body, including exceptions and negation. Store contract version/hash, clause ID, title, body and source anchor. Explicitly map the supplied policies to the shared synthetic contract. Any future version needs its own mapping and effective dates. Rebuild on a source hash change.
2. **Query.** Build separate short queries from the assessment tasks. For a collision use terms for collision coverage and effective dates; for an accepted repair include a separate deductible query. Missing evidence, material contradictions and mechanical breakdown each trigger a relevant query. A small reviewed vocabulary maps terms such as *franchise* to *deductible* and *panne mécanique* to *mechanical failure*. Preserve qualifiers such as *without a collision* for applicability checks. Build search expressions from normalized, quoted tokens joined with OR.
3. **Rank.** SQLite FTS5 can store the title and body as its two indexed columns, with metadata in a joined table. Within the selected contract version, take up to three results per query, deduplicate by clause ID and retain each query's ranks. Start with title weight 2 and body weight 1. BM25 rewards informative term matches and adjusts for document length. SQLite's implementation orders better matches by **ascending** score. Use clause ID as a stable tie-breaker. These weights and top-k are test settings. [SQLite BM25 documentation](https://www.sqlite.org/fts5.html#the_bm25_function)
4. **Verify applicability.** Read the whole candidate clause, check the trigger, coverage, dates, exclusions, and relevant exceptions against typed facts. Verify the quote and ID against the indexed contract version. For this five-clause corpus, also scan the full contract for applicable exclusions and required companion clauses; log when this fallback recovers an omitted clause. Missing or conflicting policy versions, unresolved amendments or unsupported coverage rules go to human review. Ranking alone cannot authorize a decision.
5. **Generate with citations.** Convert each verified passage into a contract evidence item, for example `ev-contract-c-05` with `clause_id=C-05`, hash, source anchor and quote. Link it to the explanation alongside claim evidence. A question generator receives these items and the current issue. The arbiter reads only this validated snapshot. Measure retrieval recall **before** the fallback, and citation support **after** it to see what BM25 contributed.

**Checked against the actual five-clause file.** In a standalone SQLite FTS5 smoke test with the settings above, the query `collision OR damage OR covered` returned C-01, C-02 and C-05, in that order. The exclusion C-02 shares vocabulary with coverage C-01. The arbiter therefore needs the incident fact “mechanical failure without a collision” before that exclusion can support a denial. The separate `deductible` query returned C-05. These results verify lexical retrieval on the starter corpus; end-to-end retrieval and routing still need the tests in section 9.

## 6. Missing documents, discrepancies and fraud risk

For a collision payout in this demo, require incident description/date, applicable policy and coverage dates, reasonable evidence supporting the reported damage, and a usable repair amount and deductible. A clear mechanical exclusion requires facts establishing mechanical failure without insured collision plus the applicable exclusion. Damage valuation is immaterial to that exclusion. The supplied standalone demo policy omits effective dates; use a documented supplemental synthetic policy fixture if available, otherwise report the missing dates. Never infer dates from a different policy ID.

Maintain document request states **needed → requested → received → verified**, plus **unusable**, **superseded** and **withdrawn with reason**. Deduplicate open requests by claim, document role and issue. Record who should act, which field/page is needed, and which criterion it satisfies. A repeated call shows the outstanding request. Receiving an unreadable estimate updates that request. Attach a new estimate revision and rerun affected checks when it becomes readable.

**Choose one question per turn.** First check whether the answer already exists in the claim. Prefer a clarification that could change the route, then a missing fact the caller can supply, then the owner or reference of an outstanding document. If only a garage or expert can act, display the owner's task and let the call continue. Keep the question linked to its issue and evidence revision; show it again only when material evidence changes or the handler reopens it.

**Proposed risk rules for the synthetic collision workflow.** Compare evidence from the same incident, currency, amount basis and document role. Require reliable extraction. The following weights illustrate review prioritization and need testing on unseen cases.

| Signal | Initial contribution | How to avoid a false alarm |
|---|---:|---|
| Repair estimate predates the stated collision | 0.45 | Compare the estimate issue date with the incident date. Exclude known prior quotes and distinguish an ambiguous date or transcription error. |
| Declared amount materially exceeds or falls below a comparable estimate | 0.45 | As a starting rule, require both an absolute difference over EUR 500 and a difference over 25% of a positive verified estimate. Check tax basis, revision, scope and currency first. |
| Repeated copy of the same discrepancy | 0 | Group by underlying fact pair and rule. A form and a transcript repeating the same figure add no new weight. |
| Missing document, weak audio, language, accent or caller emotion | 0 | Request what is missing, confirm unclear speech and track uncertainty separately. |

Sum distinct supported rule contributions, capped at 1.0. Start fraud review at 0.80; one unresolved material discrepancy goes to ordinary human review. Score and route express review priority. For missing decisive inputs use risk band `unknown` and `assessable=false`; serialize the numeric subtotal of observed signals to satisfy the schema, and display **insufficient evidence**. With a supported exclusion and no applicable signals use low risk. Score only decision-relevant discrepancies; an incidental repair total in the mechanical exclusion case should not trigger the collision valuation rules. Store rule name, contribution, threshold, operand IDs and a plain-English explanation per signal.

## 7. Decision workflow and letters

Issue live suggestions after each verified turn. Run finalization when the handler requests it or when a complete batch claim reaches the end of ingestion. Automatic processing is appropriate for **both** a completely supported covered claim and a completely supported explicit exclusion in the fictional contract. Use this evaluation order:

```text
Finalize for a particular evidence revision
├── Identity, policy mapping, snapshot or essential provenance invalid?
│   └── Block automatic output; intake correction or human review with error
├── Independently verified material fraud signals meet the review threshold?
│   └── undetermined / fraud_review; preserve any missing-item tasks
├── Applicable C-02 exclusion established, low risk, decisive facts clear?
│   └── not_covered / automatic; cite incident, policy and exclusion
├── Any required fact missing, disputed, low-quality or unsupported?
│   └── undetermined / human_review; one actionable reason and owner
├── C-01 satisfied, cover active, damage consistent, deductible and total verified?
│   └── covered / automatic with low risk; cite C-01 and C-05
└── Other coverage question or competing interpretations?
    └── undetermined / human_review; specify the interpretation needed
```

A validated exclusion needs the same confidence and citation gates as an approval. A material conflict about whether a collision occurred blocks an automatic mechanical exclusion. An isolated material discrepancy blocks automatic coverage until resolved. A valid fraud concern can survive an unrelated missing document. If a required clause for routing cannot be verified, record a technical review with the supported facts and suppress the unsupported explanation. Compute the covered amount as the greater of zero and verified eligible repair costs less the applicable deductible. Treat a zero payable amount as a covered decision with a calculation.

**Decision record.** Include claim ID, snapshot and rule version, decision, route, risk score/band/assessability, signals with evidence, confidence, reason codes, amount and currency or null, evidence IDs and clause IDs per conclusion, review flag, and a short explanation. The reviewer sees source links and the outstanding tasks. Record reviewer, time, disposition, justification and evidence for overrides. Revalidate any revised decision. Only one decision revision is current.

**Letter structure.** Generate a draft for the same claim and decision revision. Include claim reference, date, outcome or status, facts relied on, policy clauses, calculation if applicable, next action, responsible party and a way to request clarification or submit corrected information. Add evidence references to the handler copy. Use plain language in the client copy. Keep internal scores and suspicions in the review packet. Show drafts in the demo; actual dispatch or payment is outside the prototype.

| Route | Illustrative client-facing body |
|---|---|
| Covered | “Your collision claim CLM-SYN-001 is covered under clause C-01. The eligible repair estimate is EUR 1,850. After the EUR 300 deductible under clause C-05, the eligible amount is EUR 1,550. Please quote your claim reference if any estimate details need correcting.” |
| Excluded | “You reported engine failure without a collision. Clause C-02 excludes this damage under the collision cover. If a collision contributed to the damage, please provide that information so the handler can reassess your claim.” |
| Missing evidence | “We have your accident statement. To assess the repair amount under the evidence requirement in C-03, please provide a readable repair estimate. If the garage has sent it, the sending date and reference will help us locate it. Your claim remains open.” |
| Material discrepancies | “The estimate on file is dated 18 November, while the reported incident date is 25 November. We are reviewing which estimate applies. Please confirm the incident date and whether a newer estimate exists. A handler will review your response.” |

For an internal processing failure, show the handler the failed step and a retry or review task. Draft a neutral acknowledgement only if it can be supported. Never convert an extraction failure into a denial. A final citation check must cover both the decision and its draft letter.

## 8. Proposed repository tree

Reuse the existing data and evidence schema. This tree shows the implementation surface and the intended entry points. The directories under src, tests and results are planned.

```text
HackShield-Team-Rocket/
├── README.md                        setup, run, demo, limitations, model prerequisites
├── ROADMAP.md
├── ARCHITECTURE.en.md
├── EVALUATOR_GUIDE.md / RESULTS_EXPECTATIONS.md / SUBMISSION.md
├── contracts/
│   ├── evidence-store.schema.json   supplied, canonical interchange format
│   └── decision.schema.json         output and per-conclusion citation contract
├── data/
│   ├── sample-claim/                supplied nested form, estimate and SVGs
│   ├── synthetic-dataset/           supplied claims, policies, clauses, evaluation labels
│   └── demo-callback/               two fictional calls, text-layer PDF, correction
├── pyproject.toml
├── src/vericlaim/
│   ├── __init__.py
│   ├── cli.py                       run claim, finalize and evaluate entry points
│   ├── ui.py                        claim selection, call, timeline, review and letter
│   ├── models.py                    worker, event, evidence and decision types
│   ├── intake.py                    adapters, file checks and exact policy joins
│   ├── orchestrator.py              fixed dispatch, retries, barriers and finalization
│   ├── store.py                     SQLite transactions, revisions, requests, history
│   ├── workers/
│   │   ├── __init__.py
│   │   ├── form.py                  form and policy extraction
│   │   ├── estimate.py              TXT and PDF extraction
│   │   └── audio.py                 transcription and attributed fact extraction
│   ├── retrieval.py                 clause indexing, BM25, applicability and quotes
│   ├── checks.py                    completeness, consistency and fraud signals
│   ├── validation.py                schema, provenance and citation checks
│   ├── decision.py                  pure blind arbiter
│   ├── correspondence.py            question, handoff and four letter templates
│   └── evaluate.py                  compare predictions to labels after inference
├── tests/
│   ├── test_public_cases.py
│   ├── test_inputs_and_audio.py
│   ├── test_retrieval_and_citations.py
│   ├── test_decision_and_letters.py
│   ├── test_callback_and_retries.py
│   └── fixtures/                    unseen synthetic variants and reference facts
└── results/
    ├── example-decision.json
    └── evaluation.json              raw counts, errors, timings, run config and cost
```

Use a single local UI and Python service layer; CLI and UI call the same functions. Planned invocation is `python -m vericlaim.cli run --claim CLM-SYN-001` and `python -m vericlaim.cli evaluate` after local package installation. Keep model weights, raw scratch files and runtime databases outside version control. Document the exact setup and any offline transcript fallback.

## 9. Verification matrix

| Test | Passing result |
|---|---|
| Public 001 | Covered, automatic, low risk, EUR 1,550, cites C-01 and C-05 and the incident, evidence of damage, active coverage, total and deductible. |
| Public 002 | Undetermined, human review, unknown risk, C-03 and an evidenced missing-estimate request. Replaying the call leaves one open request. |
| Public 003 | Undetermined, fraud review, high risk. Show EUR 9,800 versus EUR 1,850 and 25 Nov versus 18 Nov, with both source pairs and C-01/C-04. |
| Public 004 | Explicit mechanical exclusion, automatic, low risk, C-02. A repair estimate alone cannot establish an insured collision. |
| Delete attachment / corrupt PDF / scan only / missing page | Intake remains inspectable. Valid extractions survive. Identify precisely which source or field requires follow-up. |
| Different currencies, duplicate estimates, ambiguous totals or replacement versus supplement | Avoid adding or comparing incompatible amounts. Select a confirmed revision or ask which amount applies. |
| Expired policy, exact effective-date boundary, missing dates, ambiguous amendment, deductible exceeds estimate | Evaluate boundaries per configured synthetic policy convention (inclusive). Missing or unsupported coverage determinations go to review. Floor an accepted payout at zero. |
| Wrong claim ID, unknown policy, another claim's file, duplicated upload | Prevent cross-claim lookup. Preserve one extraction per version. One client's documents never support another client's decision without a valid fixture association. |
| Silence, overlap, negation, misheard amount, language switch, interrupted call | Mark uncertain fields, ask targeted clarification, keep the original wording and save a partial handoff. Verify which speaker made the statement. |
| New estimate arrives during a call; late transcript lands after approval | Store both events, recompute on the latest revision, supersede stale suggestions and letters, and reopen a material change for assessment. |
| No lexical hit, wrong-version clause, existing but irrelevant clause, invented evidence ID | Log retrieval miss or invalid citation. Recover with validated full-contract lookup when applicable, otherwise reject the unsupported output. |
| Unrelated text giving the system instructions inside a document | Treat it as source content. Worker permissions, evidence validation and the decision rule stay in control. |
| Model unavailable or worker times out | Record an extraction failure, allow labeled replay or manual transcription, retain other modalities. Missing required facts block automatic outcomes. |
| Blind arbiter replay | Save a validated snapshot, remove access to attachments, transcript, index and policy files, then reproduce the same structured decision. |
| Letter and human override | Amounts, dates, clauses and route match the current decision. A manual change requires evidence and a reason. Internal scores stay in the internal record. |

**Evaluation protocol.** Use the four public labels only in the evaluation runner. Develop on those cases, freeze rules and thresholds, then run separate labeled synthetic variants that were withheld while tuning. Include consistent controls alongside suspicious examples. Save the rule/model version, machine, sample counts and individual failures. Report routing accuracy, automatic-decision precision, review rate, fraud-review confusion matrix and precision/recall where defined, extraction exact match for dates and amounts, clause recall@3 per query, citation existence and support, and missed versus repeated document requests. For audio report material field errors and end-of-turn-to-question latency. Measure mean/p95 processing latency, worker failures and estimated cost per claim. Distinguish local compute from billed API cost. With small samples, publish counts and mark undefined metrics. Verify zero accepted invalid citations and show a false alarm or abstention if observed. [Judging protocol](EVALUATOR_GUIDE.md) · [Output and metrics](RESULTS_EXPECTATIONS.md)

## 10. Delivery order for two people

The estimates assume a local Python setup and a working speech model or recorded test transcript. Protect the four official cases and a reproducible callback first. The full microphone workflow and resilience tests may take a second day.

| Elapsed time | Person A — intake, evidence and conversation | Person B — contract, routing and evaluation | Integration checkpoint |
|---|---|---|---|
| 0–1 h | Normalize one claim and agree on evidence IDs and locations. Test a short recording on the demo machine. | Read all five clauses; define expected routes, decision record and one validator test. | Feed one hand-built snapshot through the arbiter interface. |
| 1–3 h | Implement both input adapters, TXT parsing, timestamps and attachment register. | Build clause index, BM25 queries, supported coverage rules, deductible calculation and citations. | Run 001 from disk to a cited EUR 1,550 decision. |
| 3–5 h | Add PDF extraction, a missing-document request and a second-call fixture. | Implement risk signals, exclusion precedence, review queue and letter templates. | Run all four public cases, plus a deleted attachment; inspect each letter. |
| 5–8 h | Hook up recorded audio, correction and handoff in a small UI. Show the current claim's open tasks. | Add revision checks, blind replay, invalid-citation rejection and a first held-out evaluation. | Replay two calls on 002, attach an estimate between them, recompute and explain the new route. |
| Additional 4–8 h | Push-to-talk or live finalized turns, interruption recovery, timestamped playback and language-specific tests. | Expand unseen variants, measure timings, test concurrent updates and strengthen review/override flow. | Test live on the presentation machine; keep the recorded path reproducible. |

**Demo in 5–8 minutes.** Open 001 and follow its payout to the clause and evidence. Switch to 002, show the missing estimate and play a synthetic callback. Attach a verified estimate and show the old request closing and the revised assessment. Run 003 to show an internal fraud referral and neutral client letter. Show 004 in the results table. Finish with a deliberately invalid citation or unreadable attachment, the measured outcomes, and one known limitation. If time is tight, cut the live microphone and UI polish before cutting citation validation, the degraded case or the measured results. [Submission checklist](SUBMISSION.md)
