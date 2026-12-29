"""A class statement refuses a keyword its element kind does not take."""

import pytest
from pydantic import ConfigDict

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    ValueObject,
)
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.utils.container import Options

pytestmark = pytest.mark.no_test_domain


class HandledOrder(Aggregate):
    name: str | None = None


def test_an_unknown_keyword_with_a_close_match_names_the_match():
    with pytest.raises(ConfigurationError, match="did you mean 'part_of'"):

        class Placed(Command, part_off="Order"):
            name: str | None = None


def test_an_unknown_keyword_without_a_close_match_lists_the_known_keywords():
    with pytest.raises(ConfigurationError) as error:

        class Placed(Command, colour="blue"):
            name: str | None = None

    message = str(error.value)
    assert "`colour`" in message
    assert "did you mean" not in message
    assert "`part_of`" in message


@pytest.mark.parametrize("base", [Aggregate, Entity])
def test_an_unknown_keyword_never_suggests_a_moved_option(base):
    with pytest.raises(ConfigurationError) as error:

        class Order(base, schema_nam="orders"):
            name: str | None = None

    message = str(error.value)
    assert "`schema_nam`" in message
    assert "schema_name" not in message


def test_a_renamed_keyword_names_its_new_name():
    with pytest.raises(ConfigurationError, match="`provider` is now `database`"):

        class Order(Aggregate, provider="default"):
            name: str | None = None


def test_a_domain_name_in_place_of_a_domain_raises():
    with pytest.raises(ConfigurationError, match="takes a `Domain` object"):

        class Order(Aggregate, domain="Shop"):
            name: str | None = None


def test_is_event_sourced_points_at_event_sourced():
    with pytest.raises(ConfigurationError, match="did you mean 'event_sourced'"):

        class Order(Aggregate, is_event_sourced=True):
            name: str | None = None


def test_aggregate_cluster_is_set_by_the_framework():
    with pytest.raises(ConfigurationError, match="set by the framework"):

        class Order(Aggregate, aggregate_cluster="Order"):
            name: str | None = None


def test_event_sourced_sets_is_event_sourced():
    class Order(Aggregate, event_sourced=True):
        name: str | None = None

    assert Order.meta_.is_event_sourced is True


def test_frozen_points_at_a_value_object():
    with pytest.raises(ConfigurationError) as error:

        class Order(Aggregate, frozen=True):
            name: str | None = None

    message = str(error.value)
    assert "`frozen` on `Order` is a Pydantic setting" in message
    assert "Declare a ValueObject" in message
    assert "field(" not in message


def test_another_pydantic_setting_raises_without_the_value_object_line():
    with pytest.raises(ConfigurationError) as error:

        class Order(Aggregate, extra="allow"):
            name: str | None = None

    message = str(error.value)
    assert "`extra` on `Order` is a Pydantic setting" in message
    assert "ValueObject" not in message


def test_an_inner_meta_on_a_class_statement_raises():
    with pytest.raises(ConfigurationError, match="class keywords"):

        class Address(ValueObject):
            city: str | None = None

            class Meta:
                abstract = True


def test_an_inner_meta_on_a_decorated_class_raises():
    shop = Domain(name="Shop")

    @shop.aggregate
    class Order:
        items: list["LineItem"] = field(default_factory=list)

    with pytest.raises(ConfigurationError, match="class keywords"):

        @shop.entity(part_of=Order)
        class LineItem:
            sku: str | None = None

            class Meta:
                schema_name = "items"


def test_a_decorated_class_without_meta_or_keywords_registers():
    shop = Domain(name="Shop")

    @shop.aggregate
    class Order:
        items: list["LineItem"] = field(default_factory=list)

    @shop.entity(part_of=Order)
    class LineItem:
        sku: str | None = None

    shop.init(traverse=False)

    assert [record.name for record in shop.registry.entities.values()] == ["LineItem"]
    assert issubclass(LineItem, Entity)


@pytest.mark.parametrize("setting", sorted(ConfigDict.__annotations__))
def test_every_pydantic_setting_raises(setting):
    with pytest.raises(
        ConfigurationError, match=f"`{setting}` on `Order` is a Pydantic"
    ):

        class Order(Aggregate, **{setting: True}):
            name: str | None = None


def test_a_meta_in_the_class_body_with_keywords_raises():
    with pytest.raises(ConfigurationError, match="sets `meta_` in its class body"):

        class Order(Aggregate, stream_category="orders"):
            meta_ = Options({"stream_category": "orders"})
            name: str | None = None


def test_a_meta_that_is_no_options_raises():
    with pytest.raises(ConfigurationError, match="sets `meta_` in its class body"):

        class Order(Aggregate):
            meta_ = 5
            name: str | None = None


def test_abstract_that_is_no_bool_raises():
    with pytest.raises(ConfigurationError, match="takes `True` or `False`, got 'no'"):

        class Order(Aggregate, abstract="no"):
            name: str | None = None


def test_an_internal_option_is_set_by_the_framework():
    with pytest.raises(
        ConfigurationError, match="`is_fact_event` on `Placed` are set by the framework"
    ):

        class Placed(Event, stream_category="orders", is_fact_event=True):
            name: str | None = None


def test_a_command_handler_stream_category_is_set_by_the_framework():
    with pytest.raises(
        ConfigurationError,
        match="`stream_category` on `OrderCommands` are set by the framework",
    ):

        class OrderCommands(
            CommandHandler, part_of=HandledOrder, stream_category="orders"
        ):
            pass


def test_deprecated_is_stored_in_its_normal_form():
    class Order(Aggregate, deprecated="0.18"):
        name: str | None = None

    assert Order.meta_.deprecated == {"since": "0.18"}
