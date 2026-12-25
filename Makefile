# Common tasks. Run `make help` for the list. Offline except `package` (downloads arm64 wheels), `deploy` and `destroy` (AWS).
SHELL := /bin/bash
.SHELLFLAGS := -o pipefail -c
PY := .venv/bin/python
BIN := .venv/bin

.PHONY: help install requirements check-requirements test cov lint format typecheck check ui fixtures package deploy destroy clean eval golden-update rollback cost

help:  ## Show this list
	@grep -E "^[a-z-]+:.*## " Makefile | awk -F":.*## " '{printf "  %-20s %s\n", $$1, $$2}'

install:  ## Create .venv with the exact locked versions (uv.lock)
	uv sync --frozen --python 3.12

# Runtime dependencies of the AgentCore package, pinned to the versions in uv.lock.
EXPORT := uv export --frozen --no-dev --no-hashes --no-emit-project --no-header --no-annotate

requirements:  ## Regenerate requirements.txt (pinned runtime deps) from uv.lock
	$(EXPORT) -o requirements.txt

check-requirements:  ## Fail if requirements.txt differs from uv.lock
	@$(EXPORT) | diff -u requirements.txt - || { echo "requirements.txt is out of date: run 'make requirements'"; exit 1; }

test:  ## Run the offline test suite (no AWS)
	$(PY) -m pytest -q

cov:  ## Tests with a coverage report; fails under 95 %
	$(PY) -m pytest -q --cov --cov-report=term-missing

lint:  ## Lint and check formatting
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:  ## Fix lint issues and format the code
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

typecheck:  ## Static type check (mypy strict)
	$(BIN)/mypy

check: lint typecheck check-requirements cov  ## Everything CI runs: lint, types, pinned deps, tests with coverage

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

deploy:  ## Deploy or update on AWS AgentCore (about 10 min), log in evidence/deploy-run.txt
	# The log is written outside the repo first: writing it into evidence/ before the script runs would mark the tree dirty (risk R9).
	bash scripts/deploy.sh 2>&1 | tee /tmp/ir_swarm_deploy_run.txt; cp /tmp/ir_swarm_deploy_run.txt evidence/deploy-run.txt

destroy:  ## Delete every AWS resource of the project, log in evidence/teardown-log.txt
	bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt

eval:  ## Live golden set: run the four scenarios on AWS and compare with expected.json (needs a deployed runtime, about USD 0.40)
	$(PY) scripts/run_eval.py

golden-update:  ## After a deliberate prompt or model change: refresh tests/golden/release.json, then review the diff and run `make eval`
	$(PY) scripts/update_golden.py

rollback:  ## List stored releases (add ID=<release id> to redeploy one)
	bash scripts/rollback.sh $(ID)

cost:  ## Cost per successful outcome from an audit file: make cost AUDIT=audit/audit.jsonl (or LOG_GROUP=<name>)
	$(PY) scripts/cost_per_outcome.py $(if $(LOG_GROUP),--log-group $(LOG_GROUP),$(AUDIT))

clean:  ## Remove caches and build output
	rm -rf build .coverage .pytest_cache .mypy_cache .ruff_cache
	find . -name __pycache__ -not -path "./.venv/*" -prune -exec rm -rf {} +
