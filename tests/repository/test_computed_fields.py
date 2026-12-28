"""Each database stores a ``@computed`` value, and a load computes it again."""

from decimal import Decimal
from typing import Annotated

import pytest

from protean import Aggregate, Entity, Projection, Q, ValueObject
from protean.exceptions import ObjectNotFoundError, ValidationError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import computed, field

type Amount = Annotated[Decimal, field(precision=19, scale=4)]


class Money(ValueObject):
    amount: int = 0

    @computed
    def doubled(self) -> int:
        return self.amount * 2


class Address(ValueObject):
    city: str = field(max_length=50)
    line: str = field(max_length=50)


class OrderItem(Entity, part_of="Order"):
    price: int

    @computed
    def with_tax(self) -> int:
        return self.price + 1


class Order(Aggregate):
    city: str = field(max_length=50)
    items: list[OrderItem] = field(default_factory=list)
    price: Money | None = None

    @computed
    def total(self) -> int:
        return sum(item.price for item in self.items)

    @computed
    def average(self) -> Amount:
        return Decimal(self.total) / max(len(self.items), 1)

    @computed
    def biggest(self) -> int | None:
        return max((item.price for item in self.items), default=None)

    @computed
    def ship_to(self) -> Address:
        return Address(city=self.city, line=f"{len(self.items)} items")


class Plate(ValueObject):
    number: int

    @computed
    def shown(self) -> int:
        return self.number * 10


class Car(Aggregate):
    plate = ValueObjectField(Plate, unique=True)


class Badge(ValueObject):
    @computed
    def label(self) -> str:
        return "member"


class Member(Aggregate):
    badge: Badge | None = None
    pin = ValueObjectField(Badge)


class Holder(Aggregate):
    badge = ValueObjectField(Badge, unique=True)


class Wallet(Aggregate):
    listed: list[Money] = field(default_factory=list)
    unique: set[Money] = field(default_factory=set)
    named: dict[str, Money] = field(default_factory=dict)


class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    paid: int
    due: int

    @computed
    def balance(self) -> int:
        return self.due - self.paid


