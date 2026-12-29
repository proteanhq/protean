export COMPOSE_DOCKER_CLI_BUILD=1
export DOCKER_BUILDKIT=1

# All test/quality targets run through `uv run` so they always use the project
# .venv, never a stray interpreter on PATH (e.g. a pyenv shim with missing deps).

test:
	uv run protean test

build:
	docker-compose build

up:
	@./scripts/compose-up.sh

down:
	docker-compose down --remove-orphans

html:
	@cd docs-sphinx; $(MAKE) html

test-full: up
	uv run protean test -c FULL

test-flaky:
	uv run pytest -m flaky --no-header -rA --ignore=tests/support/

test-matrix:
	uv run nox -s tests

test-matrix-full: up
	uv run nox -s full

test-coverage: up
	uv run protean test -c COVERAGE

# Patch (diff) coverage gate. Fails when the lines this branch changed are less
# than 96% covered, mirroring the codecov/patch check so an under-covered diff
# is caught before pushing rather than only in CI. Consumes the coverage.xml a
# preceding coverage run (make test-coverage, or protean test -c FULL) wrote.
coverage-diff:
	uv run diff-cover coverage.xml --compare-branch=origin/main --fail-under=96 --show-uncovered

typecheck:
	uv run mypy src/protean --config-file pyproject.toml

# Mutation testing: find untested / under-asserted code paths by mutating a
# target module and checking whether its fast unit-test subset notices. Uses
# mutmut 3.x in a dedicated Python 3.12 env (.venv-mutation) — 3.14 is unreliable
# for this; the project .venv is left untouched. Override the module with
# TARGET=... (the targets are the `case` block in scripts/mutation.sh) and optionally focus the survivor
# report with MUT_FILTER="<grep on mutant names>" (e.g. a method name). See
# docs/community/contributing/mutation-testing.md.
TARGET ?= outbox
mutation:
	./scripts/mutation.sh $(TARGET)

# Model-check the TLA+ specs of the checkpoint, outbox, OCC, and recovery
# protocols with TLC. Design-time verification, not a CI gate: run it deliberately
# when a modeled protocol changes. Needs a JDK and tla2tools.jar; see specs/README.md.
verify-specs:
	./specs/check.sh

# Rank duplicate, private-state, slow and order-dependent tests. The suite
# runs are the core lane; the static scan reads all of tests/ except
# tests/support/. Writes only under .test-audit/ and changes no test. See
# docs/community/contributing/testing.md.
test-audit:
	uv run python scripts/test_audit.py

# Rank hidden costs: work that grows with something unrelated, statements sent once
# per item, missing indexes, dropped items and busy idle engines. Needs PostgreSQL
# and Redis. Writes only under .perf-audit/ and uses its own temporary database. See
# docs/community/contributing/performance-audit.md.
perf-audit:
	uv run python -m scripts.perf_audit $(ARGS)

# Build the maps that `protean test --affected <base>` reads: the functions each
# core test ran and the files it opened. Runs the core suite once under coverage and
# keeps its output in .test-map/. Needs a clean working tree. See
# docs/community/contributing/testing.md.
test-map:
	uv run python scripts/test_map.py
