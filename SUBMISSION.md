# Checklist de rendu

## A remettre

- [x] depot lisible avec instructions d'installation ;
- [x] prototype executable sur les quatre dossiers publics ;
- [x] schema ou contrat de l'EvidenceStore ;
- [x] quatre decisions/routes sur les cas publics ;
- [x] score de fraude et explication des signaux ;
- [x] cas d'erreur ou de revue humaine ;
- [x] evaluation initiale avec chiffres ;
- [x] limites finales, cout estime, latence p95 detaillee et risques ;
- [ ] presentation de 5 a 8 minutes ;
- [x] aucune donnee personnelle ni secret dans le depot ;
- [x] PDF report completed and added to `report.pdf` ;
- [x] team table includes repository-confirmed names and emails ; verify against the official registration before delivery.

## Format de demonstration

Activate the virtual environment, install the package, and execute with its Python interpreter:

```bash
python -m pip install -e '.[report,speech]'
PYTHONPATH=src python -m vericlaim.cli run --claim CLM-SYN-001
PYTHONPATH=src python -m vericlaim.cli evaluate
PYTHONPATH=src python -m unittest discover -s tests -v
```

If `python` resolves outside the virtual environment, use `./.venv/bin/python` explicitly in Fish or add `env PYTHONPATH=src` before the command.

1. Presenter le dossier entrant.
2. Montrer les sorties des specialistes.
3. Montrer l'EvidenceStore et les identifiants de preuves.
4. Afficher la decision, les citations et le score de fraude.
5. Executer un cas degrade et expliquer le comportement attendu.

## Questions de soutenance

- Quelle partie est deterministe et quelle partie est probabiliste ?
- Comment empechez-vous l'arbitre d'utiliser une piece brute ?
- Comment detectez-vous une citation inventee ?
- Quels cas doivent obligatoirement etre transmis a un humain ?
- Qu'avez-vous mesure, et quelles erreurs restent non mesurees ?