@pytest.fixture
def db_config(request, db_config, tmp_path):
    # The ``--sqlite`` option enables the SQLite tests but leaves ``--db`` on memory.
    if request.node.get_closest_marker("sqlite") is None:
        return db_config
    return {
        "provider": "sqlite",
        "database_uri": f"sqlite:///{tmp_path / 'computed.db'}",
    }


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (
        Money,
        Address,
        Order,
        OrderItem,
        Plate,
        Car,
        Badge,
        Member,
        Holder,
        Wallet,
        OrderSummary,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def repo(test_domain):
    return test_domain.repository_for(Order)


def _saved(repo, *prices: int) -> Order:
    order = Order(
        city="Pune",
        items=[OrderItem(price=price) for price in prices],
        price=Money(amount=5),
    )
    repo.add(order)
    return order


@pytest.mark.basic_storage
@pytest.mark.usefixtures("db")
class TestEveryDatabase:
    def test_a_query_reads_the_stored_values(self, test_domain, repo):
        order = _saved(repo, 10, 5)

        for stored in (
            {"total": 15},
            {"biggest": 10},
            {"ship_to__city": "Pune"},
            {"ship_to__line": "2 items"},
            {"price__doubled": 10},
        ):
            assert [found.id for found in repo.query.filter(**stored).all()] == [
                order.id
            ], stored
        assert repo.query.filter(total=1).all().total == 0

    def test_a_load_computes_the_values(self, repo):
        loaded = repo.get(_saved(repo, 10, 5).id)

        assert loaded.total == 15
        assert loaded.biggest == 10
        assert loaded.ship_to == Address(city="Pune", line="2 items")
        assert loaded.price.doubled == 10
        assert sorted(item.with_tax for item in loaded.items) == [6, 11]

    def test_an_update_stores_the_new_values(self, repo):
        order = repo.get(_saved(repo, 10).id)
        order.add_items(OrderItem(price=7))
        order.price = Money(amount=6)
        repo.add(order)

        assert [o.id for o in repo.query.filter(total=17).all()] == [order.id]
        assert [o.id for o in repo.query.filter(price__doubled=12).all()] == [order.id]
        assert repo.get(order.id).total == 17

    def test_an_edit_of_one_child_stores_the_new_parent_value(self, repo):
        order = repo.get(_saved(repo, 10).id)
        order.items[0].price = 30
        repo.add(order)

        assert [o.id for o in repo.query.filter(total=30).all()] == [order.id]

    def test_a_removed_child_stores_the_new_parent_value(self, repo):
        order = repo.get(_saved(repo, 10, 5).id)
        [ten] = [item for item in order.items if item.price == 10]
        order.remove_items(ten)
        repo.add(order)

        assert [o.id for o in repo.query.filter(total=5).all()] == [order.id]

    def test_a_stored_value_never_reaches_the_object(self, repo):
        order = _saved(repo, 10)
        repo._dao.update_all(
            Q(id=order.id),
            {"total": 999, "price__doubled": 999, "ship_to__city": "Delhi"},
        )
        assert repo.query.filter(total=999).all().total == 1

        loaded = repo.get(order.id)

        assert loaded.total == 10
        assert loaded.price.doubled == 10
        assert loaded.ship_to.city == "Pune"

    def test_a_unique_value_object_ignores_its_stored_computed_value(self, test_domain):
        plates = test_domain.repository_for(Car)
        plates.add(Car(plate=Plate(number=7)))
        plates._dao.update_all(Q(plate__number=7), {"plate__shown": 999})

        with pytest.raises(ValidationError) as exc:
            plates.add(Car(plate=Plate(number=7)))

        assert "plate" in str(exc.value.messages)
        assert plates.query.all().total == 1

    def test_a_value_object_with_only_computed_fields_loads(self, test_domain):
        members = test_domain.repository_for(Member)
        with_badges = Member(badge=Badge(), pin=Badge())
        without = Member()
        members.add(with_badges)
        members.add(without)

        loaded = members.get(with_badges.id)
        assert (loaded.badge, loaded.pin) == (Badge(), Badge())
        assert loaded.badge.label == "member"
        absent = members.get(without.id)
        assert (absent.badge, absent.pin) == (None, None)

    def test_a_unique_value_object_with_only_computed_fields(self, test_domain):
        holders = test_domain.repository_for(Holder)
        holders.add(Holder())
        holders.add(Holder(badge=Badge()))

        with pytest.raises(ValidationError) as exc:
            holders.add(Holder(badge=Badge()))

        assert "badge" in str(exc.value.messages)
        assert holders.query.all().total == 2

    def test_an_absent_value_object_loads_as_none(self, repo):
        order = Order(city="Pune")
        repo.add(order)

        loaded = repo.get(order.id)

        assert loaded.price is None
        assert loaded.biggest is None
        assert repo.query.filter(biggest__isnull=True).all().total == 1

    def test_a_failing_formula_saves_nothing(self, repo, monkeypatch):
        monkeypatch.setattr(Order.total, "method", lambda self: self.missing)
        order = Order(city="Pune")

        with pytest.raises(AttributeError, match="missing"):
            repo.add(order)

        monkeypatch.undo()
        with pytest.raises(ObjectNotFoundError):
            repo.get(order.id)

    def test_a_claim_computes_the_value_objects_again(self, repo):
        order = _saved(repo, 10)

        [claimed] = repo._dao.claim(Q(id=order.id), {"city": "Delhi"}, limit=1)

        assert claimed.ship_to.city == "Delhi"
        assert claimed.price == Money(amount=5)

    def test_a_projection(self, test_domain):
        summaries = test_domain.repository_for(OrderSummary)
        summaries.add(OrderSummary(order_id="1", paid=3, due=10))

        [found] = summaries.query.filter(balance=7).all().items

        assert found.balance == 7


@pytest.mark.basic_storage
@pytest.mark.usefixtures("db")
@pytest.mark.parametrize("write", ["update_all", "claim"])
def test_a_write_of_named_fields_keeps_the_stored_value_until_a_save(
    test_domain, write
):
    summaries = test_domain.repository_for(OrderSummary)
    summaries.add(OrderSummary(order_id="1", paid=3, due=10))

    if write == "update_all":
        summaries._dao.update_all(Q(paid=3), {"paid": 4})
    else:
        [claimed] = summaries._dao.claim(Q(paid=3), {"paid": 4}, limit=1)
        assert claimed.balance == 6

    loaded = summaries.get("1")
    assert loaded.balance == 6
    assert summaries.query.filter(balance=6).all().total == 0
    assert summaries.query.filter(balance=7).all().total == 1

    loaded.due = 12
    summaries.add(loaded)
    assert summaries.query.filter(balance=8).all().total == 1
    assert summaries.query.filter(balance=7).all().total == 0


@pytest.mark.sqlite
@pytest.mark.usefixtures("db")
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("listed", [Money(amount=5)]),
        ("unique", {Money(amount=5)}),
        ("named", {"a": Money(amount=5)}),
    ],
)
def test_a_collection_filter_misses_a_row_saved_before_a_formula_edit(
    test_domain, monkeypatch, name, value
):
    wallets = test_domain.repository_for(Wallet)
    wallets.add(Wallet(**{name: value}))
    filters = ({name: value}, {f"{name}__in": [value]})
    assert [wallets.query.filter(**f).all().total for f in filters] == [1, 1]

    monkeypatch.setattr(Money.doubled, "method", lambda self: self.amount * 3)

    assert [wallets.query.filter(**f).all().total for f in filters] == [0, 0]


@pytest.mark.sqlite
@pytest.mark.usefixtures("db")
def test_a_sql_column_has_the_return_type(repo):
    from protean.adapters.database.sqlalchemy import _DecimalText

    columns = repo._dao.database_model_cls.__table__.columns
    types = {
        name: (columns[name].type.python_type, columns[name].nullable)
        for name in ("total", "biggest", "ship_to_city", "price_doubled")
    }

    assert types == {
        "total": (int, True),
        "biggest": (int, True),
        "ship_to_city": (str, True),
        "price_doubled": (int, True),
    }
    assert isinstance(columns["average"].type, _DecimalText)
