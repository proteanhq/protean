"""The unique value object cases that SQLite and PostgreSQL both run."""

from decimal import Decimal as D
from typing import Any
from unittest import mock

import pytest
import sqlalchemy as sa

from protean import Aggregate, UnitOfWork, ValueObject
from protean.exceptions import (
    IncorrectUsageError,
    TransactionError,
    ValidationError,
)
from protean.fields import Decimal, Dict, Float, Integer, String, field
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


VALUE_OBJECTS = (Phone, Point, Pin, Price, Offer, Rule, Reading)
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
)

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
    for element_cls in (*VALUE_OBJECTS, *AGGREGATES):
        domain.register(element_cls)
    domain.init(traverse=False)
    for element_cls in AGGREGATES:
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

    def test_a_value_the_column_rounds_still_clashes(self, sql_domain):
        repo = sql_domain.repository_for(UniqueProduct)
        price = Price(amount=D("1.12345678901"))
        repo.add(UniqueProduct(price=price))

        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueProduct(price=price))

        assert list(exc.value.messages) == ["price"]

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

    def test_a_stored_infinity_fails_the_load(self, sql_domain):
        repo = sql_domain.repository_for(UniqueSensor)
        sensor = UniqueSensor(reading=Reading(x=1.0))
        repo.add(sensor)
        write_row(sql_domain, sensor, reading_x=float("inf"))

        with pytest.raises(ValidationError) as exc:
            repo.get(sensor.id)

        assert list(exc.value.messages) == ["reading"]
