# VeriClaim Hackathon

## Current MVP status

The repository now includes a runnable deterministic prototype for the four synthetic public claims. It loads the JSON fixtures, joins exact policies, parses the supplied repair estimate, retrieves and verifies contract clauses, computes explainable consistency/fraud signals, makes a blind decision, renders a cited client and handler letter, and reports basic evaluation metrics.

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

## Demarrage rapide

Prerequisite: Python 3.10 or newer.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m vericlaim.cli evaluate
```

Use `python3.11` instead of `python3.12` if 3.12 is unavailable. Python 3.10 or newer is supported.

On Fish, create and activate the environment with:

```fish
python3.12 -m venv .venv
source .venv/bin/activate.fish
python -m pip install -e .
python -m vericlaim.cli evaluate
```

For a source-only run after installing the project dependencies:

```bash
python -m pip install -e '.[report,speech]'
PYTHONPATH=src python -m vericlaim.cli evaluate
PYTHONPATH=src python -m vericlaim.cli run --claim CLM-SYN-001
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m vericlaim.cli desk --port 8765
```

Do not rely on `python3.14`, `python3` or a `python` alias unless it points to the active environment. In Fish, prefer the activated `python` command:

```fish
python -m pip install -e '.[report,speech]'
env PYTHONPATH=src python -m unittest discover -s tests -v
env PYTHONPATH=src python -m vericlaim.cli run --claim CLM-SYN-001
env PYTHONPATH=src python -m vericlaim.cli evaluate
env PYTHONPATH=src python -m vericlaim.cli desk --port 8765
```

An explicit relative executable requires `./` in Fish:

```fish
./.venv/bin/python -m pip install -e '.[report,speech]'
env PYTHONPATH=src ./.venv/bin/python -m unittest discover -s tests -v
```

If `python` is available, it can replace `python3` in the commands above. This environment provides `python3`, not `python`.

The evaluation command processes all four public cases and prints routing, payout, confidence, latency, and citation metrics.

### Local web desk

Start the integrated web desk on port 8765:

```bash
env PYTHONPATH=src python -m vericlaim.ui
```

Or use the CLI entry point:

```bash
env PYTHONPATH=src python -m vericlaim.cli desk --port 8765
```

If a desk is already running on port 8765, stop it first with `Ctrl+C`, then restart this command. The Switch claim dialog contains all four public cases: 001, 002, 003 and 004.

Open <http://127.0.0.1:8765> in your browser. The desk supports claim selection, source inspection, callback turns, estimate uploads, handoffs, and typed input. Microphone dictation is optional and requires the `speech` extra.

### Submission report

The Markdown report is in [REPORT.md](REPORT.md), the team metadata is in [TEAM.md](TEAM.md), and the PDF is generated with:

```bash
python scripts/generate_report.py
```

The report includes the architecture, datasets, modifications, test protocol, measured results, examples, limitations, future work and submission commands.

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

## Project structure

```text
README.md                  Installation, run, demo and limitations
SUBMISSION.md              Final delivery checklist
REPORT.md / report.pdf     Implementation report
pyproject.toml             Python package and CLI entry points
contracts/                 EvidenceStore and data contracts
data/                      Supplied synthetic claims and policies
src/vericlaim/             Intake, retrieval, checks, decision and web desk
src/vericlaim/desk/        HTML, CSS and JavaScript web interface
results/                   Example decision and evaluation JSON
scripts/generate_report.py PDF report generator
tests/                     Retrieval and public-case tests
```

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
