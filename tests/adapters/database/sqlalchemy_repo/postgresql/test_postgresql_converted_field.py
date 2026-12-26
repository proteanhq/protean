"""Store, load and filter fields with a converter and a serializer on PostgreSQL."""

from dataclasses import dataclass
from typing import Annotated, Any

import pytest
from sqlalchemy.dialects import postgresql

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field
from tests.field.coupons import (
    CouponCode,
    dump_coupon_number,
    make_coupon_from_number,
)
from tests.shared import POSTGRES_URI, provider_adapter

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]

type NumberedCoupon = Annotated[
    CouponCode,
    field(converter=make_coupon_from_number, serializer=dump_coupon_number),
]


class NumberedBundle(Aggregate):
    first: NumberedCoupon
    codes: list[NumberedCoupon]
    distinct: set[NumberedCoupon]


@dataclass(frozen=True)
class Held:
    """Holds the value its serializer returns, and its ``repr`` gives the hash of a ``set`` item."""

    value: Any

    def __hash__(self) -> int:
        return hash(repr(self.value))


def dump_list(held: Held) -> list[Any]:
    return held.value


def dump_dict(held: Held) -> dict[str, Any]:
    return held.value


def dump_rows(held: Held) -> list[dict[str, Any]]:
    return held.value


def dump_either(held: Held) -> dict[str, Any] | list[Any]:
    return held.value


type Parts = Annotated[Held, field(converter=Held, serializer=dump_list)]
type Document = Annotated[Held, field(converter=Held, serializer=dump_dict)]
type Rows = Annotated[Held, field(converter=Held, serializer=dump_rows)]
type Either = Annotated[Held, field(converter=Held, serializer=dump_either)]


class JsonBundle(Aggregate):
    one: Either
    parts: list[Parts]
    documents: list[Document]
    rows: list[Rows]
    either: list[Either]
    distinct: set[Parts]


@pytest.fixture
def domain():
    domain = Domain(
        name="PostgresConvertedFields",
        config={
            "databases": {
                "default": {"provider": "postgresql", "database_uri": POSTGRES_URI}
            }
        },
    )
    domain.register(NumberedBundle)
    domain.register(JsonBundle)
    domain.init(traverse=False)

    with domain.domain_context():
        domain.setup_database()
        try:
            yield domain
        finally:
            domain.drop_database()
            domain.close()


@pytest.fixture
def bundle(domain):
    bundle = NumberedBundle(first=10, codes=[20, 10], distinct=[20, 10])
    domain.repository_for(NumberedBundle).add(bundle)
    return bundle


def test_an_integer_serializer_gives_integer_columns(domain, bundle):
    table = (
        provider_adapter(domain, "default").model_for(NumberedBundle).__table__.columns
    )
    types = {
        name: table[name].type.compile(dialect=postgresql.dialect())
        for name in ("first", "codes", "distinct")
    }
    assert types == {"first": "INTEGER", "codes": "INTEGER[]", "distinct": "INTEGER[]"}


def test_the_values_load_back(domain, bundle):
    loaded = domain.repository_for(NumberedBundle).get(bundle.id)
    assert loaded.first == CouponCode("SAVE10")
    assert loaded.codes == [CouponCode("SAVE20"), CouponCode("SAVE10")]
    assert loaded.distinct == {CouponCode("SAVE10"), CouponCode("SAVE20")}


@pytest.mark.parametrize("name", ["codes", "distinct"])
def test_a_filter_by_an_item_finds_the_record(domain, bundle, name):
    query = domain.repository_for(NumberedBundle).query
    held, other = CouponCode("SAVE20"), CouponCode("SAVE30")
    for lookup, match, miss in (
        ("any", held, other),
        ("contains", [held], [other]),
    ):
        found = query.filter(**{f"{name}__{lookup}": match}).all().items
        assert [item.id for item in found] == [bundle.id]
        assert query.filter(**{f"{name}__{lookup}": miss}).all().items == []


def test_items_stored_as_json_load_back_equal(domain):
    values = {
        "one": Held([1, {"a": 2}]),
        "parts": [Held([1, 2]), Held([3])],
        "documents": [Held({"a": 1}), Held({"b": [1]})],
        "rows": [Held([{"a": 1}]), Held([])],
        "either": [Held({"a": 1}), Held([1, "2"])],
        "distinct": {Held([1, 2]), Held([3])},
    }
    repo = domain.repository_for(JsonBundle)
    bundle = JsonBundle(**values)
    repo.add(bundle)
    loaded = repo.get(bundle.id)
    assert {name: getattr(loaded, name) for name in values} == values


@pytest.mark.parametrize("name", ["parts", "documents", "rows", "either", "distinct"])
def test_items_stored_as_json_take_a_json_column_and_no_lookup_by_item(domain, name):
    table = provider_adapter(domain, "default").model_for(JsonBundle).__table__.columns
    assert table[name].type.compile(dialect=postgresql.dialect()) == "JSON"
    query = domain.repository_for(JsonBundle).query
    for lookup, value in (("any", [1]), ("contains", [[1]]), ("overlap", [[1]])):
        with pytest.raises(NotImplementedError, match="the serializer of"):
            query.filter(**{f"{name}__{lookup}": value}).all()
