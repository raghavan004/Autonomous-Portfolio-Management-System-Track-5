PYTHON ?= python3
export PYTHONPATH := src

.PHONY: run test bench docker-run dashboard

run:
	python -m pms.webapp

test:
	python -m pytest -q

bench:
	python bench.py

docker-run:
	docker build -t pms . && docker run --rm pms

dashboard:
	python -m pms.webapp
