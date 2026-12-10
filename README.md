# VeriClaim Hackathon

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

Pour la répartition des tâches entre Walid et son binôme, les fichiers à prendre en charge et les étapes d’intégration, consulter le [README de l’équipe](TEAM_README.md).

## Run the handler desk

Run `make install`, then `make desk` and open **http://127.0.0.1:8765**. The desk opens case 001 by default. Use **Switch claim** to open another reference, or open `http://127.0.0.1:8765/?claim=CLM-SYN-002` directly. Refresh keeps the selected claim. The desk and CLI use the same intake service. The desk stores local session data in `desk.sqlite`. To run an independent demo, use `make desk ARGS="--case-db /tmp/new-demo.sqlite"` with a fresh database path.

1. Open **CLM-SYN-002**, start a call, and choose **Options → Load sample statement**. Confirm it and mark the missing estimate as requested.
2. To correct a saved statement, enter the revised wording and select the original under **Options → Statement revision**. Both versions stay in contact history. Only the current version contributes caller evidence.
3. Choose **End call**, enter the next action, choose its owner, and save the handoff. Refresh the page and start a second call. The previous note and document request appear beside the claim.
4. Open **Documents** and attach [the synthetic callback estimate](data/demo-callback/estimate-002.txt). Its verified total is EUR 4,200. The request closes and the evidence panel shows the extracted lines. A conflicting replacement requires manual clarification. Uploading an invalid file reports the error and leaves the request open.
5. For a discrepancy demo, open **CLM-SYN-001** and confirm “The repair estimate is EUR 9800.” Follow the question's evidence references. Correct the same statement to “The repair estimate is EUR 1850.” The question clears and the original form and estimate remain available.

**Testing the microphone.** Open a claim, choose **Start call**, select **English** or **Français** beside **Dictate**, and click **Dictate**. Allow microphone access. When the desk says **Speak now**, say one sentence and click **Finish dictation**. Recording also finishes at 30 seconds. The draft appears after local transcription. If the draft is empty, use **Options → Check microphone** and speak for five seconds to check your input level.

**Speech and provenance.** The desk transcribes locally with multilingual Whisper large-v3-turbo (Q5). The first `make desk` downloads and verifies about 548 MiB of weights. Use `make speech-model` to prepare them before an offline demo. Later launches reuse the weights in the uv environment. The draft stays in the selected language. Review names, dates and amounts before confirming. The desk processes audio in memory and saves the edited words, input method and UTC time when you confirm. Structured caller extraction currently recognizes explicit English EUR estimates and ISO accident dates. Free-form statements remain attributed text for the handler.

## Deliver evidence to the decision worker

Run `make run ARGS="--claim CLM-SYN-001 --handoff"` for the intake that the peer's decision worker consumes. The checked-in [001 handoff fixture](tests/fixtures/CLM-SYN-001.intake.json) comes directly from the source form, policy, and estimate. The tests regenerate and compare it. Several schema- and provenance-error tests run alongside this comparison.

For a call handled in the desk, use the same SQLite file. The handoff includes current, source-linked evidence, open intake issues, and a SHA-256 fingerprint of the canonical intake payload. The desk alone also exposes the contact timeline, superseded statements, and follow-up questions. Open **View source** on an evidence item to inspect its original JSON field, text or PDF line, or confirmed call turn.

```bash
make run ARGS="--claim CLM-SYN-002 --case-db desk.sqlite --handoff"
make run ARGS="--claim CLM-SYN-002 --case-db desk.sqlite --revision HASH"
```

Replace `HASH` with the returned `snapshot_hash` to reproduce that version after a correction or new attachment. Replay reads only the saved intake revision and validates it before returning. The score remains unassessed until the decision worker runs. [EvidenceStore contract](contracts/evidence-store.schema.json)

## Review the first intake milestone

With uv installed, run `make install` (equivalent to `uv sync --locked`) from the repository root, then `make run`. To run directly with uv, use `uv run --locked python -m vericlaim.cli`. The command prints a JSON evidence snapshot for `CLM-SYN-001` to stdout. Save a copy for the decision worker with `make run ARGS="--handoff" > /tmp/vericlaim-001.json`. The extractor supports batch forms with linked policies and standalone forms with embedded policies. Both accept a labeled French repair estimate in TXT or selectable-text PDF format.

Run `make run ARGS="--claim CLM-DEMO-001"` for the standalone sample, or open that reference in the handler desk. Use `--data data/sample-claim` to read directly from its folder. Its form supplies a repair amount and deductible but omits the explicit incident type and both policy validity dates. The snapshot retains the available evidence and lists those three open issues. The embedded coverage label is preserved in French.

Inspect `attributes.field`, `attributes.value` and `source_ref` on each fact. Monetary fields ending in `_minor` contain integer cents with a separate currency. For 001, the estimate should read 185000 EUR cents and the policy deductible 30000 EUR cents. The document role is `pdf` as in the starter schema. TXT facts cite a line and carry MIME type `text/plain`. PDF facts cite the page and extracted line and carry MIME type `application/pdf`.

