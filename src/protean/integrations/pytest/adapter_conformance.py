"""Pytest plugin that runs the generic adapter conformance tests on any database.

Pytest does not register this plugin through ``pytest11``. Load it in a
``conftest.py``::

    pytest_plugins = ["protean.integrations.pytest.adapter_conformance"]

Then point pytest at the generic conformance test directory::

    pytest "$(python -c 'from protean.testing import get_generic_test_dir; print(get_generic_test_dir())')"
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Iterator
from typing import Any, cast

import pytest

from protean._deprecation import warn_from_registry
from protean.domain import Domain
from protean.port.database import DatabaseCapabilities

warn_from_registry(
    "adapter_conformance_plugin", "protean.integrations.pytest.adapter_conformance"
)

# The built-in provider configurations mirror ``tests/conftest.py``. Inside
# Protean's own repository, the port constants come from ``tests.shared``. In an
# external adapter package that loads this plugin, the import of
# ``tests.shared`` fails. Such a package always overrides ``db_config`` in its
# conftest, so it never reaches ``BUILTIN_DB_CONFIGS``.
try:
    from tests.shared import (
        ELASTICSEARCH_URI,
        MARIADB_URI,
        MSSQL_URI,
        MYSQL_URI,
        POSTGRES_URI,
    )
except ModuleNotFoundError:
    POSTGRES_URI = "postgresql://postgres:postgres@localhost:5432/postgres"
    ELASTICSEARCH_URI: dict[str, list[str]] = {"hosts": ["localhost"]}  # type: ignore[no-redef]
    MSSQL_URI = (
        "mssql+pyodbc://sa:Protean123!@localhost:1433/master"
        "?driver=ODBC+Driver+18+for+SQL+Server"
        "&TrustServerCertificate=yes&Encrypt=yes&MARS_Connection=yes"
    )
    MYSQL_URI = "mysql+pymysql://root:protean@localhost:3306/protean"
    MARIADB_URI = "mariadb+pymysql://root:protean@localhost:3306/protean"

BUILTIN_DB_CONFIGS: dict[str, dict[str, Any]] = {
    "MEMORY": {"provider": "memory"},
    "POSTGRESQL": {
        "provider": "postgresql",
        "database_uri": POSTGRES_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    "ELASTICSEARCH": {
        "provider": "elasticsearch",
        "database": "elasticsearch",
        "database_uri": ELASTICSEARCH_URI,
    },
    "SQLITE": {
        "provider": "sqlite",
        "database_uri": "sqlite:///test.db",
    },
    "MSSQL": {
        "provider": "mssql",
        "database_uri": MSSQL_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    # One provider, two servers. SQLAlchemy reports a different dialect name
    # for each, so both are keys here.
    "MYSQL": {
        "provider": "mysql",
        "database_uri": MYSQL_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    "MARIADB": {
        "provider": "mysql",
        "database_uri": MARIADB_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
}

# The group markers the database suite used before it moved to
# ``tests/conformance/database/``.
MARKER_TO_CAPABILITY: dict[str, DatabaseCapabilities] = {
    "basic_storage": DatabaseCapabilities.BASIC_STORAGE,
    "transactional": (
        DatabaseCapabilities.TRANSACTIONS | DatabaseCapabilities.SIMULATED_TRANSACTIONS
    ),
    "atomic_transactions": DatabaseCapabilities.TRANSACTIONS,
    "raw_queries": DatabaseCapabilities.RAW_QUERIES,
    "schema_management": DatabaseCapabilities.SCHEMA_MANAGEMENT,
    "native_json": DatabaseCapabilities.NATIVE_JSON,
    "native_array": DatabaseCapabilities.NATIVE_ARRAY,
}


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the plugin's command-line options to pytest."""
    group = parser.getgroup("protean-conformance", "Protean adapter conformance")

    # Inside Protean's own repository, ``tests/conftest.py`` may already define
    # ``--db``, and pytest raises ValueError when another conftest registers it.
    with contextlib.suppress(ValueError):
        group.addoption(
            "--db",
            action="store",
            default="MEMORY",
            help="Database provider key (e.g. MEMORY, POSTGRESQL)",
        )

    group.addoption(
        "--db-provider",
        action="store",
        default=None,
        help="Provider name for custom adapters (e.g. 'dynamodb')",
    )
    group.addoption(
        "--db-uri",
        action="store",
        default=None,
        help="Database connection URI for custom adapters",
    )
    group.addoption(
        "--db-extra",
        action="store",
        default=None,
        help="JSON string of extra provider config (e.g. '{\"pool_size\": 5}')",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the plugin's markers, which ``--strict-markers`` would reject."""
    for marker_name in MARKER_TO_CAPABILITY:
        config.addinivalue_line(
            "markers",
            f"{marker_name}: database capability conformance test",
        )
    config.addinivalue_line(
        "markers", "database: tests requiring database setup/teardown"
    )
    config.addinivalue_line(
        "markers", "no_test_domain: opt out of the autouse test_domain fixture"
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Add the ``db`` fixture to each test that needs a database.

    The hook also records the capability marker of each test.
    """
    capability_markers = list(MARKER_TO_CAPABILITY.keys())

    for item in items:
        # ``fixturenames`` is present on collected function items at runtime but
        # is not declared on the ``Item`` base in pytest's type stubs.
        fixturenames: list[str] = getattr(item, "fixturenames")
        if _needs_db(item, capability_markers) and "db" not in fixturenames:
            fixturenames.append("db")

        _annotate_required_capability(item)


def _needs_db(item: pytest.Item, capability_markers: list[str]) -> bool:
    if item.get_closest_marker("database"):
        return True
    return any(item.get_closest_marker(name) for name in capability_markers)


def _annotate_required_capability(item: pytest.Item) -> None:
    """Record the item's capability marker and the capabilities it needs.

    When the item carries several, the one listed first in
    ``MARKER_TO_CAPABILITY`` is recorded.
    """
    for marker_name, required_caps in MARKER_TO_CAPABILITY.items():
        if item.get_closest_marker(marker_name) is not None:
            # ``_database_required_capability`` is a dynamic attribute read
            # back in ``_skip_if_provider_lacks_capability`` via ``getattr``.
            setattr(item, "_database_required_capability", (marker_name, required_caps))
            break


def resolve_db_config(
    db_key: str = "MEMORY",
    db_provider: str | None = None,
    db_uri: str | None = None,
    db_extra: str | None = None,
) -> dict[str, Any]:
    """Return the database provider config for the command-line options.

    The first match wins:

    1. ``db_provider`` with ``db_uri``, for a custom adapter.
    2. The built-in config that ``db_key`` names.
    3. ``db_key``, lowercased, as a provider name.

    A test can call this plain function without the pytest fixture machinery.
    """
    if db_provider is not None:
        cfg: dict[str, Any] = {"provider": db_provider}
        if db_uri:
            cfg["database_uri"] = db_uri
        if db_extra:
            cfg.update(json.loads(db_extra))
        return cfg

    if db_key in BUILTIN_DB_CONFIGS:
        return BUILTIN_DB_CONFIGS[db_key]

    return {"provider": db_key.lower()}


@pytest.fixture(scope="session")
def db_config(request: pytest.FixtureRequest) -> dict[str, Any]:
    """Return the database provider config that the command-line options select.

    The order of precedence is in :func:`resolve_db_config`. An external adapter
    package can override this fixture in its own ``conftest.py`` for full control
    over the provider config::

        @pytest.fixture(scope="session")
        def db_config():
            return {
                "provider": "dynamodb",
                "database_uri": "dynamodb://localhost:8000",
                "region": "us-east-1",
            }
    """
    # ``getoption`` returns ``Any`` because its source is untyped. The typed
    # ``resolve_db_config`` call needs ``--db`` as a ``str``.
    return resolve_db_config(
        db_key=cast(str, request.config.getoption("--db", default="MEMORY")),
        db_provider=request.config.getoption("--db-provider", default=None),
        db_uri=request.config.getoption("--db-uri", default=None),
        db_extra=request.config.getoption("--db-extra", default=None),
    )


@pytest.fixture(scope="session")
def store_config() -> dict[str, Any]:
    """Return the default event store config for conformance tests."""
    return {"provider": "memory"}


@pytest.fixture(scope="session")
def broker_config() -> dict[str, Any]:
    """Return the default broker config for conformance tests."""
    return {"provider": "inline"}


@pytest.fixture(autouse=True)
def test_domain(
    db_config: dict[str, Any],
    store_config: dict[str, Any],
    broker_config: dict[str, Any],
    request: pytest.FixtureRequest,
) -> Iterator[Domain | None]:
    """Yield a domain configured with the adapter under test.

    A test marked ``no_test_domain`` gets None.
    """
    if "no_test_domain" in request.keywords:
        yield None
        return

    domain = Domain(name="AdapterConformanceTest")

    domain.config["databases"]["default"] = db_config
    domain.config["event_store"] = store_config
    domain.config["brokers"]["default"] = broker_config

    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain.config["message_processing"] = "sync"

    domain._initialize()

    with domain.domain_context():
        yield domain

    # ``run_around_tests`` depends on this fixture, so its teardown has closed
    # the providers by now. Closing releases the domain's classes, so the next
    # test's domain can register them.
    domain.close()


@pytest.fixture
def db(test_domain: Domain) -> Iterator[None]:
    """Create the database artifacts before a test and drop them after it.

    ``pytest_collection_modifyitems`` adds this fixture to each test marked
    ``database`` or with a capability marker.
    """
    test_domain.databases["default"]._create_schema()

    yield

    test_domain.databases["default"]._drop_schema()
    test_domain.registry._reset()


@pytest.fixture(autouse=True)
def run_around_tests(test_domain: Domain | None) -> Iterator[None]:
    """Clear all data stores after each test."""
    yield

    if test_domain:
        for provider_name in test_domain.databases:
            provider = test_domain.databases[provider_name]
            try:
                provider.clear()
            finally:
                provider._close()

        for broker_name in test_domain.brokers:
            broker = test_domain.brokers[broker_name]
            broker.clear()

        for cache_name in test_domain.caches:
            cache = test_domain.caches[cache_name]
            cache.clear()

        if test_domain.event_store._adapter is not None:
            try:
                test_domain.event_store.clear()
            finally:
                test_domain.event_store.close()


@pytest.fixture(autouse=True)
def auto_set_and_close_loop() -> Iterator[None]:
    """Create a fresh asyncio event loop for each test."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    yield

    if not loop.is_closed():
        loop.close()
    asyncio.set_event_loop(None)


@pytest.fixture(autouse=True)
def _skip_if_provider_lacks_capability(
    request: pytest.FixtureRequest,
    test_domain: Domain,
) -> None:
    cap_info = getattr(request.node, "_database_required_capability", None)
    if cap_info is None:
        return

    marker_name, required_caps = cap_info
    provider = test_domain.databases["default"]

    if marker_name == "transactional":
        if not provider.capabilities & required_caps:
            pytest.skip(
                f"Provider '{provider.name}' ({type(provider._adapter).__name__}) "
                f"lacks transaction support (real or simulated)"
            )
    else:
        if required_caps not in provider.capabilities:
            pytest.skip(
                f"Provider '{provider.name}' ({type(provider._adapter).__name__}) "
                f"lacks required capability: {marker_name}"
            )


@pytest.fixture(scope="session", autouse=True)
def cleanup_logging_handlers() -> Iterator[None]:
    """Remove the root stream handlers at the end of the session.

    Logging after async tests would otherwise raise closed-resource errors.
    """
    try:
        yield
    finally:
        for handler in logging.root.handlers[:]:
            if isinstance(handler, logging.StreamHandler):
                logging.root.removeHandler(handler)
