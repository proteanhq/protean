"""The unique value object cases that SQLite and PostgreSQL both run."""

from decimal import Decimal as D
from enum import Enum
from typing import Any
from unittest import mock
from uuid import uuid4

import pytest
import sqlalchemy as sa
from pydantic import field_validator

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    Projection,
    UnitOfWork,
    ValueObject,
)
from protean.exceptions import (
    IncorrectUsageError,
    TransactionError,
    ValidationError,
)
from protean.fields import (
    Custom,
    Decimal,
    Dict,
    Float,
    HasMany,
    Identifier,
    Integer,
    String,
    field,
)
from protean.fields import ValueObject as ValueObjectField
from protean.fields.unique_value import unique_digest
from protean.infra import dao_write
from protean.utils.query import Q
from tests.shared import provider_adapter


class Phone(ValueObject):
    country_code: String(max_length=4)
    number: String(max_length=15)


class Point(ValueObject):
    x: Float()
    y: Float(default=5.0)


class Pin(ValueObject):
    label: String(max_length=20)
    point: Point | None = None


class Price(ValueObject):
    amount: Decimal()
    currency: String(max_length=3)


class Offer(ValueObject):
    label: String(max_length=20)
    price: Price | None = None


class Rule(ValueObject):
    name: String(max_length=20)
    limits: Dict()


class Reading(ValueObject):
    x: float


class UniqueContact(Aggregate):
    name: String(max_length=20)
    phone: Phone = field(unique=True)


class UniqueMember(Aggregate):
    phone = ValueObjectField(Phone, unique=True)


class UniqueLead(Aggregate):
    phone: Phone | None = field(default=None, unique=True)


class SharedContact(Aggregate):
    phone: Phone = field()


class UniqueMap(Aggregate):
    pin = ValueObjectField(Pin, unique=True)


class UniqueProduct(Aggregate):
    stock: Integer(default=0)
    price: Price = field(unique=True)


class UniqueDeal(Aggregate):
    offer: Offer = field(unique=True)


class UniquePolicy(Aggregate):
    rule: Rule = field(unique=True)


class UniqueSensor(Aggregate):
    reading: Reading = field(unique=True)


class Parcel(ValueObject):
    label: String(max_length=20)
    amount: Decimal()
    offer: Offer | None = None
    pin = ValueObjectField(Pin)
    rule: Rule | None = None


class Batch(ValueObject):
    codes: list[str]
    limits: Dict()
    pin: Pin | None = None


class Card(ValueObject):
    number: String(max_length=20)

    def to_dict(self):
        return {"number": f"****{self.number[-4:]}"}


class Tag(ValueObject):
    name: String(max_length=20)
    revision: int = field(default=1, init=False)

    @field_validator("name", mode="after")
    @classmethod
    def upper_case(cls, value):
        return value.upper() if value else value


class Band(Enum):
    LOW = D(1)
    HIGH = D("10.50")


class Fee(ValueObject):
    amount = Custom(Any)
    currency: String(max_length=3)
    steps = Custom(list[Any], default=list)
    label = Custom(str, default="fee")


class Levy(ValueObject):
    amount = Custom(Any)
    currency: String(max_length=3)


class UniqueInvoice(Aggregate):
    stock: Integer(default=0)
    price: Price = field(unique=True)


class UniqueShipment(Aggregate):
    stock: Integer(default=0)
    parcel: Parcel = field(unique=True)


class UniqueBatch(Aggregate):
    batch: Batch = field(unique=True)


class UniqueWallet(Aggregate):
    card: Card = field(unique=True)


class UniqueLabel(Aggregate):
    tag: Tag = field(unique=True)


class UniqueProbe(Aggregate):
    reading = ValueObjectField(Reading, unique=True)


class UniqueLoan(Aggregate):
    fee = ValueObjectField(Fee, unique=True)


class UniqueTax(Aggregate):
    levy = ValueObjectField(Levy, unique=True)


class UniqueOffice(Aggregate):
    desks = HasMany("UniqueDesk")


class UniqueDesk(Entity, part_of=UniqueOffice):
    phone: Phone = field(unique=True)


class UniqueListing(Projection):
    listing_id: Identifier(identifier=True)
    phone: Phone = field(unique=True)


