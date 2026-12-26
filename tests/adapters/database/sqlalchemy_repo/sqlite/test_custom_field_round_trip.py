"""Run the save, reload and uniqueness paths of a ``Custom`` field against SQLite.

The in-memory store keeps whatever Python object it gets. Tests on it cannot show
whether a driver accepts a custom value in the form that reaches the adapter.
SQLAlchemy
maps an unknown type to a string column. The driver then rejects an unserialized
instance when it binds it.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Any

import pytest
from pydantic import PlainSerializer, PlainValidator

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Custom, String, field
from protean.fields import ValueObject as ValueObjectField
from tests.field.coupons import (
    CouponCode,
    dump_coupon,
    dump_coupon_number,
    make_coupon,
)
from tests.shared import provider_adapter


class Color:
    """An RGB color stored as a ``#RRGGBB`` hex string."""

    __slots__ = ("hex",)

    def __init__(self, value: str) -> None:
        self.hex = str(value).upper()

    def to_dict(self) -> str:
        return self.hex

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Color) and other.hex == self.hex

    def __repr__(self) -> str:
        return f"Color({self.hex!r})"


def parse_color(value: object) -> Color:
    if isinstance(value, Color):
        return value
    return Color(value)  # type: ignore[arg-type]


class Brand(Aggregate):
    name = String(max_length=50, required=True)
    color = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda c: c.hex, return_type=str)],
        required=True,
        unique=True,
    )


@pytest.fixture
def brand_repository(test_domain):
    test_domain.register(Brand)
    test_domain.init(traverse=False)

    provider = provider_adapter(test_domain, "default")
    test_domain.repository_for(Brand)._dao
    provider._metadata.create_all(provider._engine)

    return test_domain.repository_for(Brand)


@pytest.mark.sqlite
class TestCustomFieldAgainstSqlite:
    def test_custom_value_saves_and_reloads(self, brand_repository):
        brand = Brand(name="acme", color="#ff0000")
        brand_repository.add(brand)

        reloaded = brand_repository.get(brand.id)
        assert reloaded.color == Color("#FF0000")

    def test_stored_column_holds_the_serialized_value(
        self, brand_repository, test_domain
    ):
        brand_repository.add(Brand(name="acme", color="#ff0000"))

        provider = test_domain.databases["default"]
        rows = provider.raw("SELECT color FROM brand")
        assert [row[0] for row in rows] == ["#FF0000"]

    def test_duplicate_custom_value_is_rejected(self, brand_repository):
        brand_repository.add(Brand(name="acme", color="#ff0000"))

        with pytest.raises(ValidationError):
            brand_repository.add(Brand(name="other", color="#FF0000"))

    def test_query_by_a_custom_instance_finds_the_record(self, brand_repository):
        brand = Brand(name="acme", color="#ff0000")
        brand_repository.add(brand)

        dao = brand_repository._dao
        assert dao.find_by(color=Color("#FF0000")).id == brand.id
        assert dao.find_by(color="#FF0000").id == brand.id


class Palette(ValueObject):
    primary = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda c: c.hex, return_type=str)],
        required=True,
    )


class Product(Aggregate):
    title = String(max_length=50, required=True)
    palette = ValueObjectField(Palette)


@pytest.fixture
def product_repository(test_domain):
    test_domain.register(Palette)
    test_domain.register(Product)
    test_domain.init(traverse=False)

    provider = provider_adapter(test_domain, "default")
    test_domain.repository_for(Product)._dao
    provider._metadata.create_all(provider._engine)

    return test_domain.repository_for(Product)


@pytest.mark.sqlite
class TestCustomFieldInsideValueObjectAgainstSqlite:
    def test_custom_value_in_a_value_object_round_trips(
        self, product_repository, test_domain
    ):
        product = Product(title="lamp", palette=Palette(primary="#00ff00"))
        product_repository.add(product)

        rows = test_domain.databases["default"].raw(
            "SELECT palette_primary FROM product"
        )
        assert [row[0] for row in rows] == ["#00FF00"]

        assert product_repository.get(product.id).palette.primary == Color("#00FF00")


