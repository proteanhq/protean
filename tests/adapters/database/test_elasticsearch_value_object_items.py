"""A value object held in a container is written to Elasticsearch as a dict.

These tests run the client's own serializer and need no Elasticsearch server.
"""

import json

import pytest
from elasticsearch.serializer import JsonSerializer

from protean import Aggregate, ValueObject
from protean.adapters.database.elasticsearch import _es_stored_field_value
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import attributes


class Money(ValueObject):
    amount: int
    currency: str


class Prices(ValueObject):
    listed: list[Money] | None = None


class Basket(Aggregate):
    prices: set[Money] | None = None
    refunds: list[Money] | None = None
    by_day: dict[str, Money] | None = None
    quoted = ValueObjectField(Prices)


TEN = Money(amount=10, currency="USD")
TEN_DICT = {"amount": 10, "currency": "USD"}


@pytest.mark.parametrize(
    ("attribute", "value", "expected"),
    [
        # ``serialize_custom_value`` has turned the set into a list by then.
        ("prices", [TEN], [TEN_DICT]),
        ("refunds", [TEN], [TEN_DICT]),
        ("by_day", {"mon": TEN}, {"mon": TEN_DICT}),
        ("quoted_listed", [TEN], [TEN_DICT]),
        ("prices", None, None),
    ],
)
def test_a_value_object_item_is_written_as_a_dict(attribute, value, expected):
    document = {"value": _es_stored_field_value(attributes(Basket)[attribute], value)}

    assert json.loads(JsonSerializer().dumps(document)) == {"value": expected}
