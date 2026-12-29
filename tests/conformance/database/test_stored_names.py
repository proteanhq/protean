"""Queries, sorts, writes and claims on fields a database model renames."""

import types
import warnings

import pytest
import sqlalchemy as sa

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    F,
    Index,
    ValueObject,
    invariant,
)
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ValidationError
from protean.fields import HasMany, Reference, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.port.dao import HoldBack
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q
from tests.shared import provider_adapter


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=50, default=None)


class Shipment(Aggregate):
    name: str | None = field(max_length=50, default=None)
    status: str = field(max_length=20, default="ready")
    retries: int = 0
    cap: int = 0
    ship: Address | None = None


SHIPMENT_RENAMES = {
    "name": "full_name",
    "status": "state_col",
    "retries": "retry_count",
    "cap": "max_retries",
    "ship_city": "town",
}


class Zone(ValueObject):
    street: str = field(max_length=50)
    kind: str = field(max_length=20, default="home")


class Spare(ValueObject):
    city: str | None = field(max_length=50, default=None)
    kind: str | None = field(max_length=20, default=None)


class Kiosk(Aggregate):
    status: str = field(max_length=20, default="ready")
    tax: int = 0
    zone: ValueObjectField(Zone)
    spare: Spare | None = None

    @invariant.post
    def closed_kiosk_pays_no_tax(self):
        if self.status == "closed" and self.tax:
            raise ValidationError({"tax": ["is not zero"]})


class Locker(Aggregate, indexes=[Index("rank", unique=True)]):
    code: str = field(identifier=True, max_length=20)
    status: str = field(max_length=20, default="ready")
    rank: int = 0


class Order(Aggregate):
    label: str | None = field(max_length=50, default=None)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    sku: str | None = field(max_length=50, default=None)


class Parcel(Aggregate):
    ship: Address | None = None


class Member(Aggregate):
    email: str | None = field(max_length=50, unique=True, default=None)


class Depot(Aggregate, indexes=[Index("ship__city", unique=True)]):
    ship: Address | None = None


class Invoice(Aggregate):
    label: str | None = field(max_length=50, default=None)
    items = HasMany("InvoiceLine", via="parent_order_id")


class InvoiceLine(Entity, part_of=Invoice):
    sku: str | None = field(max_length=50, default=None)
    invoice = Reference(Invoice, referenced_as="parent_order_id")


class Basket(Aggregate):
    code: String(identifier=True, max_length=20, referenced_as="ref")
    lines: list["BasketLine"] = field(default_factory=list)


class BasketLine(Entity, part_of=Basket):
    sku: str | None = field(max_length=50, default=None)


class Note(Aggregate):
    text: str | None = field(max_length=50, default=None)
    basket = Reference(Basket)


class Employer(Aggregate):
    label: str | None = field(max_length=50, default=None)


class Person(Aggregate):
    label: str | None = field(max_length=50, default=None)
    jobs: list["Job"] = field(default_factory=list)


class Job(Entity, part_of=Person):
    title: str | None = field(max_length=50, default=None)
    employer = Reference(Employer)


def _register_renamed(domain, element, renames):
    """Register ``element`` with a database model in the rename form of the adapter under test."""
    database_type = provider_adapter(domain, "default").__class__.database_type
    if database_type in ("memory", "elasticsearch"):
        body = dict(renames)
    else:
        body = {name: sa.Column(stored) for name, stored in renames.items()}
    model = types.new_class(
        f"{element.__name__}Model",
        (DatabaseModel,),
        {
            "part_of": element,
            "database_type": database_type,
            "schema_name": f"renamed_{element.__name__.lower()}",
        },
        lambda namespace: namespace.update(body),
    )
    domain.register(element)
    domain.register(model)


def _names(result):
    return [item.name for item in result.items]


