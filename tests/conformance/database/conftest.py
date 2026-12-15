"""Fixtures for the database port's conformance suite.

The conformance plugin builds the domain with the provider under test as its
default database, and clears and closes that provider after each test.
"""

from pathlib import Path

import pytest

from protean.domain import Domain
from tests.shared import provider_adapter

DATABASE_SUITE_DIR = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    # Appended after collection, ``db`` sets up after the class and module
    # fixtures that register the test's elements, so it creates their tables.
    for item in items:
        if (
            item.path.is_relative_to(DATABASE_SUITE_DIR)
            and "no_test_domain" not in item.keywords
            and "db" not in item.fixturenames
        ):
            item.fixturenames.append("db")


@pytest.fixture
def db(test_domain: Domain):
    """Create the tables of the registered elements, and drop them after."""
    # The plugin's domain is initialized, so an element registered after that
    # waits for the next ``init()``. A test here registers its elements and
    # uses them without one.
    test_domain._release_pending()
    try:
        provider_adapter(test_domain, "default").create_schema()
        yield
        provider_adapter(test_domain, "default").drop_schema()
    finally:
        # An empty registry makes the provider's ``clear()`` after the test a
        # no-op. A failed schema call must not leave the registry full.
        test_domain.registry._reset()
