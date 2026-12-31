"""The entity and aggregate refusal under ``from __future__ import annotations``.

Each annotation in this module is a string until the class evaluates it. A
class a test registers after the element that names it does not resolve at class
creation, because the test function holds it.
"""

from __future__ import annotations

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.exceptions import IncorrectUsageError
from protean.fields import String


class Item(BaseEntity):
    sku: str | None = None


def test_command_names_an_entity_beside_a_field_function():
    with pytest.raises(IncorrectUsageError) as exc:

        class ShipItem(BaseCommand):
            item: Item | None = String()

    assert str(exc.value) == (
        "Field `item` of `ShipItem` names the entity `Item`. A command holds no "
        "entity or aggregate. Declare a value object with the fields "
        "`ShipItem.item` needs, and use it as the type."
    )


def test_quoted_name_beside_a_field_function():
    with pytest.raises(IncorrectUsageError, match="names the entity `Item`"):

        class ShipItem(BaseCommand):
            item: "Item | None" = String()  # noqa: UP037 - the form under test


def test_aggregate_names_an_aggregate_declared_later(test_domain):
    @test_domain.aggregate
    class Shipment(BaseAggregate):
        customer: Customer | None = None

    @test_domain.aggregate
    class Customer(BaseAggregate):
        name: str | None = None

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    message = str(exc.value)
    assert "Field `customer` of `Shipment` names the aggregate `Customer`" in message
    assert "identifier" in message