VALUE_OBJECTS = (
    Phone,
    Point,
    Pin,
    Price,
    Offer,
    Rule,
    Reading,
    Parcel,
    Batch,
    Card,
    Tag,
    Fee,
    Levy,
)
AGGREGATES = (
    UniqueContact,
    UniqueMember,
    UniqueLead,
    SharedContact,
    UniqueMap,
    UniqueProduct,
    UniqueDeal,
    UniquePolicy,
    UniqueSensor,
    UniqueInvoice,
    UniqueShipment,
    UniqueBatch,
    UniqueWallet,
    UniqueLabel,
    UniqueProbe,
    UniqueLoan,
    UniqueTax,
    UniqueOffice,
)
ELEMENTS = (*AGGREGATES, UniqueDesk, UniqueListing)

OLD_PHONE = Phone(country_code="91", number="1")
NEW_PHONE = Phone(country_code="91", number="2")

EQUAL_DECIMALS = [
    pytest.param(
        UniqueProduct,
        "price",
        Price(amount=D("10.5"), currency="USD"),
        Price(amount=D("10.50"), currency="USD"),
        id="every-column-set",
    ),
    pytest.param(
        UniqueProduct,
        "price",
        Price(amount=D("7.5")),
        Price(amount=D("7.50")),
        id="empty-column",
    ),
    pytest.param(
        UniqueProduct,
        "price",
        Price(amount=D("7.5")),
        Price(amount=D("7.5")),
        id="same-digits-empty-column",
    ),
    pytest.param(
        UniqueDeal,
        "offer",
        Offer(label="a", price=Price(amount=D("10.5"))),
        Offer(label="a", price=Price(amount=D("10.50"))),
        id="nested",
    ),
]


def unchecked():
    """Turn off the repository check, as when two transactions both pass it."""
    return mock.patch.object(dao_write, "_value_object_is_stored", return_value=False)


def registered(domain):
    """Register the elements in ``domain`` and build their tables again."""

    class InvoiceModel(DatabaseModel, part_of=UniqueInvoice):
        price_amount = sa.Column(sa.Numeric(12, 2))

    class ShipmentModel(DatabaseModel, part_of=UniqueShipment):
        parcel_amount = sa.Column(sa.Numeric(12, 2))

    # SQLite cannot bind the ``Decimal`` of an Enum member to a text column.
    class TaxModel(DatabaseModel, part_of=UniqueTax, database_type="sqlite"):
        levy_amount = sa.Column(sa.Numeric(12, 2))

    models = (InvoiceModel, ShipmentModel, TaxModel)
    for element_cls in (*VALUE_OBJECTS, *ELEMENTS, *models):
        domain.register(element_cls)
    domain.init(traverse=False)
    for element_cls in ELEMENTS:
        domain.repository_for(element_cls)._dao
    provider = provider_adapter(domain, "default")
    provider._metadata.drop_all(provider._engine)
    provider._metadata.create_all(provider._engine)
    return domain


def table_of(domain, element_cls):
    return domain.repository_for(element_cls)._dao.database_model_cls.__table__


def row_of(domain, record):
    table = table_of(domain, type(record))
    with provider_adapter(domain, "default")._engine.connect() as connection:
        return connection.execute(table.select().where(table.c.id == record.id)).one()


def write_row(domain, record, **values):
    """Write to the row of ``record`` with SQL, past the adapter."""
    table = table_of(domain, type(record))
    with provider_adapter(domain, "default")._engine.begin() as connection:
        connection.execute(
            sa.update(table).where(table.c.id == record.id).values(**values)
        )


