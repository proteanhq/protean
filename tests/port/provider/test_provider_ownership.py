"""``owns()`` and ``Database._owns()`` decide whether a provider creates a table or index for an element.

The in-memory provider runs these tests, so they need no external service.
"""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, Identifier, Integer, String
from protean.infra.database import owns


class Account(BaseAggregate):
    """An account with no child entities."""

    balance: Integer()


class Order(BaseAggregate):
    name: String(required=True)
    items = HasMany("LineItem")


class LineItem(BaseEntity):
    sku: String(required=True)
    sub_items = HasMany("SubLineItem")


class SubLineItem(BaseEntity):
    """A part of a line item, two levels below the order."""

    detail: String()


class Leaderboard(BaseProjection):
    entry_id: Identifier(identifier=True)
    score: Integer()


def _register_order_cluster(domain, *, event_sourced: bool) -> None:
    domain.register(Order, event_sourced=event_sourced)
    domain.register(LineItem, part_of=Order)
    domain.register(SubLineItem, part_of=LineItem)
    domain.init(traverse=False)


@pytest.mark.no_test_domain
class TestProviderOwns:
    def test_owns_regular_aggregate(self):
        domain = Domain(name="Owns-Regular")
        try:
            domain.register(Account)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = domain.databases["default"]
                assert provider._owns(Account) is True
        finally:
            domain.close()

    def test_owns_entity_of_regular_aggregate(self):
        domain = Domain(name="Owns-Regular-Entity")
        try:
            _register_order_cluster(domain, event_sourced=False)

            with domain.domain_context():
                provider = domain.databases["default"]
                # The event-sourced skip applies only to event-sourced clusters.
                assert provider._owns(LineItem) is True
        finally:
            domain.close()

    def test_does_not_own_event_sourced_aggregate(self):
        """An event-sourced aggregate persists to the event store and has no table."""
        domain = Domain(name="Owns-ES-Aggregate")
        try:
            _register_order_cluster(domain, event_sourced=True)

            with domain.domain_context():
                provider = domain.databases["default"]
                assert provider._owns(Order) is False
        finally:
            domain.close()

    def test_does_not_own_entity_of_event_sourced_aggregate(self):
        domain = Domain(name="Owns-ES-Entity")
        try:
            _register_order_cluster(domain, event_sourced=True)

            with domain.domain_context():
                provider = domain.databases["default"]
                assert provider._owns(LineItem) is False
        finally:
            domain.close()

    def test_does_not_own_nested_entity_of_event_sourced_aggregate(self):
        """A nested entity's immediate ``part_of`` is an entity that is not event-sourced.

        A single-hop check would create its table. The gate follows
        ``meta_.aggregate_cluster`` to the event-sourced root and skips it.
        """
        domain = Domain(name="Owns-ES-Nested-Entity")
        try:
            _register_order_cluster(domain, event_sourced=True)

            with domain.domain_context():
                provider = domain.databases["default"]
                assert SubLineItem.meta_.aggregate_cluster is Order
                assert provider._owns(SubLineItem) is False
        finally:
            domain.close()

    def test_does_not_own_cache_backed_projection_without_raising(self):
        """A cache-backed projection has no ``meta_.database``, and indexing ``providers[None]`` would raise."""
        domain = Domain(name="Owns-Cache-Projection")
        try:
            domain.register(Leaderboard, cache="default")
            domain.init(traverse=False)

            with domain.domain_context():
                provider = domain.databases["default"]
                assert Leaderboard.meta_.database is None
                assert provider._owns(Leaderboard) is False
        finally:
            domain.close()

    def test_owns_database_backed_projection(self):
        domain = Domain(name="Owns-DB-Projection")
        try:
            domain.register(Leaderboard)
            domain.init(traverse=False)

            with domain.domain_context():
                provider = domain.databases["default"]
                assert Leaderboard.meta_.database == "default"
                assert provider._owns(Leaderboard) is True
        finally:
            domain.close()

    def test_raises_for_unknown_provider_name(self):
        """An unknown provider name raises, so database setup never skips the element without an error."""
        domain = Domain(name="Owns-Unknown-Provider")
        try:
            domain.register(Account, database="ghost")
            domain.init(traverse=False)

            with domain.domain_context():
                provider = domain.databases["default"]
                with pytest.raises(ConfigurationError, match="ghost"):
                    provider._owns(Account)
        finally:
            domain.close()

    def test_ownership_gate_is_provider_specific(self):
        """The configured name and the element's database name are equal strings and distinct objects.

        In real use one comes from ``domain.toml`` and the other from user code.
        A gate that compared the names with ``is`` would fail this test.
        """
        # ``"".join`` yields a fresh, non-interned object on each call.
        configured_name = "".join(["secondary", "-", "db"])  # noqa: FLY002  # a literal would be interned
        element_name = "".join(["secondary", "-", "db"])  # noqa: FLY002  # a literal would be interned
        assert configured_name == element_name and configured_name is not element_name

        domain = Domain(name="Owns-Multi-Provider")
        try:
            domain.config["databases"][configured_name] = {"provider": "memory"}
            domain.register(Account, database=element_name)
            domain.init(traverse=False)

            with domain.domain_context():
                default_provider = domain.databases["default"]
                secondary_provider = domain.databases["secondary-db"]

                assert Account.meta_.database == "secondary-db"
                assert secondary_provider.name is not Account.meta_.database
                assert secondary_provider._owns(Account) is True
                assert default_provider._owns(Account) is False
        finally:
            domain.close()

    def test_owns_function_matches_the_service(self):
        """Adapters call the module ``owns`` with the domain and their provider name."""
        domain = Domain(name="Owns-Function")
        try:
            domain.config["databases"]["secondary"] = {"provider": "memory"}
            domain.register(Account, database="secondary")
            _register_order_cluster(domain, event_sourced=True)

            with domain.domain_context():
                assert owns(domain, "secondary", Account) is True
                assert owns(domain, "default", Account) is False
                assert owns(domain, "default", LineItem) is False
        finally:
            domain.close()

    def test_owns_before_init_raises(self):
        domain = Domain(name="Owns-Before-Init")
        domain.register(Account)

        with domain.domain_context():
            with pytest.raises(ConfigurationError, match="'default'"):
                owns(domain, "default", Account)
