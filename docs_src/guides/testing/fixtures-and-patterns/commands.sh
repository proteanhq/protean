# --8<-- [start:switch_adapters]
# Default: in-memory
pytest tests/

# With PostgreSQL
TEST_DB=postgresql DATABASE_URL=postgresql://localhost/myapp_test pytest tests/

# With SQLite
TEST_DB=sqlite pytest tests/
# --8<-- [end:switch_adapters]

# --8<-- [start:integration_folder]
pytest tests/ --ignore=tests/integration
pytest tests/integration/
# --8<-- [end:integration_folder]

# --8<-- [start:modes]
# Memory mode, with no Docker
pytest --protean-env memory

# Real mode, on the adapters that the [test] overlay names
pytest
# --8<-- [end:modes]

# --8<-- [start:by_directory]
# Unit tests only (fast)
pytest tests/unit/

# BDD application tests only
pytest tests/bdd/

# Integration tests only
pytest tests/integration/
# --8<-- [end:by_directory]

# --8<-- [start:by_keyword]
# Run tests matching a pattern
pytest tests/ -k "test_order"

# Run a specific test file
pytest tests/unit/test_book.py

# Run a specific test function
pytest tests/unit/test_book.py::test_publish_changes_status
# --8<-- [end:by_keyword]

# --8<-- [start:coverage]
# Run all tests with coverage
pytest --cov=myapp --cov-report=html tests/

# Run with a minimum coverage threshold
pytest --cov=myapp --cov-fail-under=100 tests/
# --8<-- [end:coverage]

# --8<-- [start:memory]
# All tests, in-memory
pytest --protean-env memory

# One test directory
pytest tests/application/ --protean-env memory

# With verbose output
pytest --protean-env memory -v
# --8<-- [end:memory]
