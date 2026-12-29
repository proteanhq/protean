"""``Domain.init()`` refuses a value object column that another field also stores."""

import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Reference, String, auto, field


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Region(ValueObject):
    address_city: str | None = field(max_length=50, default=None)


class Country(ValueObject):
    city: str | None = field(max_length=50, default=None)


def test_declared_field_that_matches_a_column_raises(test_domain):
    class Order(Aggregate):
        shipping_address: Address | None = None
        shipping_address_city: str | None = field(max_length=50, default=None)

    test_domain.register(Address)
    test_domain.register(Order)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert str(exc.value) == (
        "Fields `shipping_address` and `shipping_address_city` of `Order` both"
        " store a column named `shipping_address_city`. Rename one of the fields,"
        " or change the column name with `referenced_as`."
    )


def test_declared_field_whose_referenced_as_matches_a_column_raises(test_domain):
    class Order(Aggregate):
        shipping_address: Address | None = None
        destination = String(max_length=50, referenced_as="shipping_address_city")

    test_domain.register(Address)
    test_domain.register(Order)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "both store a column named `shipping_address_city`" in str(exc.value)


def test_value_object_field_named_by_a_string_clash_raises(test_domain):
    class Order(Aggregate):
        shipping_address: "Address | None" = None
        shipping_address_city: str | None = field(max_length=50, default=None)

    test_domain.register(Address)
    test_domain.register(Order)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "both store a column named `shipping_address_city`" in str(exc.value)


def test_two_value_object_fields_that_store_one_column_raise(test_domain):
    class Store(Aggregate):
        home: Region | None = None
        home_address: Country | None = None

    test_domain.register(Region)
    test_domain.register(Country)
    test_domain.register(Store)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert str(exc.value) == (
        "Fields `home` and `home_address` of `Store` both store a column named"
        " `home_address_city`. Rename one of the fields, or change the column"
        " name with `referenced_as`."
    )


def test_clash_on_a_child_entity_raises(test_domain):
    class Basket(Aggregate):
        lines: list["BasketLine"] = field(default_factory=list)

    class BasketLine(Entity, part_of=Basket):
        return_address: Address | None = None
        return_address_city: str | None = field(max_length=50, default=None)

    test_domain.register(Address)
    test_domain.register(Basket)
    test_domain.register(BasketLine)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "`BasketLine` both store a column named `return_address_city`" in str(
        exc.value
    )


def test_clash_on_a_projection_raises(test_domain):
    class OrderView(Projection):
        order_id: str = auto(identifier=True)
        shipping_address: Address | None = None
        shipping_address_city: str | None = field(max_length=50, default=None)

    test_domain.register(Address)
    test_domain.register(OrderView)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "`OrderView` both store a column named `shipping_address_city`" in str(
        exc.value
    )


def test_two_inner_fields_that_store_one_column_raise(test_domain):
    class Pair(ValueObject):
        a: str | None = field(max_length=50, default=None)
        b = String(max_length=50, referenced_as="v_a")

    class Holder(Aggregate):
        v: Pair | None = None

    test_domain.register(Pair)
    test_domain.register(Holder)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert str(exc.value) == (
        "Fields `a` and `b` of the value object in `Holder.v` both store a"
        " column named `v_a`. Give them distinct `referenced_as` names."
    )


def test_inner_referenced_as_that_names_an_internal_field_raises(test_domain):
    class Stamp(ValueObject):
        number = String(max_length=50, referenced_as="_version")

    class Letter(Aggregate):
        stamp: Stamp | None = None

    test_domain.register(Stamp)
    test_domain.register(Letter)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "`stamp` and `_version` of `Letter` both store a column named" in str(
        exc.value
    )


def test_fields_that_store_distinct_columns_initialize(test_domain):
    class Order(Aggregate):
        shipping_address: Address | None = None
        shipping_address_note: str | None = field(max_length=50, default=None)
        home: Country | None = None

    test_domain.register(Address)
    test_domain.register(Country)
    test_domain.register(Order)

    test_domain.init(traverse=False)

    assert Order(shipping_address_note="Gate 2").shipping_address_note == "Gate 2"


def test_reference_that_shares_a_declared_link_column_initializes(test_domain):
    class Author(Aggregate):
        name: str | None = field(max_length=50, default=None)

    class Book(Aggregate):
        author_id: str | None = None
        author = Reference(Author, referenced_as="author_id")

    test_domain.register(Author)
    test_domain.register(Book)

    test_domain.init(traverse=False)

    assert Book(author_id="a-1").author_id == "a-1"