PDF extraction and its integration test require the Poppler `pdftotext` executable on PATH (on Ubuntu, package `poppler-utils`). TXT parsing uses the standard library. All snapshots run through the locked JSON Schema validator. The two-page PDF fixture is at `tests/fixtures/repair-estimate.pdf`. In a copy of the batch dataset, attach a PDF in place of the TXT estimate and run `make run ARGS="--data /path/to/copied/data --claim CLM-SYN-001"`. A corrupt, locked, or image-only document yields an intake issue. Multiple estimate attachments require clarification.

Run `make run ARGS="--claim CLM-SYN-002"` to see a missing estimate. A usable claim still produces a snapshot with `intake_issues`. An unknown claim or invalid required form field produces an error on stderr and a failure exit code. All intake snapshots carry `stage=intake` and `fraud.assessable=false` until the downstream assessment runs.

Use `make test`, `make lint` and `make lint-strict` for checks, `make debug` to step through the CLI in pdb, and `make clean` to remove generated caches.

## Review a repeat call

Use the same SQLite file on both calls. For the first call, inspect the missing estimate, then record the handler's request:

```bash
make run ARGS="--claim CLM-SYN-002 --case-db /tmp/vericlaim-callback.sqlite"
make run ARGS="--claim CLM-SYN-002 --case-db /tmp/vericlaim-callback.sqlite --mark-requested"
```

For a callback, repeat the first command. The last entry in `estimate_request_history` shows the current status and reason. Reopening the claim or repeating a confirmation adds an entry only if something changed. An unreadable upload keeps the request open and records the new reason. Once a single attached estimate yields all required fields, the request closes as `verified`. This status describes document extraction only. The downstream worker still evaluates coverage and contradictions. Use a separate database for each independent dataset.

Run `make test` to replay the full sequence on a temporary copy of case 002, including an unreadable estimate and its readable replacement.

## Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le workflow des branches et les acces directs, suivre [COLLABORATION.md](COLLABORATION.md).
8. Pour les resultats et metriques a fournir, suivre [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

## Travail demande aux equipes

Construire un prototype qui transforme un dossier de sinistre automobile en decision exploitable et verifiable.

Le prototype doit au minimum :

- recevoir et valider un dossier de sinistre ;
- analyser au moins deux modalites, par exemple formulaire + image ou formulaire + document ;
- produire des conclusions structurees dans l'EvidenceStore ;
- rechercher les clauses pertinentes du contrat et citer les preuves utilisees ;
- calculer un score de risque de fraude avec des signaux explicables ;
- prendre une decision ou orienter le dossier vers une revue humaine ;
- gerer au moins un fichier manquant, une information contradictoire ou une sortie invalide ;
- fournir une demonstration, des tests et des mesures ;
- documenter les choix techniques, les limites, la latence et le cout estime.

Les equipes peuvent choisir le niveau de base, intermediaire ou avance decrit dans [BRIEF.md](BRIEF.md). Elles doivent privilegier une chaine complete et mesuree plutot qu'une couverture superficielle de toutes les modalites.

## Dataset principal recommande

Le projet recommande **VehiDE** pour l'analyse des dommages automobiles. Il contient environ 13 945 photos haute resolution et plus de 32 000 instances annotees. La page du dataset indique une licence Apache 2.0. Les instructions de telechargement reproductibles sont dans [data/vehide/README.md](data/vehide/README.md).

Les images ne sont pas incluses dans GitHub en raison de leur taille ; chaque equipe les telecharge localement.

Le pack de cas synthetiques inclut aussi des declarations, polices, clauses de contrat et resultats attendus pour tester le flux complet : [data/synthetic-dataset/README.md](data/synthetic-dataset/README.md).



## Principes non negociables

- Les donnees de demonstration sont synthetiques : ne jamais deposer de donnees personnelles reelles.
- L'arbitre ne lit que l'EvidenceStore, jamais les pieces brutes.
- Toute affirmation de decision doit citer un `evidence_id` existant.
- Une sortie invalide doit etre rejetee explicitement et rester observable.
- Les secrets restent dans un fichier `.env` local et ne sont jamais commites.

## Structure

```text
BRIEF.md                 Sujet et objectifs
ARCHITECTURE.md          Architecture cible et flux de demo
DATASETS.md              Donnees autorisees et regles de confidentialite
EVALUATION.md            Mesures et grille de notation
SUBMISSION.md            Checklist de rendu des equipes
EVALUATOR_GUIDE.md       Procedure de notation commune
contracts/               Contrats JSON de l'interface entre agents
data/sample-claim/       Dossier synthetique de demonstration
data/synthetic-dataset/  Cas, polices et contrat synthetiques
data/vehide/             Instructions pour le dataset image principal
```

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
