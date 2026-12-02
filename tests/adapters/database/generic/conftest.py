"""Deselect each test whose capability marker the ``--db`` provider lacks.

A deselected test prints no SKIPPED line in the default memory run.
"""

# This map must match ``database_capability_markers`` in ``src/protean/cli/test.py``.
_DB_CAPABILITY_MARKERS: dict[str, set[str]] = {
    "MEMORY": {"basic_storage", "transactional", "raw_queries"},
    "POSTGRESQL": {
        "basic_storage",
        "transactional",
        "atomic_transactions",
        "raw_queries",
        "schema_management",
        "native_json",
        "native_array",
    },
    "POSTGRESQL_PSYCOPG2": {
        "basic_storage",
        "transactional",
        "atomic_transactions",
        "raw_queries",
        "schema_management",
        "native_json",
        "native_array",
    },
    "SQLITE": {
        "basic_storage",
        "transactional",
        "atomic_transactions",
        "raw_queries",
        "schema_management",
    },
    "MSSQL": {
        "basic_storage",
        "transactional",
        "atomic_transactions",
        "raw_queries",
        "schema_management",
        "native_json",
        "native_array",
    },
    "MYSQL": {
        "basic_storage",
        "transactional",
        "atomic_transactions",
        "raw_queries",
        "schema_management",
        "native_json",
    },
    "MARIADB": {
        "basic_storage",
        "transactional",
        "atomic_transactions",
        "raw_queries",
        "schema_management",
        "native_json",
    },
    "ELASTICSEARCH": {"basic_storage", "schema_management"},
}

_ALL_CAPABILITY_MARKERS = {
    "basic_storage",
    "transactional",
    "atomic_transactions",
    "raw_queries",
    "schema_management",
    "native_json",
    "native_array",
}


def pytest_collection_modifyitems(config, items):
    db_option = config.getoption("--db", "MEMORY").upper()
    supported = _DB_CAPABILITY_MARKERS.get(db_option, set())

    deselected = []
    remaining = []

    for item in items:
        marker_name = None
        for name in _ALL_CAPABILITY_MARKERS:
            if item.get_closest_marker(name):
                marker_name = name
                break

        if marker_name is not None and marker_name not in supported:
            deselected.append(item)
        else:
            remaining.append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = remaining
