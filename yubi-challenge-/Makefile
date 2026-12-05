PYTHON ?= python3
export PYTHONPATH := src

.PHONY: run test bench docker-run dashboard

run:
	$(PYTHON) -m pms

test:
	$(PYTHON) -m pytest -q

bench:
	$(PYTHON) bench.py

docker-run:
	docker build -t pms . && docker run --rm pms

dashboard:
	$(PYTHON) -m pms.webapp
