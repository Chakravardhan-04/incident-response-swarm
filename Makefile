# Common tasks. Run `make help` for the list. All targets work offline except `package` (downloads arm64 wheels).
PY := .venv/bin/python
BIN := .venv/bin

.PHONY: help install test lint format typecheck check ui fixtures package clean

help:  ## Show this list
	@grep -E "^[a-z]+:.*## " Makefile | awk -F":.*## " '{printf "  %-10s %s\n", $$1, $$2}'

install:  ## Create .venv with the exact locked versions (uv.lock)
	uv sync --frozen --python 3.12

test:  ## Run the offline test suite (no AWS)
	$(PY) -m pytest -q

lint:  ## Lint and check formatting
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:  ## Fix lint issues and format the code
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

typecheck:  ## Static type check of incident_swarm/
	$(BIN)/mypy

check: lint typecheck test  ## Everything CI runs

ui:  ## Start the demo page on http://127.0.0.1:8765
	$(PY) ui/server.py

fixtures:  ## Regenerate scenarios/ (deterministic)
	$(PY) scripts/make_fixtures.py

package:  ## Build build/ir_swarm.zip for AgentCore (arm64, Python 3.12), see docs/deploy.md
	rm -rf build && mkdir -p build/pkg
	uv pip install --python-platform aarch64-manylinux2014 --python-version 3.12 --target build/pkg --only-binary=:all: -r requirements.txt
	cp -r incident_swarm scenarios entrypoint.py build/pkg/
	find build/pkg/incident_swarm -name __pycache__ -prune -exec rm -rf {} +
	cd build/pkg && zip -qr ../ir_swarm.zip .
	@ls -l build/ir_swarm.zip

clean:  ## Remove caches and build output
	rm -rf build .pytest_cache .mypy_cache .ruff_cache
	find . -name __pycache__ -not -path "./.venv/*" -prune -exec rm -rf {} +
