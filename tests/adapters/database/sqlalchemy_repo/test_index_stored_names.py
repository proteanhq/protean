"""An ``Index`` names attributes by domain name, and its DDL names columns."""

import pytest
import sqlalchemy as sa

from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    Entity,
    F,
    Index,
    Q,
    ValueObject,
)
from protean.adapters.database.sqlalchemy import render_index_ddl
from protean.exceptions import IncorrectUsageError
from protean.fields import field

pytestmark = pytest.mark.no_test_domain


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=50, default=None)


class Shipment(
    Aggregate,
    indexes=[
        Index("ship__city"),
        Index("name", "ship__city", desc=("ship__city",), name="ix_desc"),
        Index("name", include=("ship__city",), name="ix_include"),
        Index("name", where=Q(ship__city="Pune"), name="ix_where"),
    ],
):
    name: str | None = field(max_length=50, default=None)
    ship: Address | None = None


# A bare dialect name as a test id reads as the marker that needs its database,
# and rendering DDL needs none.
DIALECTS = [
    pytest.param(name, id=f"{name}-ddl")
    for name in ("sqlite", "postgresql", "mssql", "mysql")
]


@pytest.fixture
def shipping():
    domain = Domain(name="Shipping")
    yield domain
    domain.close()


def _ddl(domain, dialect, renamed=False):
    domain.register(Shipment)
    if renamed:

        class ShipmentModel(DatabaseModel, part_of=Shipment, database_type=dialect):
            name = sa.Column("full_name")
            ship_city = sa.Column("town")

        domain.register(ShipmentModel)
    domain.init(traverse=False)
    with domain.domain_context():
        return [
            statement.replace('"', "")
            .replace("[", "")
            .replace("]", "")
            .replace("`", "")
            for statement in render_index_ddl(Shipment, dialect)
        ]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_path_names_its_column_and_keeps_the_default_index_name(shipping, dialect):
    path, desc, _, _ = _ddl(shipping, dialect)

    assert "INDEX ix_shipment_ship_city ON shipment" in path
    assert path.count("ship_city") == 2
    assert "ship_city DESC" in desc
    assert "ship__city" not in path + desc


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_renaming_model_changes_the_column_and_keeps_the_index_name(
    shipping, dialect
):
    path, desc, _, _ = _ddl(shipping, dialect, renamed=True)

    assert "INDEX ix_shipment_ship_city ON shipment" in path
    assert path.count("town") == 1
    assert "full_name" in desc
    assert "town DESC" in desc


def _index_names(domain, element_cls, *others):
    for cls in (element_cls, *others):
        domain.register(cls)
    domain.init(traverse=False)
    with domain.domain_context():
        return [
            statement.split()[2]
            for statement in render_index_ddl(element_cls, "sqlite")
        ]


def test_a_field_with_two_underscores_keeps_them_in_the_index_name(shipping):
    class Gauge(Aggregate, indexes=[Index("level__in"), Index("level_in")]):
        level__in: int | None = None
        level_in: int | None = None

    assert _index_names(shipping, Gauge) == [
        "ix_gauge_level__in",
        "ix_gauge_level_in",
    ]


def test_a_path_with_the_default_name_of_a_via_link_keeps_its_index_name_apart(
    shipping,
):
    class Move(ValueObject):
        home_id: str | None = field(max_length=50, default=None)

    class ShipHome(Aggregate):
        crates: list["Crate"] = field(via="home_ref", default_factory=list)

    class Crate(
        Entity,
        part_of=ShipHome,
        indexes=[Index("ship__home_id"), Index("home_ref")],
    ):
        ship: Move | None = None

    assert _index_names(shipping, Crate, ShipHome) == [
        "ix_crate_ship_home_id",
        "ix_crate_home_ref",
    ]


@pytest.mark.parametrize(("renamed", "column"), [(False, "ship_city"), (True, "town")])
def test_include_and_where_name_the_column(shipping, renamed, column):
    _, _, include, where = _ddl(shipping, "postgresql", renamed)

    assert f"INCLUDE ({column})" in include
    assert f"WHERE {column} = 'Pune'" in where


def test_an_f_in_where_names_its_column(shipping):
    class Retry(
        Aggregate, indexes=[Index("tries", where=Q(tries__lt=F("cap")), name="ix_due")]
    ):
        tries: int = 0
        cap: int = 0

    class RetryModel(DatabaseModel, part_of=Retry, database_type="postgresql"):
        cap = sa.Column("max_tries")

    shipping.register(Retry)
    shipping.register(RetryModel)
    shipping.init(traverse=False)

    with shipping.domain_context():
        (ddl,) = render_index_ddl(Retry, "postgresql")
    assert ddl.endswith("WHERE tries < max_tries")


class TestRefusedNames:
    @pytest.mark.parametrize(
        ("index", "message"),
        [
            (Index("ship_city"), "takes the domain name: `ship__city`"),
            (Index("ship"), "one of its attributes: `ship__street`, `ship__city`"),
            (
                Index("code", include=("ship_city",)),
                "takes the domain name: `ship__city`",
            ),
            (
                Index("code", where=Q(code=F("ship_city"))),
                "takes the domain name: `ship__city`",
            ),
            (
                Index("code", where=Q(ship_city="Pune")),
                "takes the domain name: `ship__city`",
            ),
        ],
    )
    def test_a_stored_name_or_value_object_raises_at_init(
        self, shipping, index, message
    ):
        class Parcel(Aggregate, indexes=[index]):
            code: str | None = field(max_length=50, default=None)
            ship: Address | None = None

        shipping.register(Parcel)

        with pytest.raises(IncorrectUsageError, match=message):
            shipping.init(traverse=False)

    def test_a_parent_names_its_link(self, shipping):
        class Order(Aggregate):
            items: list["Item"] = field(default_factory=list)

        class Item(Entity, part_of=Order, indexes=[Index("order")]):
            label: str | None = field(max_length=20, default=None)

        shipping.register(Order)
        shipping.register(Item)

        with pytest.raises(IncorrectUsageError, match="names its link: `order_id`"):
            shipping.init(traverse=False)

    def test_the_max_length_check_reads_a_path(self, shipping):
        class Note(ValueObject):
            text: str = field()

        class Memo(Aggregate, indexes=[Index("note__text")]):
            note: Note | None = None

        shipping.register(Memo)

        with pytest.raises(IncorrectUsageError, match="max_length"):
            shipping.init(traverse=False)