type Coupon = Annotated[
    CouponCode, field(converter=make_coupon, serializer=dump_coupon)
]


def coupon_from_stored(value: Any) -> CouponCode:
    if isinstance(value, datetime.date):
        value = value.day
    return make_coupon(f"SAVE{int(value)}")


def dump_coupon_amount(coupon: CouponCode) -> Decimal:
    return Decimal(coupon.number)


def dump_coupon_day(coupon: CouponCode) -> datetime.date:
    return datetime.date(2030, 1, coupon.number)


def dump_coupon_document(coupon: CouponCode) -> dict[str, Any]:
    return {"code": coupon.code}


def coupon_from_document(value: Any) -> CouponCode:
    return CouponCode(value["code"])


class CouponBox(ValueObject):
    coupon: CouponCode = field(converter=make_coupon, serializer=dump_coupon)


class CouponOrder(Aggregate):
    text: CouponCode = field(converter=make_coupon, serializer=dump_coupon)
    number: CouponCode = field(
        converter=coupon_from_stored, serializer=dump_coupon_number
    )
    amount: CouponCode = field(
        converter=coupon_from_stored, serializer=dump_coupon_amount
    )
    day: CouponCode = field(converter=coupon_from_stored, serializer=dump_coupon_day)
    document: CouponCode = field(
        converter=coupon_from_document, serializer=dump_coupon_document
    )
    box: CouponBox
    codes: list[Coupon]
    distinct: set[Coupon]
    by_name: dict[str, Coupon]


@pytest.fixture
def coupon_repository(test_domain):
    test_domain.register(CouponBox)
    test_domain.register(CouponOrder)
    test_domain.init(traverse=False)

    provider = provider_adapter(test_domain, "default")
    test_domain.repository_for(CouponOrder)._dao
    provider._metadata.create_all(provider._engine)

    return test_domain.repository_for(CouponOrder)


@pytest.fixture
def coupon_order(coupon_repository):
    code = CouponCode("SAVE10")
    order = CouponOrder(
        text=code,
        number=code,
        amount=code,
        day=code,
        document=code,
        box=CouponBox(coupon=code),
        codes=[code],
        distinct={code},
        by_name={"a": code},
    )
    coupon_repository.add(order)
    return order


@pytest.mark.sqlite
class TestConvertedFieldAgainstSqlite:
    """A field declared with ``field(converter=..., serializer=...)``."""

    def test_each_value_saves_and_reloads(self, coupon_repository, coupon_order):
        code = CouponCode("SAVE10")
        loaded = coupon_repository.get(coupon_order.id)
        for name in ("text", "number", "amount", "day", "document"):
            assert getattr(loaded, name) == code, name
        assert loaded.box.coupon == code
        assert loaded.codes == [code]
        assert loaded.distinct == {code}
        assert loaded.by_name == {"a": code}
        assert loaded.to_dict() == coupon_order.to_dict() | {
            "_version": loaded.to_dict()["_version"]
        }

    def test_the_columns_hold_the_serialized_values(self, test_domain, coupon_order):
        rows = test_domain.databases["default"].raw(
            "SELECT text, number, typeof(number), day, box_coupon FROM coupon_order"
        )
        assert [tuple(row) for row in rows] == [
            ("SAVE10", 10, "integer", "2030-01-10", "SAVE10")
        ]

    def test_an_integer_serializer_gives_an_integer_column(
        self, test_domain, coupon_repository
    ):
        rows = test_domain.databases["default"].raw(
            "SELECT name, type FROM pragma_table_info('coupon_order')"
        )
        types = {row[0]: row[1] for row in rows}
        assert types["number"] == "INTEGER"
        assert types["day"] == "DATE"
        assert types["document"] == "JSON"

    @pytest.mark.parametrize(
        "name", ["text", "number", "amount", "day", "document", "box__coupon"]
    )
    def test_a_filter_by_an_instance_finds_the_record(
        self, coupon_repository, coupon_order, name
    ):
        query = coupon_repository.query
        found = query.filter(**{name: CouponCode("SAVE10")}).all().items
        assert [order.id for order in found] == [coupon_order.id]
        assert query.filter(**{name: CouponCode("SAVE11")}).all().items == []