class UniqueValueObjectCases:
    """A subclass gives a ``sql_domain`` fixture that calls ``registered()``."""

    @pytest.mark.parametrize(
        ("element_cls", "field_name", "value"),
        [
            (UniqueContact, "phone", OLD_PHONE),
            (UniqueMember, "phone", OLD_PHONE),
            (UniqueContact, "phone", Phone(number="12345")),
            (UniqueMap, "pin", Pin(label="home", point=Point(x=1.0))),
        ],
    )
    def test_the_database_refuses_a_duplicate_the_check_missed(
        self, sql_domain, element_cls, field_name, value
    ):
        repo = sql_domain.repository_for(element_cls)
        repo.add(element_cls(**{field_name: value}))

        with unchecked(), pytest.raises(TransactionError):
            repo.add(element_cls(**{field_name: value}))

        assert [getattr(row, field_name) for row in repo.query.all()] == [value]

    @pytest.mark.parametrize(
        ("element_cls", "field_name", "first", "second"), EQUAL_DECIMALS
    )
    def test_decimals_that_differ_in_trailing_zeros_clash(
        self, sql_domain, element_cls, field_name, first, second
    ):
        repo = sql_domain.repository_for(element_cls)
        repo.add(element_cls(**{field_name: first}))

        with pytest.raises(ValidationError) as exc:
            repo.add(element_cls(**{field_name: second}))
        assert list(exc.value.messages) == [field_name]

        with unchecked(), pytest.raises(TransactionError):
            repo.add(element_cls(**{field_name: second}))
        assert len(repo.query.all()) == 1

    def test_two_unset_value_objects_save(self, sql_domain):
        repo = sql_domain.repository_for(UniqueLead)
        with unchecked():
            repo.add(UniqueLead())
            repo.add(UniqueLead(phone=Phone()))

        leads = repo.query.all().items
        assert [lead.phone for lead in leads] == [None, None]
        assert [row_of(sql_domain, lead).phone_digest for lead in leads] == [None, None]

    def test_a_changed_value_frees_the_old_one(self, sql_domain):
        repo = sql_domain.repository_for(UniqueContact)
        contact = UniqueContact(phone=OLD_PHONE)
        repo.add(contact)

        loaded = repo.get(contact.id)
        loaded.phone = NEW_PHONE
        repo.add(loaded)

        assert row_of(sql_domain, contact).phone_digest == unique_digest(NEW_PHONE)
        repo.add(UniqueContact(phone=OLD_PHONE))
        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueContact(phone=NEW_PHONE))

    @pytest.mark.parametrize("amount", ["10.5", "1.12345678901"])
    def test_an_unrelated_change_keeps_the_digest(self, sql_domain, amount):
        repo = sql_domain.repository_for(UniqueProduct)
        price = Price(amount=D(amount), currency="USD")
        product = UniqueProduct(price=price)
        repo.add(product)
        before = row_of(sql_domain, product).price_digest
        assert before == unique_digest(price)

        loaded = repo.get(product.id)
        loaded.stock = 3
        repo.add(loaded)

        after = row_of(sql_domain, product)
        assert (after.stock, after.price_digest) == (3, before)
        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueProduct(price=price))

    def test_the_same_long_decimal_clashes(self, sql_domain):
        repo = sql_domain.repository_for(UniqueProduct)
        price = Price(amount=D("1.12345678901"))
        repo.add(UniqueProduct(price=price))

        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueProduct(price=price))

        assert list(exc.value.messages) == ["price"]

    @pytest.mark.parametrize("currency", ["USD", None])
    def test_a_value_the_column_rounds_still_clashes(self, sql_domain, currency):
        repo = sql_domain.repository_for(UniqueInvoice)
        price = Price(amount=D("1.12345"), currency=currency)
        invoice = UniqueInvoice(price=price)
        repo.add(invoice)
        assert repo.get(invoice.id).price.amount == D("1.12")

        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueInvoice(price=price))
        assert list(exc.value.messages) == ["price"]

        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueInvoice(price=price))

    def test_an_unrelated_change_keeps_the_digest_of_a_rounded_value(self, sql_domain):
        repo = sql_domain.repository_for(UniqueInvoice)
        price = Price(amount=D("1.12345"), currency="USD")
        invoice = UniqueInvoice(price=price)
        repo.add(invoice)

        loaded = repo.get(invoice.id)
        loaded.stock = 3
        repo.add(loaded)

        after = row_of(sql_domain, invoice)
        assert (after.stock, after.price_digest) == (3, unique_digest(price))

    @pytest.mark.parametrize("nested", ["offer", "pin"])
    def test_a_nested_value_object_keeps_the_digest_of_a_rounded_value(
        self, sql_domain, nested
    ):
        repo = sql_domain.repository_for(UniqueShipment)
        value = {
            "offer": Offer(label="a", price=Price(amount=D("2.50"))),
            "pin": Pin(label="a", point=Point(x=1.0)),
        }[nested]
        parcel = Parcel(label="b", amount=D("1.12345"), **{nested: value})
        shipment = UniqueShipment(parcel=parcel)
        repo.add(shipment)

        loaded = repo.get(shipment.id)
        loaded.stock = 3
        repo.add(loaded)

        after = row_of(sql_domain, shipment)
        assert (after.stock, after.parcel_digest) == (3, unique_digest(parcel))

    def test_a_change_in_the_unit_of_work_that_adds_the_record(self, sql_domain):
        repo = sql_domain.repository_for(UniqueProduct)
        price = Price(amount=D("1.12345678901"), currency="USD")
        with UnitOfWork():
            product = UniqueProduct(price=price)
            repo.add(product)
            again = repo.get(product.id)
            again.stock = 4
            repo.add(again)

        row = row_of(sql_domain, product)
        assert (row.stock, row.price_digest) == (4, unique_digest(price))

    def test_true_and_one_in_a_dict_differ(self, sql_domain):
        repo = sql_domain.repository_for(UniquePolicy)
        repo.add(UniquePolicy(rule=Rule(name="a", limits={"limit": True})))
        repo.add(UniquePolicy(rule=Rule(name="a", limits={"limit": 1})))
        assert len(repo.query.all()) == 2

        with pytest.raises(ValidationError) as exc:
            repo.add(UniquePolicy(rule=Rule(name="a", limits={"limit": 1.0})))
        assert list(exc.value.messages) == ["rule"]

    def test_an_update_from_true_to_one_writes_column_and_digest(self, sql_domain):
        repo = sql_domain.repository_for(UniquePolicy)
        policy = UniquePolicy(rule=Rule(name="a", limits={"limit": True}))
        repo.add(policy)

        loaded = repo.get(policy.id)
        loaded.rule = Rule(name="a", limits={"limit": 1})
        repo.add(loaded)

        assert type(repo.get(policy.id).rule.limits["limit"]) is int
        assert row_of(sql_domain, policy).rule_digest == unique_digest(loaded.rule)

    def test_an_update_inside_a_nested_value_object_writes_both(self, sql_domain):
        repo = sql_domain.repository_for(UniqueShipment)
        shipment = UniqueShipment(
            parcel=Parcel(label="a", rule=Rule(name="b", limits={"limit": True}))
        )
        repo.add(shipment)

        loaded = repo.get(shipment.id)
        loaded.parcel = Parcel(label="a", rule=Rule(name="b", limits={"limit": 1}))
        repo.add(loaded)

        assert type(repo.get(shipment.id).parcel.rule.limits["limit"]) is int
        assert row_of(sql_domain, shipment).parcel_digest == unique_digest(
            loaded.parcel
        )

    def test_a_dict_in_a_bulk_write_keeps_the_digest_on_the_next_save(self, sql_domain):
        repo = sql_domain.repository_for(UniqueShipment)
        shipment = UniqueShipment(parcel=Parcel(label="z"))
        repo.add(shipment)
        values = {
            "parcel__label": "b",
            "parcel__amount": D("1.12345"),
            "parcel__offer": None,
            "parcel__pin": {"label": "a", "point": {"x": 1.0, "y": 5.0}},
            "parcel__rule": None,
        }
        repo._dao.update_all(Q(id=shipment.id), values)
        before = row_of(sql_domain, shipment).parcel_digest

        loaded = repo.get(shipment.id)
        loaded.stock = 3
        repo.add(loaded)

        after = row_of(sql_domain, shipment)
        assert (after.stock, after.parcel_digest) == (3, before)

    def test_update_all_writes_the_digest(self, sql_domain):
        repo = sql_domain.repository_for(UniqueContact)
        contact = UniqueContact(phone=OLD_PHONE)
        repo.add(contact)

        repo._dao.update_all(
            Q(id=contact.id), {"phone__country_code": "91", "phone__number": "2"}
        )

        assert row_of(sql_domain, contact).phone_digest == unique_digest(NEW_PHONE)
        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueContact(phone=NEW_PHONE))
        assert list(exc.value.messages) == ["phone"]
        repo.add(UniqueContact(phone=OLD_PHONE))

    def test_update_all_converts_text_for_a_decimal(self, sql_domain):
        repo = sql_domain.repository_for(UniqueProduct)
        product = UniqueProduct(price=Price(amount=D(1), currency="USD"))
        repo.add(product)

        repo._dao.update_all(
            Q(id=product.id), {"price__amount": D("10.50"), "price__currency": "EUR"}
        )

        expected = unique_digest(Price(amount=D("10.5"), currency="EUR"))
        assert row_of(sql_domain, product).price_digest == expected
        assert dao_write.unique_digests(
            repo._dao, {"price__amount": "10.50", "price__currency": "EUR"}
        ) == {"price_digest": expected}

    @pytest.mark.parametrize("operation", ["update_all", "claim"])
    @pytest.mark.parametrize(
        ("pin", "loaded"),
        [
            (Pin(label="b", point=Point(x=1.0)), {"x": 1.0, "y": 5.0}),
            ({"x": 1.0, "y": 5.0}, {"x": 1.0, "y": 5.0}),
            ({"x": 1.0}, {"x": 1.0, "y": 5.0}),
            ({"x": "1"}, {"x": 1.0, "y": 5.0}),
        ],
        ids=["value-object", "dict", "dict-without-a-default", "text"],
    )
    def test_a_bulk_write_stores_the_digest_of_a_save(
        self, sql_domain, operation, pin, loaded
    ):
        repo = sql_domain.repository_for(UniqueBatch)
        start = UniqueBatch(batch=Batch(codes=["z"], limits={}))
        repo.add(start)
        nested = pin if isinstance(pin, Pin) else {"label": "b", "point": pin}
        values = {
            "batch__codes": iter(["a", "b"]),
            "batch__limits": {"max": 1, "on": True, "deep": [{"n": 1.5}]},
            "batch__pin": nested,
        }
        args: list[Any] = [Q(id=start.id), values]
        if operation == "claim":
            args.append(1)

        getattr(repo._dao, operation)(*args)

        expected = Batch(
            codes=["a", "b"],
            limits={"max": 1, "on": True, "deep": [{"n": 1.5}]},
            pin=Pin(label="b", point=Point(**loaded)),
        )
        assert repo.get(start.id).batch == expected
        assert row_of(sql_domain, start).batch_digest == unique_digest(expected)
        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueBatch(batch=expected))

    @pytest.mark.parametrize("operation", ["update_all", "claim"])
    def test_a_bulk_write_keeps_a_decimal_that_the_field_loads_as_text(
        self, sql_domain, operation
    ):
        repo = sql_domain.repository_for(UniqueLoan)
        loan = UniqueLoan(fee=Fee(amount=D(1), currency="USD"))
        repo.add(loan)
        values = {
            "fee__amount": D("10.50"),
            "fee__currency": "USD",
            "fee__steps": (D("7.50"), "7.50"),
            "fee__label": "fee",
        }
        args: list[Any] = [Q(id=loan.id), values]
        if operation == "claim":
            args.append(1)

        getattr(repo._dao, operation)(*args)

        def equal_fee():
            return Fee(amount=D("10.5"), currency="USD", steps=[D("7.5"), "7.50"])

        assert repo.get(loan.id).fee.amount == "10.50"
        assert row_of(sql_domain, loan).fee_digest == unique_digest(equal_fee())
        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueLoan(fee=equal_fee()))
        assert list(exc.value.messages) == ["fee"]
        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueLoan(fee=equal_fee()))

    def test_a_bulk_write_reads_a_decimal_as_text_in_a_text_field(self, sql_domain):
        repo = sql_domain.repository_for(UniqueLoan)
        loan = UniqueLoan(fee=Fee(amount="a", currency="USD"))
        repo.add(loan)
        values = {
            "fee__amount": "a",
            "fee__currency": "USD",
            "fee__steps": [],
            "fee__label": D("10.50"),
        }

        repo._dao.update_all(Q(id=loan.id), values)

        loaded = repo.get(loan.id).fee
        assert loaded.label == "10.50"
        assert row_of(sql_domain, loan).fee_digest == unique_digest(loaded)

    @pytest.mark.parametrize("operation", ["add", "update_all", "claim"])
    def test_a_decimal_held_by_an_enum_member_has_the_digest_of_the_decimal(
        self, sql_domain, operation
    ):
        repo = sql_domain.repository_for(UniqueTax)
        amount = Band.HIGH if operation == "add" else Band.LOW
        tax = UniqueTax(levy=Levy(amount=amount, currency="USD"))
        repo.add(tax)
        values = {"levy__amount": Band.HIGH, "levy__currency": "USD"}
        if operation == "update_all":
            repo._dao.update_all(Q(id=tax.id), values)
        elif operation == "claim":
            repo._dao.claim(Q(id=tax.id), values, 1)

        expected = unique_digest({"amount": D("10.5"), "currency": "USD"})
        assert row_of(sql_domain, tax).levy_digest == expected
        with pytest.raises(ValidationError):
            repo.add(UniqueTax(levy=Levy(amount=Band.HIGH, currency="USD")))

    def test_a_bulk_write_reads_the_validators_of_the_value_object(self, sql_domain):
        repo = sql_domain.repository_for(UniqueLabel)
        label = UniqueLabel(tag=Tag(name="x"))
        repo.add(label)

        repo._dao.update_all(Q(id=label.id), {"tag__name": "abc", "tag__revision": 7})

        loaded = repo.get(label.id).tag
        assert (loaded.name, loaded.revision) == ("ABC", 7)
        assert row_of(sql_domain, label).tag_digest == unique_digest(loaded)

    def test_a_bulk_write_takes_keys_that_are_no_text(self, sql_domain):
        repo = sql_domain.repository_for(UniquePolicy)
        policy = UniquePolicy(rule=Rule(name="a", limits={}))
        repo.add(policy)

        repo._dao.update_all(
            Q(id=policy.id),
            {"rule__name": "a", "rule__limits": {1: 2, False: [{None: 3}], 1.5: 4}},
        )

        loaded = repo.get(policy.id).rule
        assert row_of(sql_domain, policy).rule_digest == unique_digest(loaded)

    @pytest.mark.parametrize(
        "amount",
        [
            {"a": [D("10.50")], "b": "10.50"},
            {D("10.50"), D(2)},
            [Price(amount=D("10.50"))],
            [Fee(amount=D("10.50"))],
            [Band.HIGH],
        ],
        ids=["dict", "set", "value-object", "value-object-with-any", "enum"],
    )
    def test_the_digest_of_a_bulk_write_reads_decimals_at_every_depth(
        self, sql_domain, amount
    ):
        repo = sql_domain.repository_for(UniqueLoan)

        digests = dao_write.unique_digests(
            repo._dao,
            {
                "fee__amount": amount,
                "fee__currency": None,
                "fee__steps": [],
                "fee__label": "fee",
            },
        )

        assert digests == {"fee_digest": unique_digest(Fee(amount=amount))}

    def test_an_overridden_to_dict_does_not_decide(self, sql_domain):
        repo = sql_domain.repository_for(UniqueWallet)
        repo.add(UniqueWallet(card=Card(number="1111222233334444")))
        repo.add(UniqueWallet(card=Card(number="9999888877774444")))
        assert len(repo.query.all()) == 2

        with pytest.raises(ValidationError):
            repo.add(UniqueWallet(card=Card(number="9999888877774444")))

    def test_an_entity_table_has_a_digest(self, sql_domain):
        repo = sql_domain.repository_for(UniqueOffice)
        desk = UniqueDesk(phone=OLD_PHONE)
        repo.add(UniqueOffice(desks=[desk]))
        assert row_of(sql_domain, desk).phone_digest == unique_digest(OLD_PHONE)

        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueOffice(desks=[UniqueDesk(phone=OLD_PHONE)]))

    def test_a_projection_table_has_a_digest(self, sql_domain):
        repo = sql_domain.repository_for(UniqueListing)
        repo.add(UniqueListing(listing_id=str(uuid4()), phone=OLD_PHONE))

        table = table_of(sql_domain, UniqueListing)
        with provider_adapter(sql_domain, "default")._engine.connect() as connection:
            row = connection.execute(table.select()).one()
        assert row.phone_digest == unique_digest(OLD_PHONE)

        with unchecked(), pytest.raises(TransactionError):
            repo.add(UniqueListing(listing_id=str(uuid4()), phone=OLD_PHONE))

    def test_update_all_keeps_a_value_the_field_refuses(self, sql_domain):
        repo = sql_domain.repository_for(UniqueContact)

        digests = dao_write.unique_digests(
            repo._dao, {"phone__country_code": "too long", "phone__number": None}
        )

        assert digests == {
            "phone_digest": unique_digest({"country_code": "too long", "number": None})
        }

    def test_update_all_with_every_column_empty_clears_the_digest(self, sql_domain):
        repo = sql_domain.repository_for(UniqueLead)
        lead = UniqueLead(phone=OLD_PHONE)
        repo.add(lead)

        repo._dao.update_all(
            Q(id=lead.id), {"phone__country_code": None, "phone__number": None}
        )

        assert row_of(sql_domain, lead).phone_digest is None
        repo.add(UniqueLead(phone=OLD_PHONE))

    @pytest.mark.parametrize("matches", [True, False])
    @pytest.mark.parametrize("operation", ["update_all", "claim"])
    def test_a_partial_call_raises(self, sql_domain, operation, matches):
        repo = sql_domain.repository_for(UniqueContact)
        contact = UniqueContact(phone=OLD_PHONE)
        repo.add(contact)
        before = row_of(sql_domain, contact)
        args: list[Any] = [
            Q(id=contact.id if matches else "none"),
            {"phone__number": "2"},
        ]
        if operation == "claim":
            args.append(1)

        with pytest.raises(IncorrectUsageError) as exc:
            getattr(repo._dao, operation)(*args)

        assert "`phone__country_code`" in str(exc.value)
        assert row_of(sql_domain, contact) == before

    def test_a_partial_call_on_a_field_that_is_not_unique_works(self, sql_domain):
        repo = sql_domain.repository_for(SharedContact)
        contact = SharedContact(phone=OLD_PHONE)
        repo.add(contact)

        repo._dao.update_all(Q(id=contact.id), {"phone__number": "2"})
        assert repo.get(contact.id).phone == NEW_PHONE

        claimed = repo._dao.claim(Q(phone__number="2"), {"phone__number": "3"}, 1)
        assert [c.phone.number for c in claimed] == ["3"]

    def test_claim_writes_the_digest(self, sql_domain):
        repo = sql_domain.repository_for(UniqueContact)
        contact = UniqueContact(phone=OLD_PHONE)
        repo.add(contact)

        claimed = repo._dao.claim(
            Q(phone__number="1"),
            {"phone__country_code": "91", "phone__number": "2"},
            1,
        )

        assert [c.phone for c in claimed] == [NEW_PHONE]
        assert row_of(sql_domain, contact).phone_digest == unique_digest(NEW_PHONE)
        with pytest.raises(ValidationError):
            repo.add(UniqueContact(phone=NEW_PHONE))
        repo.add(UniqueContact(phone=OLD_PHONE))

    @pytest.mark.parametrize("number", [float("nan"), float("inf")])
    @pytest.mark.parametrize("operation", ["update_all", "claim"])
    def test_a_bulk_write_refuses_nan_and_infinity(self, sql_domain, operation, number):
        repo = sql_domain.repository_for(UniqueSensor)
        sensor = UniqueSensor(reading=Reading(x=1.0))
        repo.add(sensor)
        args: list[Any] = [Q(id=sensor.id), {"reading__x": number}]
        if operation == "claim":
            args.append(1)

        with pytest.raises(ValidationError) as exc:
            getattr(repo._dao, operation)(*args)

        assert list(exc.value.messages) == ["reading"]
        assert repo.get(sensor.id).reading == Reading(x=1.0)

    def test_a_row_with_no_digest_gets_one_on_assignment(self, sql_domain):
        repo = sql_domain.repository_for(UniqueContact)
        contact = UniqueContact(phone=OLD_PHONE)
        repo.add(contact)
        write_row(sql_domain, contact, phone_digest=None)

        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueContact(phone=OLD_PHONE))
        assert list(exc.value.messages) == ["phone"]

        loaded = repo.get(contact.id)
        repo.add(loaded)
        assert row_of(sql_domain, contact).phone_digest is None

        loaded = repo.get(contact.id)
        loaded.phone = loaded.phone
        repo.add(loaded)
        assert row_of(sql_domain, contact).phone_digest == unique_digest(OLD_PHONE)

    @pytest.mark.parametrize("element_cls", [UniqueSensor, UniqueProbe])
    def test_a_stored_infinity_fails_the_load(self, sql_domain, element_cls):
        repo = sql_domain.repository_for(element_cls)
        sensor = element_cls(reading=Reading(x=1.0))
        repo.add(sensor)
        write_row(sql_domain, sensor, reading_x=float("inf"))

        with pytest.raises(ValidationError) as exc:
            repo.get(sensor.id)

        assert list(exc.value.messages) == ["reading"]
