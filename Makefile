PYTHON ?= .venv/bin/python

.PHONY: install test evaluate desk report clean

install:
	$(PYTHON) -m pip install -e .

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

evaluate:
	PYTHONPATH=src $(PYTHON) -m vericlaim.cli evaluate

desk:
	PYTHONPATH=src $(PYTHON) -m vericlaim.cli desk --port 8765

report:
	$(PYTHON) scripts/generate_report.py

clean:
	rm -rf build dist *.egg-info src/vericlaim.egg-info desk.sqlite
