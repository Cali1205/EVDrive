.PHONY: help setup test run seed clean

PYTHON ?= python3
VENV := .venv
ACTIVATE := . $(VENV)/bin/activate

help:
	@echo "Available targets:"
	@echo "  make setup  - Create local venv, install deps, init DB, seed demo data"
	@echo "  make test   - Run pytest suite"
	@echo "  make run    - Start frontend app on http://127.0.0.1:5001"
	@echo "  make seed   - Seed local demo data"
	@echo "  make clean  - Remove local virtualenv and Python cache files"

setup:
	./scripts/setup_local_test_env.sh

test:
	@$(ACTIVATE) && pytest -q

run:
	@$(ACTIVATE) && python frontend_app.py

seed:
	@$(ACTIVATE) && python scripts/seed_demo_data.py

clean:
	rm -rf $(VENV)
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
