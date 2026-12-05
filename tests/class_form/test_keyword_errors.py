"""A class statement refuses a keyword its element kind does not take."""

import pytest

from protean import Aggregate, Command, Domain, Entity, ValueObject
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, String

pytestmark = pytest.mark.no_test_domain


def test_an_unknown_keyword_with_a_close_match_names_the_match():
    with pytest.raises(ConfigurationError, match="did you mean 'part_of'"):

        class Placed(Command, part_off="Order"):
            name = String()


def test_an_unknown_keyword_without_a_close_match_lists_the_known_keywords():
    with pytest.raises(ConfigurationError) as error:

        class Placed(Command, colour="blue"):
            name = String()

    message = str(error.value)
    assert "`colour`" in message
    assert "did you mean" not in message
    assert "`part_of`" in message


def test_a_renamed_keyword_names_its_new_name():
    with pytest.raises(ConfigurationError, match="`provider` is now `database`"):

        class Order(Aggregate, provider="default"):
            name = String()


def test_a_domain_name_in_place_of_a_domain_raises():
    with pytest.raises(ConfigurationError, match="takes a `Domain` object"):

        class Order(Aggregate, domain="Shop"):
            name = String()


def test_is_event_sourced_points_at_event_sourced():
    with pytest.raises(ConfigurationError, match="did you mean 'event_sourced'"):

        class Order(Aggregate, is_event_sourced=True):
            name = String()


def test_aggregate_cluster_is_set_by_the_framework():
    with pytest.raises(ConfigurationError, match="set by the framework"):

        class Order(Aggregate, aggregate_cluster="Order"):
            name = String()


def test_event_sourced_sets_is_event_sourced():
    class Order(Aggregate, event_sourced=True):
        name = String()

    assert Order.meta_.is_event_sourced is True


def test_frozen_points_at_a_value_object():
    with pytest.raises(ConfigurationError) as error:

        class Order(Aggregate, frozen=True):
            name = String()

    message = str(error.value)
    assert "`frozen` on `Order` is a Pydantic setting" in message
    assert "Declare a ValueObject" in message
    assert "field(" not in message


def test_another_pydantic_setting_raises_without_the_value_object_line():
    with pytest.raises(ConfigurationError) as error:

        class Order(Aggregate, extra="allow"):
            name = String()

    message = str(error.value)
    assert "`extra` on `Order` is a Pydantic setting" in message
    assert "ValueObject" not in message


def test_an_inner_meta_on_a_class_statement_raises():
    with pytest.raises(ConfigurationError, match="class keywords"):

        class Address(ValueObject):
            city = String()

            class Meta:
                abstract = True


def test_an_inner_meta_on_a_decorated_class_raises():
    shop = Domain(name="Shop")

    @shop.aggregate
    class Order:
        items = HasMany("LineItem")

    with pytest.raises(ConfigurationError, match="class keywords"):

        @shop.entity(part_of=Order)
        class LineItem:
            sku = String()

            class Meta:
                schema_name = "items"


def test_a_decorated_class_without_meta_or_keywords_registers():
    shop = Domain(name="Shop")

    @shop.aggregate
    class Order:
        items = HasMany("LineItem")

    @shop.entity(part_of=Order)
    class LineItem:
        sku = String()

    shop.init(traverse=False)

    assert [record.name for record in shop.registry.entities.values()] == ["LineItem"]
    assert issubclass(LineItem, Entity)
