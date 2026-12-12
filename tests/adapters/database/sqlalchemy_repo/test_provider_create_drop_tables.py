from unittest.mock import Mock, patch

import pytest

from protean.adapters.database.sqlalchemy import PostgresqlDatabase
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.fields import HasMany, Identifier, Integer, String


class Person(BaseAggregate):
    name: String(required=True)


class CacheLeaderboard(BaseProjection):
    entry_id: Identifier(identifier=True)
    score: Integer()


@pytest.fixture
def provider(test_domain):
    provider = PostgresqlDatabase(
        domain=test_domain, name="default", config={"database_uri": "sqlite://"}
    )
    return provider


@patch("protean.adapters.database.sqlalchemy.create_engine")
def test_create_schema_creates_tables(mock_create_engine, test_domain, provider):
    provider.domain = test_domain
    mock_engine = Mock()
    mock_connection = Mock()
    mock_engine.connect.return_value = mock_connection
    mock_create_engine.return_value = mock_engine
    provider._engine = mock_engine

    provider._metadata = Mock()

    provider.create_schema()

    mock_engine.connect.assert_called()
    provider._metadata.create_all.assert_called_with(mock_connection)
    mock_connection.close.assert_called()


@patch("protean.adapters.database.sqlalchemy.create_engine")
def test_drop_schema_drops_tables(mock_create_engine, test_domain, provider):
    provider.domain = test_domain
    mock_engine = Mock()
    mock_connection = Mock()
    mock_engine.connect.return_value = mock_connection
    mock_create_engine.return_value = mock_engine
    provider._engine = mock_engine

    provider._metadata = Mock()

    provider.drop_schema()

    mock_engine.connect.assert_called()
    provider._metadata.drop_all.assert_called_with(mock_connection)
    mock_connection.close.assert_called()
    provider._metadata.clear.assert_called()


class ESOrder(BaseAggregate):
    name: String(required=True)
    items = HasMany("ESLineItem")


class ESLineItem(BaseEntity):
    sku: String(required=True)


@pytest.mark.no_test_domain
def test_create_artifacts_skips_event_sourced_aggregates():
    from protean import Domain

    domain = Domain(__file__, "ES-Test")

    domain.register(Person)

    domain.register(ESOrder, event_sourced=True)
    domain.register(ESLineItem, part_of=ESOrder)
    domain.init(traverse=False)

    provider = PostgresqlDatabase(
        domain=domain, name="default", config={"database_uri": "sqlite://"}
    )

    called_classes: list[type] = []
    original_repo_for = domain.repository_for

    def tracking_repo_for(cls):
        called_classes.append(cls)
        return original_repo_for(cls)

    domain.repository_for = tracking_repo_for

    mock_engine = Mock()
    mock_connection = Mock()
    mock_engine.connect.return_value = mock_connection
    provider._engine = mock_engine
    provider._metadata = Mock()

    provider.create_schema()

    assert Person in called_classes
    assert ESOrder not in called_classes
    assert ESLineItem not in called_classes

    domain.close()


@pytest.mark.no_test_domain
def test_create_artifacts_skips_cache_backed_projections():
    """``create_schema()`` raises nothing for a cache-backed projection.

    The projection's provider is ``None``. Without the skip, ``repository_for``
    raises ``ConfigurationError`` for it, and the whole schema setup fails.
    """
    from protean import Domain

    domain = Domain(__file__, "Cache-Proj-Test")

    domain.register(Person)
    domain.register(CacheLeaderboard, cache="default")
    domain.init(traverse=False)

    provider = PostgresqlDatabase(
        domain=domain, name="default", config={"database_uri": "sqlite://"}
    )

    called_classes: list[type] = []
    original_repo_for = domain.repository_for

    def tracking_repo_for(cls):
        called_classes.append(cls)
        return original_repo_for(cls)

    domain.repository_for = tracking_repo_for

    mock_engine = Mock()
    mock_connection = Mock()
    mock_engine.connect.return_value = mock_connection
    provider._engine = mock_engine
    provider._metadata = Mock()

    provider.create_schema()

    assert Person in called_classes
    assert CacheLeaderboard not in called_classes

    domain.close()