@pytest.fixture
def dao(test_domain, db):
    """Return the DAO of three stored shipments, whose model renames five attributes."""
    dao = test_domain.repository_for(Shipment)._dao
    for name, city, retries in (("Ann", "Pune", 1), ("Bob", "Mumbai", 5)):
        dao.create(
            id=name.lower(),
            name=name,
            retries=retries,
            cap=3,
            ship=Address(street=f"1 {name} St", city=city),
        )
    dao.create(id="cid", name="Cid", retries=2, cap=3)
    return dao


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestRenamedFields:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register_renamed(test_domain, Shipment, SHIPMENT_RENAMES)

    def test_the_model_stores_each_renamed_attribute_under_its_new_name(self, dao):
        stored = dao.database_model_cls.stored_names()

        assert stored["name"] == "full_name"
        assert stored["ship__city"] == "town"
        assert stored["ship__street"] == "ship_street"

    def test_a_record_loads_with_its_values(self, dao):
        ann = dao.get("ann")

        assert ann.name == "Ann"
        assert ann.retries == 1
        assert ann.ship == Address(street="1 Ann St", city="Pune")

    def test_filter_and_exclude(self, dao):
        assert _names(dao.query.filter(name="Ann").all()) == ["Ann"]
        assert _names(dao.query.exclude(name="Bob").order_by("name").all()) == [
            "Ann",
            "Cid",
        ]
        assert _names(dao.query.filter(name__in=["Ann", "Cid"]).order_by("name")) == [
            "Ann",
            "Cid",
        ]

    def test_find_by_and_exists(self, dao):
        assert dao.find_by(name="Bob").id == "bob"
        assert dao.exists({"id": "cid"}, name="Bob") is True
        assert dao.exists({"id": "bob"}, name="Bob") is False

    def test_positional_negated_and_joined_q(self, dao):
        query = dao.query.order_by("name")

        assert _names(query.filter(Q(name="Ann"))) == ["Ann"]
        assert _names(query.filter(~Q(name="Bob"))) == ["Ann", "Cid"]
        assert _names(query.filter(Q(name="Ann") | Q(name="Cid"))) == ["Ann", "Cid"]

    def test_order_by(self, dao):
        assert _names(dao.query.order_by("-name").all()) == ["Cid", "Bob", "Ann"]
        assert _names(dao.query.order_by("retries").all()) == ["Ann", "Cid", "Bob"]

    def test_a_path_filters_and_sorts_on_one_attribute(self, dao):
        assert _names(dao.query.filter(ship__city="Pune").all()) == ["Ann"]
        assert _names(dao.query.filter(ship__city__contains="Pu").all()) == ["Ann"]
        assert _names(
            dao.query.filter(name__in=["Ann", "Bob"]).order_by("-ship__city").all()
        ) == ["Ann", "Bob"]

    def test_only_keys_each_record_by_domain_name(self, dao):
        record = dao.query.filter(name="Ann").only("name", "ship__city").all().first

        assert record.name == "Ann"
        assert record["ship__city"] == "Pune"
        assert "full_name" not in record
        assert "ship_city" not in record
        assert "town" not in record

    def test_only_reads_the_version(self, dao):
        # A claim advances the stored version, from the -1 ``create()`` stored.
        dao.claim(Q(name="Ann"), {"status": "claimed"}, limit=1)

        record = dao.query.filter(name="Ann").only("_version").all().first

        assert record["_version"] == 0

    def test_count_update_all_and_delete_all(self, dao):
        assert dao.count(Q(name="Ann")) == 1
        assert dao.update_all(Q(name="Ann"), {"name": "Ann B"}) == 1
        assert dao.get("ann").name == "Ann B"
        assert dao.count(Q(name="Ann")) == 0
        assert dao.delete_all(Q(name="Ann B")) == 1
        assert _names(dao.query.order_by("name").all()) == ["Bob", "Cid"]

    def test_update_all_through_a_path_writes_one_attribute(self, dao):
        assert dao.update_all(Q(ship__city="Pune"), {"ship__city": "Delhi"}) == 1

        assert dao.get("ann").ship == Address(street="1 Ann St", city="Delhi")
        assert dao.get("bob").ship == Address(street="1 Bob St", city="Mumbai")

    @pytest.mark.parametrize(
        ("name", "replacement"),
        [
            ("full_name", "`name`"),
            ("town", "`ship__city`"),
            ("ship_city", "`ship__city`"),
            ("ship", "`ship__street`, `ship__city`"),
        ],
    )
    def test_any_other_name_raises_and_the_message_gives_the_name(
        self, dao, name, replacement
    ):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            for call in (
                lambda: dao.query.filter(**{name: "Pune"}),
                lambda: dao.query.exclude(**{name: "Pune"}),
                lambda: dao.query.filter(Q(**{name: "Pune"})),
                lambda: dao.query.order_by(name),
                lambda: dao.query.only(name),
                lambda: dao.count(Q(**{name: "Pune"})),
                lambda: dao.update_all(Q(**{name: "Pune"}), {"name": "x"}),
                lambda: dao.update_all(Q(name="Ann"), {name: "x"}),
                lambda: dao.delete_all(Q(**{name: "Pune"})),
            ):
                with pytest.raises(KeyError) as err:
                    call()
                assert replacement in err.value.args[0]

        assert [w for w in caught if issubclass(w.category, DeprecationWarning)] == []
        assert dao.get("ann").name == "Ann"
        assert dao.count(Q()) == 3

    @pytest.mark.parametrize(
        ("order_by", "left"),
        [("-name", ["Ann", "Bob"]), ("ship__city", ["Ann", "Cid"])],
    )
    def test_delete_top_sorts_by_a_renamed_field_and_by_a_path(
        self, dao, order_by, left
    ):
        # A row with no city sorts first on some databases, so it is left out.
        criteria = Q(name__in=["Ann", "Bob"]) if order_by == "ship__city" else Q()

        assert dao.delete_top(criteria, limit=1, order_by=order_by) == 1

        assert _names(dao.query.order_by("name").all()) == left

    @pytest.mark.parametrize("limit", [0, 10])
    def test_delete_top_refuses_a_stored_name_at_any_limit(self, dao, limit):
        for criteria, order_by in ((Q(full_name="Ann"), None), (Q(), "full_name")):
            with pytest.raises(KeyError, match="takes the domain name: `name`"):
                dao.delete_top(criteria, limit=limit, order_by=order_by)

        assert dao.count(Q()) == 3

    def test_f_compares_with_a_renamed_field(self, test_domain, dao):
        database_type = provider_adapter(test_domain, "default").database_type
        query = dao.query.filter(retries__lt=F("cap")).order_by("name")

        if database_type == "elasticsearch":
            with pytest.raises(NotImplementedError):
                query.all()
        else:
            assert _names(query.all()) == ["Ann", "Cid"]

    def test_f_refuses_a_stored_name(self, dao):
        with pytest.raises(KeyError, match="takes the domain name: `cap`"):
            dao.query.filter(retries__lt=F("max_retries"))


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestClaim:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register_renamed(test_domain, Shipment, SHIPMENT_RENAMES)

    def test_a_claim_on_a_renamed_field(self, dao):
        dao.update_all(Q(name__in=["Bob", "Cid"]), {"status": "done"})

        claimed = dao.claim(
            Q(status="ready"), {"status": "claimed"}, limit=10, order_by="status"
        )

        assert [(row.id, row.status) for row in claimed] == [("ann", "claimed")]
        assert dao.get("ann").status == "claimed"
        assert dao.get("bob").status == "done"

    def test_a_claim_through_a_path_keeps_the_other_attributes(self, dao):
        claimed = dao.claim(Q(ship__city="Pune"), {"ship__city": "Delhi"}, limit=1)

        delhi = Address(street="1 Ann St", city="Delhi")
        assert [(row.id, row.ship) for row in claimed] == [("ann", delhi)]
        assert dao.get("ann").ship == delhi

    def test_a_claim_through_a_path_fills_an_unset_value_object(self, dao):
        claimed = dao.claim(Q(name="Cid"), {"ship__city": "Delhi"}, limit=1)

        assert [row.ship for row in claimed] == [Address(city="Delhi")]
        assert dao.get("cid").ship == Address(city="Delhi")

    def test_a_hold_back_takes_domain_names(self, dao):
        dao.create(id="dan", name="Ann", retries=0, cap=3)
        hold_back = HoldBack(
            group_by=("name",),
            applies=Q(name__isnull=False),
            holds=Q(status__in=["ready", "claimed"]),
            order=("retries", "id"),
            lane_of=lambda row: 0,
        )

        claimed = dao.claim(
            Q(status="ready", id__in=["ann", "bob"]),
            {"status": "claimed"},
            limit=10,
            order_by="name",
            hold_back=hold_back,
        )

        # The row "dan" is earlier in the group "Ann", and this claim leaves it out.
        assert [row.id for row in claimed] == ["bob"]

    def test_a_claim_of_two_paths_into_one_value_object_sets_both(self, dao):
        claimed = dao.claim(
            Q(name="Ann"), {"ship__city": "Delhi", "ship__street": "9 New St"}, limit=1
        )

        moved = Address(street="9 New St", city="Delhi")
        assert [row.ship for row in claimed] == [moved]
        assert dao.get("ann").ship == moved

    def test_a_hold_back_groups_by_a_path(self, dao):
        dao.create(id="dan", name="Dan", retries=0, cap=3, ship=Address(city="Pune"))
        hold_back = HoldBack(
            group_by=("ship__city",),
            applies=Q(ship__city__isnull=False),
            holds=Q(status__in=["ready", "claimed"]),
            order=("retries", "id"),
            lane_of=lambda row: 0,
        )

        claimed = dao.claim(
            Q(status="ready", id__in=["ann", "bob"]),
            {"status": "claimed"},
            limit=10,
            order_by="name",
            hold_back=hold_back,
        )

        # The row "dan" is earlier in the group "Pune", and this claim leaves it out.
        assert [row.id for row in claimed] == ["bob"]

    @pytest.mark.parametrize("status", ["ready", "absent"])
    @pytest.mark.parametrize(
        "changes",
        [
            {"group_by": ("state_col",)},
            {"applies": Q(state_col="ready")},
            {"holds": Q(state_col="ready")},
            {"order": ("state_col",)},
            {"lanes": (Q(state_col="ready"),)},
        ],
        ids=lambda changes: next(iter(changes)),
    )
    def test_a_stored_name_in_a_hold_back_raises(self, dao, status, changes):
        parts = {
            "group_by": ("name",),
            "applies": Q(name__isnull=False),
            "holds": Q(status="ready"),
            "order": ("retries",),
            "lane_of": lambda row: 0,
        }

        with pytest.raises(KeyError, match="takes the domain name: `status`"):
            dao.claim(
                Q(status=status),
                {"status": "claimed"},
                limit=10,
                hold_back=HoldBack(**{**parts, **changes}),
            )

        assert dao.count(Q(status="ready")) == 3

    @pytest.mark.parametrize("limit", [0, 10])
    @pytest.mark.parametrize("status", ["ready", "absent"])
    def test_a_stored_name_raises_with_and_without_a_matching_row(
        self, dao, status, limit
    ):
        ready = Q(status=status)
        for criteria, values, order_by in (
            (Q(state_col=status), {"status": "claimed"}, "status"),
            (ready, {"state_col": "claimed"}, "status"),
            (ready, {"status": "claimed"}, "state_col"),
        ):
            with pytest.raises(KeyError, match="takes the domain name: `status`"):
                dao.claim(criteria, values, limit=limit, order_by=order_by)

        assert dao.count(Q(status="ready")) == 3


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestClaimedState:
    """A claim returns what a later load gives, and a refused claim changes no row."""

    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        for element in (Kiosk, Zone, Spare):
            test_domain.register(element)
        test_domain.init(traverse=False)

    @pytest.fixture
    def kiosks(self, test_domain, db):
        dao = test_domain.repository_for(Kiosk)._dao
        dao.create(id="k1", tax=5)
        return dao

    def test_an_attribute_the_claim_leaves_out_of_an_unset_value_object_is_none(
        self, kiosks
    ):
        (claimed,) = kiosks.claim(Q(id="k1"), {"spare__city": "Pune"}, limit=1)

        assert claimed.spare == Spare(city="Pune", kind=None)
        assert kiosks.get("k1").spare == claimed.spare

    @pytest.mark.parametrize(
        ("values", "errors"),
        [
            (
                {"zone__kind": "work"},
                {"zone.street": ["Input should be a valid string"]},
            ),
            # A load refuses ``None`` for an attribute with a default too.
            (
                {"zone__street": "1 Main St"},
                {"zone.kind": ["Input should be a valid string"]},
            ),
            ({"status": "closed"}, {"tax": ["is not zero"]}),
        ],
        ids=["required attribute", "attribute with a default", "invariant"],
    )
    def test_a_refused_claim_raises_and_leaves_the_row(self, kiosks, values, errors):
        with pytest.raises(ValidationError) as err:
            kiosks.claim(Q(id="k1"), values, limit=1)

        assert err.value.messages == errors
        stored = kiosks.get("k1")
        assert (stored.status, stored.zone, stored._version) == ("ready", None, -1)

    def test_a_refusal_caught_inside_a_unit_of_work_commits_no_claim(self, kiosks):
        with UnitOfWork():
            kiosks.create(id="k2", tax=1)
            with pytest.raises(ValidationError):
                kiosks.claim(Q(id="k1"), {"status": "closed"}, limit=1)

        stored = kiosks.get("k1")
        assert (stored.status, stored._version) == ("ready", -1)
        assert kiosks.get("k2").tax == 1

    def test_a_claim_of_two_fields_checks_the_invariant_once_both_are_set(self, kiosks):
        (claimed,) = kiosks.claim(Q(id="k1"), {"status": "closed", "tax": 0}, limit=1)

        assert (claimed.status, claimed.tax) == ("closed", 0)
        assert kiosks.get("k1").status == "closed"

    def test_a_claimed_entity_saves(self, test_domain, kiosks):
        (claimed,) = kiosks.claim(Q(id="k1"), {"tax": 7}, limit=1)
        claimed.tax = 8
        test_domain.repository_for(Kiosk).add(claimed)

        assert kiosks.get("k1").tax == 8


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestRenamedIdentifier:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register_renamed(test_domain, Locker, {"code": "locker_ref"})

    @pytest.fixture
    def lockers(self, test_domain, db):
        dao = test_domain.repository_for(Locker)._dao
        for rank, code in enumerate(("a1", "b2", "c3")):
            dao.create(code=code, rank=rank)
        return dao

    @staticmethod
    def _codes(lockers):
        return [row.code for row in lockers.query.order_by("rank").all().items]

    def test_the_model_stores_the_identifier_under_its_new_name(self, lockers):
        assert lockers.database_model_cls.stored_names()["code"] == "locker_ref"
        assert self._codes(lockers) == ["a1", "b2", "c3"]

    def test_get_and_update(self, test_domain, lockers):
        locker = lockers.get("b2")
        locker.status = "broken"
        test_domain.repository_for(Locker).add(locker)

        assert lockers.get("b2").status == "broken"
        assert lockers.get("a1").status == "ready"

    def test_delete_top(self, lockers):
        assert lockers.delete_top(Q(status="ready"), limit=2, order_by="rank") == 2

        assert self._codes(lockers) == ["c3"]

    def test_claim(self, lockers):
        claimed = lockers.claim(
            Q(status="ready"), {"status": "claimed"}, limit=2, order_by="rank"
        )

        assert [(row.code, row.status) for row in claimed] == [
            ("a1", "claimed"),
            ("b2", "claimed"),
        ]
        assert lockers.get("a1").status == "claimed"
        assert lockers.get("c3").status == "ready"

    def test_save_if_absent(self, lockers):
        assert lockers.save_if_absent(Locker(code="d4", rank=0)) is None
        assert lockers.save_if_absent(Locker(code="d4", rank=9)).code == "d4"

        assert self._codes(lockers) == ["a1", "b2", "c3", "d4"]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestLinks:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register_renamed(test_domain, Order, {"label": "title"})
        _register_renamed(test_domain, OrderItem, {"order_id": "order_ref"})
        test_domain.register(Invoice)
        for element in (
            InvoiceLine,
            Basket,
            BasketLine,
            Note,
            Employer,
            Person,
            Job,
        ):
            test_domain.register(element)
        test_domain.init(traverse=False)

    def test_a_renamed_link_loads_and_filters_the_children(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(label="first", items=[OrderItem(sku="a"), OrderItem(sku="b")])
        repo.add(order)
        repo.add(Order(label="second", items=[OrderItem(sku="c")]))

        items = test_domain.repository_for(OrderItem)._dao
        assert items.database_model_cls.stored_names()["order_id"] == "order_ref"
        loaded = repo.get(order.id)
        assert sorted(item.sku for item in loaded.items) == ["a", "b"]
        assert [item.order.id for item in loaded.items] == [order.id] * 2
        found = items.query.filter(order_id=order.id).all().items
        assert sorted(item.sku for item in found) == ["a", "b"]
        with pytest.raises(KeyError, match="a query names its link: `order_id`"):
            items.query.filter(order=order.id)
        with pytest.raises(KeyError, match="takes the domain name: `order_id`"):
            items.query.filter(order_ref=order.id)

    def test_via_and_referenced_as_name_one_stored_link(self, test_domain):
        repo = test_domain.repository_for(Invoice)
        invoice = Invoice(
            label="first", items=[InvoiceLine(sku="a"), InvoiceLine(sku="b")]
        )
        repo.add(invoice)

        assert sorted(item.sku for item in repo.get(invoice.id).items) == ["a", "b"]
        lines = test_domain.repository_for(InvoiceLine)._dao
        found = lines.query.filter(invoice_id=invoice.id).all().items
        assert sorted(item.sku for item in found) == ["a", "b"]
        with pytest.raises(KeyError, match="takes the domain name: `invoice_id`"):
            lines.query.filter(parent_order_id=invoice.id)

    def test_an_annotated_child_links_to_an_identifier_with_referenced_as(
        self, test_domain
    ):
        repo = test_domain.repository_for(Basket)
        repo.add(Basket(code="b1", lines=[BasketLine(sku="a")]))
        repo.add(Basket(code="b2", lines=[BasketLine(sku="b")]))

        assert [line.sku for line in repo.get("b1").lines] == ["a"]
        lines = test_domain.repository_for(BasketLine)._dao
        (line,) = lines.query.filter(basket_id="b2").all().items
        assert line.sku == "b"
        with pytest.raises(KeyError, match="`basket_ref`"):
            lines.query.filter(basket_ref="b2")

    def test_a_reference_reads_an_identifier_with_referenced_as(self, test_domain):
        basket = Basket(code="b1")
        test_domain.repository_for(Basket).add(basket)
        repo = test_domain.repository_for(Note)
        repo.add(Note(id="n1", text="fragile", basket=basket))

        note = repo.get("n1")
        assert note.basket_ref == "b1"
        assert note.basket.code == "b1"
        (found,) = repo.query.filter(basket_ref="b1").all().items
        assert found.text == "fragile"

    def test_a_child_with_a_reference_to_another_class_keeps_its_parent_link(
        self, test_domain
    ):
        employer = Employer(label="Acme")
        test_domain.repository_for(Employer).add(employer)
        repo = test_domain.repository_for(Person)
        person = Person(label="Ann", jobs=[Job(title="Chef", employer=employer)])
        repo.add(person)

        (job,) = repo.get(person.id).jobs
        assert job.title == "Chef"
        assert job.employer.label == "Acme"
        jobs = test_domain.repository_for(Job)._dao
        for link in ({"person_id": person.id}, {"employer_id": employer.id}):
            assert [j.title for j in jobs.query.filter(**link).all().items] == ["Chef"]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestUniqueness:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        _register_renamed(test_domain, Member, {"email": "email_address"})
        _register_renamed(test_domain, Depot, {"ship_city": "town"})

    def test_a_renamed_unique_field_refuses_a_duplicate(self, test_domain):
        repo = test_domain.repository_for(Member)
        repo.add(Member(email="ann@example.com"))

        with pytest.raises(ValidationError) as err:
            repo.add(Member(email="ann@example.com"))

        assert err.value.messages == {
            "email": ["Member with email 'ann@example.com' is already present."]
        }

    def test_save_if_absent_skips_a_duplicate_on_a_unique_path(self, test_domain):
        dao = test_domain.repository_for(Depot)._dao

        assert dao.save_if_absent(Depot(ship=Address(street="1", city="Pune")))
        assert dao.save_if_absent(Depot(ship=Address(street="2", city="Pune"))) is None
        assert dao.save_if_absent(Depot(ship=Address(street="3", city="Delhi")))
        assert dao.count(Q()) == 2


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestDefaultStoredNames:
    """An element with no database model takes the same names."""

    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Parcel)

    def test_a_flattened_name_raises_and_a_path_matches(self, test_domain):
        repo = test_domain.repository_for(Parcel)
        repo.add(Parcel(id="p1", ship=Address(street="1 Main", city="Pune")))

        found = repo.query.filter(ship__city="Pune").all().items
        assert [parcel.id for parcel in found] == ["p1"]
        with pytest.raises(KeyError, match="takes the domain name: `ship__city`"):
            repo.query.filter(ship_city="Pune")
