# Reference architecture

```text
Incoming claim file
    |
    v
Validation -> Classification -> Deterministic orchestrator
                                |        |        |
                                v        v        v
                         Image agent  PDF agent  Form/audio agent
                                \        |        /
                                 v       v       v
                                   EvidenceStore
                                         |
                     +-------------------+-------------------+
                     v                                       v
             Contract reasoner                    Fraud signal aggregator
                     |                                       |
                     +-------------------+-------------------+
                                         v
                                 Consistency auditor
                                         |
                                   Blind arbiter
                                         |
                              Decision or human review
                                         |
                                  Decision letter
```

## Architecture rule

The coordinator is implemented in code. It determines the processing steps, retries, and error states. The code alone determines which checks are required, so a language model cannot dynamically select them.

## EvidenceStore boundary

Each specialist reads the source materials relevant to its role and writes structured evidence to the EvidenceStore. The arbiter receives only the validated contents of the EvidenceStore. To test this boundary, run the arbiter with the original source materials unavailable.

## Minimum error states

- `invalid_input` — The claim file is incomplete or contains an unsupported file type.
- `low_quality` — An image, audio recording, or document is unusable.
- `extraction_failed` — Extraction produced partial results or failed entirely.
- `citation_invalid` — The cited evidence is missing from the EvidenceStore.
- `needs_human_review` — The case is ambiguous, the risk is high, or confidence is too low.

## Technology options

Python, Pydantic, FastAPI, pytest, Next.js, and TypeScript are recommended choices. Teams are free to choose other technologies. LiteLLM, Transformers, Supabase, and Langfuse are optional. A fully local solution is acceptable if it is reproducible.
