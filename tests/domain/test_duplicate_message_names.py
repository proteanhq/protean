"""``Domain.init()`` and ``Domain.check()`` refuse two events or commands with one class name.

The type string ``Domain.ClassName.vN`` leaves out the module and the
aggregate, so two such classes share one base type at any versions.
"""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.upcaster import BaseUpcaster
from protean.exceptions import ConfigurationError
from protean.fields import String

from .duplicate_names import billing, shipping


class Account(BaseAggregate):
    name: String()


class Shipment(BaseAggregate):
    name: String()


class UpcastBillingShipped(BaseUpcaster):
    def upcast(self, data):
        return data


class UpcastShippingShipped(BaseUpcaster):
    def upcast(self, data):
        return data


@pytest.fixture
def domain(test_domain):
    test_domain.register(Account)
    test_domain.register(Shipment)
    return test_domain


def _assert_names_both(message: str, name: str) -> None:
    assert f"`{name}`" in message
    assert f"tests.domain.duplicate_names.billing.{name}" in message
    assert f"tests.domain.duplicate_names.shipping.{name}" in message


class TestInitRefusesDuplicateNames:
    def test_two_events_in_two_aggregates(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Created, part_of=Shipment)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Created")

    def test_two_commands(self, domain):
        domain.register(billing.Close, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Close")

    def test_an_event_and_a_command(self, domain):
        domain.register(billing.Archived, part_of=Account)
        domain.register(shipping.Archived, part_of=Shipment)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Archived")

    def test_two_events_at_versions_two_and_three_in_two_aggregates(self, domain):
        domain.register(billing.Renamed, part_of=Account)
        domain.register(shipping.Renamed, part_of=Shipment)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Renamed")

    def test_two_events_at_versions_one_and_two_in_one_aggregate(self, domain):
        domain.register(billing.Placed, part_of=Account)
        domain.register(shipping.Placed, part_of=Account)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Placed")

    def test_name_check_runs_before_the_upcaster_chain_build(self, domain):
        domain.register(billing.Shipped, part_of=Account)
        domain.register(shipping.Shipped, part_of=Shipment)
        domain.register(
            UpcastBillingShipped,
            event_type=billing.Shipped,
            from_version=1,
            to_version=2,
        )
        domain.register(
            UpcastShippingShipped,
            event_type=shipping.Shipped,
            from_version=1,
            to_version=2,
        )

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Shipped")
        assert "Duplicate upcaster" not in str(exc.value)

    def test_message_names_every_colliding_name(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Created, part_of=Shipment)
        domain.register(billing.Close, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        _assert_names_both(str(exc.value), "Created")
        _assert_names_both(str(exc.value), "Close")


class TestCheckReportsDuplicateNames:
    def test_check_returns_fail_with_the_collision(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Created, part_of=Shipment)

        result = domain.check(traverse=False)

        assert result["status"] == "fail"
        collisions = [
            e for e in result["errors"] if e["element"] == "_validate_unique_type_names"
        ]
        assert len(collisions) == 1
        _assert_names_both(collisions[0]["message"], "Created")


class TestDistinctNamesPass:
    def test_distinct_event_and_command_names(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        domain.init(traverse=False)

        assert billing.Created.__type__ == "Test.Created.v1"
        assert shipping.Close.__type__ == "Test.Close.v1"

    def test_one_event_class_with_an_upcaster_from_its_older_version(self, domain):
        domain.register(billing.Shipped, part_of=Account)
        domain.register(
            UpcastBillingShipped,
            event_type=billing.Shipped,
            from_version=1,
            to_version=2,
        )

        domain.init(traverse=False)

        assert billing.Shipped.__type__ == "Test.Shipped.v2"

    def test_check_reports_no_collision_for_distinct_names(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register(shipping.Close, part_of=Shipment)

        result = domain.check(traverse=False)

        assert all(
            e["element"] != "_validate_unique_type_names" for e in result["errors"]
        )

    def test_external_event_with_a_registered_class_name(self, domain):
        domain.register(billing.Created, part_of=Account)
        domain.register_external_event(shipping.Created, "Shipping.Created.v1")

        domain.init(traverse=False)

        assert billing.Created.__type__ == "Test.Created.v1"
        assert domain._events_and_commands["Shipping.Created.v1"] is shipping.Created
