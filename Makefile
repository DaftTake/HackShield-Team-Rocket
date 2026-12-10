UV ?= uv
RUN := $(UV) run --locked
ARGS ?=

.PHONY: install run debug clean lint lint-strict test

install:
	$(UV) sync --locked

run:
	@$(RUN) python -m vericlaim.cli $(ARGS)

debug:
	$(RUN) python -m pdb -m vericlaim.cli $(ARGS)

clean:
	find src tests -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .mypy_cache .pytest_cache

lint:
	$(RUN) flake8 .
	$(RUN) mypy . --warn-return-any --warn-unused-ignores --ignore-missing-imports --disallow-untyped-defs --check-untyped-defs

lint-strict:
	$(RUN) flake8 .
	$(RUN) mypy . --strict

test:
	$(RUN) python -m unittest discover -s tests -v

.PHONY: desk speech-model
speech-model:
	$(RUN) python -m vericlaim.speech_model

desk:
	@$(RUN) python -m vericlaim.speech_model || echo "Starting the desk with typed input available."
	$(RUN) python -m vericlaim.ui $(ARGS)
