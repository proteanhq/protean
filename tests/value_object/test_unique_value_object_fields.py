"""A unique value object field compares values by one text and refuses NaN and infinity."""

import hashlib
import typing
from datetime import date
from decimal import Decimal as D
from enum import Enum
from typing import Any

import pytest
from pydantic import BaseModel

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    Custom,
    Decimal,
    Dict,
    HasMany,
    Identifier,
    String,
    field,
)
from protean.fields import ValueObject as ValueObjectField
from protean.fields.canonical_json import NonFiniteNumberError, canonical_json
from protean.fields.resolved import json_form
from protean.fields.unique_value import unique_digest, unique_form, unique_text
from protean.utils.query import Q


class Reading(ValueObject):
    x: float


class Probe(ValueObject):
    label: String(max_length=20)
    reading: Reading | None = None


class Price(ValueObject):
    amount: Decimal()
    currency: String(max_length=3)


class Offer(ValueObject):
    label: String(max_length=20)
    price: Price | None = None


class Rule(ValueObject):
    name: String(max_length=20)
    limits: Dict()


class Product(Aggregate):
    price: Price = field(unique=True)


class Deal(Aggregate):
    offer = ValueObjectField(Offer, unique=True)


class Policy(Aggregate):
    rule: Rule = field(unique=True)


class AnnotatedSensor(Aggregate):
    reading: Reading | None = field(default=None, unique=True)
    probe: Probe | None = field(default=None, unique=True)


class DescriptorSensor(Aggregate):
    reading = ValueObjectField(Reading, unique=True)
    probe = ValueObjectField(Probe, unique=True)


class QuotedSensor(Aggregate):
    reading: "LateReading" = field(unique=True)


class LateReading(ValueObject):
    x: float


class Station(Aggregate):
    gauges = HasMany("Gauge")


class Gauge(Entity, part_of=Station):
    reading: Reading | None = field(default=None, unique=True)
    probe = ValueObjectField(Probe, unique=True)


class SensorView(Projection):
    sensor_id: Identifier(identifier=True)
    reading: Reading | None = field(default=None, unique=True)
    probe = ValueObjectField(Probe, unique=True)


class PlainSensor(Aggregate):
    reading: Reading | None = None
    probe = ValueObjectField(Probe)


class RecordReading(Command, part_of=PlainSensor):
    reading: Reading = field(unique=True)
    probe = ValueObjectField(Probe, unique=True)


class ReadingRecorded(Event, part_of=PlainSensor):
    reading: Reading = field(unique=True)


ELEMENTS = (
    Reading,
    LateReading,
    Probe,
    Price,
    Offer,
    Rule,
    Product,
    Deal,
    Policy,
    AnnotatedSensor,
    DescriptorSensor,
    QuotedSensor,
    Station,
    Gauge,
    SensorView,
    PlainSensor,
    RecordReading,
    ReadingRecorded,
)

NON_FINITE = [float("nan"), float("inf"), float("-inf")]


@pytest.fixture
def register_elements(test_domain):
    for element_cls in ELEMENTS:
        test_domain.register(element_cls)
    test_domain.init(traverse=False)


class TestText:
    @pytest.mark.parametrize(
        ("one", "other"),
        [("1E+2", "100"), ("10.5", "10.50"), ("-0", "0"), ("0E-10", "-0.00")],
    )
    def test_equal_decimals_have_one_digest(self, one, other):
        assert unique_digest(D(one)) == unique_digest(D(other))

    @pytest.mark.parametrize(
        ("value", "text"),
        [("1E+2", '"100"'), ("10.50", '"10.5"'), ("-0.0", '"0"'), ("100", '"100"')],
    )
    def test_a_decimal_is_written_in_plain_digits(self, value, text):
        assert unique_text(D(value)) == text

    def test_every_digit_of_a_decimal_counts(self):
        one = D("0." + "1" * 28 + "1")
        other = D("0." + "1" * 28 + "2")
        assert unique_digest(one) != unique_digest(other)

    def test_decimals_inside_collections_are_equal(self):
        one = {"a": [D("1.0"), {D("2.50"), D(10)}]}
        other = {"a": [D(1), {D("2.5"), D("1E+1")}]}
        assert unique_digest(one) == unique_digest(other)

    def test_a_decimal_held_by_an_enum_member_is_equal_to_the_decimal(self):
        rate = Enum("Rate", {"HIGH": D("10.50"), "STEPS": (D("1.0"), D("2.50"))})

        assert unique_digest(rate.HIGH) == unique_digest(D("10.5"))
        assert unique_digest({"a": [rate.HIGH]}) == unique_digest({"a": [D("10.5")]})
        assert unique_digest(rate.STEPS) == unique_digest([D(1), D("2.5")])
        assert json_form(rate.HIGH) == D("10.50")

    def test_text_keeps_its_trailing_zeros(self):
        assert unique_digest("10.50") != unique_digest("10.5")

    def test_a_value_with_no_decimal_hashes_its_canonical_json(self):
        value = Rule(name="é", limits={"b": 1.0, "a": True})
        text = canonical_json(json_form(value))
        assert unique_digest(value) == hashlib.sha256(text.encode()).hexdigest()

    def test_a_lone_surrogate_has_a_digest(self):
        expected = hashlib.sha256(b'"\xed\xa0\x80"').hexdigest()
        assert unique_digest("\ud800") == expected

    @pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
    def test_a_decimal_that_is_not_finite_raises(self, value):
        with pytest.raises(ValueError):
            unique_text(D(value))

    @pytest.mark.parametrize("number", NON_FINITE)
    def test_a_set_with_a_float_that_is_not_finite_has_no_form(self, number):
        with pytest.raises(NonFiniteNumberError):
            unique_form([{number}])

    def test_a_set_with_an_object_outside_json_has_no_form(self):
        with pytest.raises(TypeError):
            unique_form({object()})

    def test_the_json_form_of_a_decimal_is_unchanged(self):
        unique_text(D("10.50"))
        assert json_form(D("10.50")) == "10.50"


@pytest.mark.usefixtures("register_elements")
class TestRepositoryCheck:
    @pytest.mark.parametrize(
        ("element_cls", "field_name", "first", "second"),
        [
            (
                Product,
                "price",
                Price(amount=D("10.5"), currency="USD"),
                Price(amount=D("10.50"), currency="USD"),
            ),
            (Product, "price", Price(amount=D("7.5")), Price(amount=D("7.50"))),
            (Product, "price", Price(amount=D("7.5")), Price(amount=D("7.5"))),
            (
                Deal,
                "offer",
                Offer(label="a", price=Price(amount=D("10.5"))),
                Offer(label="a", price=Price(amount=D("10.50"))),
            ),
        ],
    )
    def test_decimals_that_differ_in_trailing_zeros_clash(
        self, test_domain, element_cls, field_name, first, second
    ):
        repo = test_domain.repository_for(element_cls)
        repo.add(element_cls(**{field_name: first}))

        with pytest.raises(ValidationError) as exc:
            repo.add(element_cls(**{field_name: second}))

        assert list(exc.value.messages) == [field_name]

    @pytest.mark.parametrize(
        ("inner_type", "first", "second"),
        [
            (D, D("10.50"), D("10.5")),
            (D | None, D("10.50"), D("10.5")),
            (list[D], [D("10.50")], [D("10.5")]),
            (Any, D("10.50"), D("10.50")),
            (Any, {"a": D("10.50")}, {"a": D("10.50")}),
            (list[Any], [D("10.50")], [D("10.50")]),
        ],
        ids=["decimal", "optional", "list", "any", "any-dict", "any-list"],
    )
    def test_equal_decimals_in_a_custom_field_clash(
        self, test_domain, inner_type, first, second
    ):
        class Rate(ValueObject):
            amount = Custom(inner_type)

        class Loan(Aggregate):
            rate = ValueObjectField(Rate, unique=True)

        test_domain.register(Rate)
        test_domain.register(Loan)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Loan)
        repo.add(Loan(rate=Rate(amount=first)))

        with pytest.raises(ValidationError) as exc:
            repo.add(Loan(rate=Rate(amount=second)))
        assert list(exc.value.messages) == ["rate"]

        repo.add(Loan(rate=Rate(amount=D("10.51") if inner_type is D else None)))
        assert len(repo.query.all()) == 2

    def test_true_and_one_in_a_dict_differ(self, test_domain):
        repo = test_domain.repository_for(Policy)
        repo.add(Policy(rule=Rule(name="a", limits={"limit": True})))
        repo.add(Policy(rule=Rule(name="a", limits={"limit": 1})))
        assert len(repo.query.all()) == 2

        with pytest.raises(ValidationError) as exc:
            repo.add(Policy(rule=Rule(name="a", limits={"limit": 1.0})))
        assert list(exc.value.messages) == ["rule"]


UNIQUE_OWNERS = [
    (AnnotatedSensor, {}),
    (DescriptorSensor, {}),
    (Gauge, {}),
    (SensorView, {"sensor_id": "1"}),
]


@pytest.mark.usefixtures("register_elements")
class TestNonFiniteValues:
    @pytest.mark.parametrize("number", NON_FINITE)
    @pytest.mark.parametrize(("element_cls", "values"), UNIQUE_OWNERS)
    def test_construction_and_assignment_raise(self, element_cls, values, number):
        reading = Reading(x=number)
        for field_name, value in {
            "reading": reading,
            "probe": Probe(label="a", reading=reading),
        }.items():
            with pytest.raises(ValidationError) as exc:
                element_cls(**values, **{field_name: value})
            assert list(exc.value.messages) == [field_name]

            element = element_cls(**values)
            with pytest.raises(ValidationError) as exc:
                setattr(element, field_name, value)
            assert exc.value.messages == {
                field_name: ["holds NaN or infinity, which a unique field cannot store"]
            }
            assert getattr(element, field_name) is None

    def test_a_field_with_a_quoted_name_raises(self):
        with pytest.raises(ValidationError) as exc:
            QuotedSensor(reading=LateReading(x=float("nan")))
        assert list(exc.value.messages) == ["reading"]

    @pytest.mark.parametrize("number", NON_FINITE)
    def test_other_fields_accept_the_value(self, number):
        reading = Reading(x=number)
        probe = Probe(label="a", reading=reading)

        assert PlainSensor(reading=reading, probe=probe).probe.reading is not None
        assert RecordReading(reading=reading, probe=probe).reading is not None
        assert ReadingRecorded(reading=reading).reading is not None

    @pytest.mark.parametrize("number", NON_FINITE)
    @pytest.mark.parametrize("operation", ["update_all", "claim"])
    def test_a_bulk_write_raises(self, test_domain, operation, number):
        repo = test_domain.repository_for(AnnotatedSensor)
        sensor = AnnotatedSensor(reading=Reading(x=1.0))
        repo.add(sensor)
        args: list[Any] = [Q(id=sensor.id), {"reading__x": number}]
        if operation == "claim":
            args.append(1)

        with pytest.raises(ValidationError) as exc:
            getattr(repo._dao, operation)(*args)

        assert list(exc.value.messages) == ["reading"]
        assert repo.get(sensor.id).reading == Reading(x=1.0)

    @pytest.mark.parametrize("amount", [D("NaN"), D("Infinity"), "NaN"])
    def test_a_bulk_write_refuses_a_decimal_that_is_not_finite(
        self, test_domain, amount
    ):
        repo = test_domain.repository_for(Product)

        with pytest.raises(ValidationError) as exc:
            repo._dao.update_all(
                Q(id="none"), {"price__amount": amount, "price__currency": "USD"}
            )

        assert list(exc.value.messages) == ["price"]


@pytest.mark.usefixtures("register_elements")
def test_a_partial_bulk_write_works_without_a_digest(test_domain):
    repo = test_domain.repository_for(Product)
    product = Product(price=Price(amount=D(1), currency="USD"))
    repo.add(product)

    assert repo._dao.update_all(Q(id=product.id), {"price__currency": "EUR"}) == 1

    assert repo.get(product.id).price == Price(amount=D(1), currency="EUR")


@pytest.mark.parametrize("operation", ["update_all", "claim"])
def test_a_bulk_write_reads_an_iterator_once(test_domain, operation):
    class Batch(ValueObject):
        codes: list[str]

    class Shipment(Aggregate):
        batch: Batch = field(unique=True)

    test_domain.register(Batch)
    test_domain.register(Shipment)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Shipment)
    shipment = Shipment(batch=Batch(codes=["a"]))
    repo.add(shipment)

    args: list[Any] = [Q(id=shipment.id), {"batch__codes": iter(["b", "c"])}]
    if operation == "claim":
        args.append(1)
    getattr(repo._dao, operation)(*args)

    assert repo.get(shipment.id).batch == Batch(codes=["b", "c"])


class Opaque:
    """A type with no JSON form."""

    def __init__(self, code: str) -> None:
        self.code = code

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Opaque) and other.code == self.code

    __hash__ = None  # type: ignore[assignment]

    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
        from pydantic_core import core_schema

        return core_schema.is_instance_schema(cls)


def test_a_custom_type_with_no_json_form_is_compared_by_equality(test_domain):
    class Seal(ValueObject):
        mark = Custom(Opaque)
        note: String(max_length=20)

    class Letter(Aggregate):
        seal = ValueObjectField(Seal, unique=True)

    test_domain.register(Seal)
    test_domain.register(Letter)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Letter)
    repo.add(Letter(seal=Seal(mark=Opaque("a"))))
    repo.add(Letter(seal=Seal(mark=Opaque("b"))))
    assert len(repo.query.all()) == 2

    with pytest.raises(ValidationError) as exc:
        repo.add(Letter(seal=Seal(mark=Opaque("a"))))
    assert list(exc.value.messages) == ["seal"]


def test_a_type_that_writes_a_decimal_is_compared_by_its_digits():
    class Money:
        def __init__(self, amount: str) -> None:
            self.amount = D(amount)

        def to_dict(self) -> D:
            return self.amount

    assert unique_text(Money("1.50")) == unique_text(Money("1.5")) == '"1.5"'


def test_the_unique_text_of_a_pydantic_model_holds_only_json_values():
    class Fee(BaseModel):
        paid_on: date
        price: D

    fee = Fee(paid_on=date(2026, 1, 2), price=D("1.50"))

    assert unique_text(fee) == '{"paid_on":"2026-01-02","price":"1.5"}'


def test_an_overridden_to_dict_does_not_decide(test_domain):
    class Card(ValueObject):
        number: String(max_length=20)
        limit: Decimal()

        def to_dict(self):
            return {"number": f"****{self.number[-4:]}", "limit": self.limit}

    class Holder(ValueObject):
        card: Card
        name: String(max_length=20)

    class Wallet(Aggregate):
        holder: Holder = field(unique=True)

    for element_cls in (Card, Holder, Wallet):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)

    def wallet(number, limit):
        return Wallet(holder=Holder(card=Card(number=number, limit=D(limit))))

    repo = test_domain.repository_for(Wallet)
    repo.add(wallet("1111222233334444", "1.5"))
    repo.add(wallet("9999888877774444", "1.5"))
    assert len(repo.query.all()) == 2

    with pytest.raises(ValidationError) as exc:
        repo.add(wallet("9999888877774444", "1.50"))
    assert list(exc.value.messages) == ["holder"]


@pytest.mark.parametrize("unique_form", ["annotation", "descriptor"])
def test_an_integer_with_too_many_digits_for_text_is_no_infinity(
    test_domain, unique_form
):
    class Count(ValueObject):
        n: int

    class Counted(ValueObject):
        count: Count

    if unique_form == "annotation":

        class Tally(Aggregate):
            counted: Counted = field(unique=True)
    else:

        class Tally(Aggregate):  # type: ignore[no-redef]
            counted = ValueObjectField(Counted, unique=True)

    for element_cls in (Count, Counted, Tally):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)

    counted = Counted(count=Count(n=10**5000))
    assert Tally(counted=counted).counted == counted

    repo = test_domain.repository_for(Tally)
    repo.add(Tally(counted=counted))
    repo.add(Tally(counted=Counted(count=Count(n=10**5000 + 1))))
    assert len(repo.query.all()) == 2


def test_an_error_from_to_dict_is_not_reported_as_infinity(test_domain):
    class Locked(Opaque):
        def to_dict(self):
            raise ValueError("locked")

    class Safe(ValueObject):
        mark = Custom(Locked)

    class Vault(Aggregate):
        safe = ValueObjectField(Safe, unique=True)

    test_domain.register(Safe)
    test_domain.register(Vault)
    test_domain.init(traverse=False)

    with pytest.raises(ValueError, match="^locked$"):
        Vault(safe=Safe(mark=Locked("a")))


@pytest.mark.parametrize("operation", ["update_all", "claim"])
def test_a_bulk_write_refuses_nan_in_a_nested_dict(test_domain, operation):
    for element_cls in (Reading, Probe, DescriptorSensor):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(DescriptorSensor)
    args: list[Any] = [
        Q(id="none"),
        {"probe__label": "a", "probe__reading": {"x": float("nan")}},
    ]
    if operation == "claim":
        args.append(1)

    with pytest.raises(ValidationError) as exc:
        getattr(repo._dao, operation)(*args)

    assert list(exc.value.messages) == ["probe"]


class Sample(ValueObject):
    label: String(max_length=5)
    amounts = Custom(list[D] | None, default=None)
    rates = Custom(dict[str, D] | None, default=None)
    anything = Custom(Any, default=None)
    grid = Custom(list[list[D]] | None, default=None)
    pair = Custom(tuple[D, str] | None, default=None)
    loose = Custom(typing.Dict, default=None)  # noqa: UP006
    either = Custom(D | str | None, default=None)
    plain: list[D] = field(default_factory=list)
    price: Price | None = None


class Trial(Aggregate):
    sample: Sample = field(unique=True)


SAMPLE_COLUMNS = {
    "sample__label": "a",
    "sample__amounts": [D("1.5")],
    "sample__rates": {"a": D("1.5")},
    "sample__anything": "NaN",
    "sample__grid": [["1.5"]],
    "sample__pair": ["1.5", "NaN"],
    "sample__loose": {"a": "NaN"},
    "sample__either": "NaN",
    "sample__plain": ["1.5"],
    "sample__price": {"amount": "1.5", "currency": "NaN"},
}


def bulk_write_sample(test_domain, operation, **columns):
    for element_cls in (Price, Sample, Trial):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)
    args: list[Any] = [Q(id="none"), {**SAMPLE_COLUMNS, **columns}]
    if operation == "claim":
        args.append(1)
    return getattr(test_domain.repository_for(Trial)._dao, operation)(*args)


@pytest.mark.parametrize("operation", ["update_all", "claim"])
@pytest.mark.parametrize(
    "columns",
    [
        {"sample__amounts": [D("NaN")]},
        {"sample__amounts": ["NaN"]},
        {"sample__rates": {"a": D("Infinity")}},
        {"sample__rates": {"a": "-Infinity"}},
        {"sample__anything": D("NaN")},
        {"sample__grid": [["1", "NaN"]]},
        {"sample__pair": ["NaN", "a"]},
        {"sample__plain": ["NaN"]},
        {"sample__price": {"amount": "NaN", "currency": "USD"}},
    ],
    ids=str,
)
def test_a_bulk_write_refuses_a_decimal_stored_as_text(test_domain, operation, columns):
    with pytest.raises(ValidationError) as exc:
        bulk_write_sample(test_domain, operation, **columns)

    assert list(exc.value.messages) == ["sample"]


@pytest.mark.parametrize("label", ["a", "too long"])
def test_a_bulk_write_accepts_the_text_nan_in_a_text_column(test_domain, label):
    assert bulk_write_sample(test_domain, "update_all", sample__label=label) == 0


def test_a_bulk_write_accepts_a_tuple_of_the_wrong_length(test_domain):
    assert bulk_write_sample(test_domain, "update_all", sample__pair=["1.5"]) == 0


@pytest.mark.parametrize("number", NON_FINITE)
def test_a_number_beside_a_type_with_no_json_form_is_checked(test_domain, number):
    class Stamp(ValueObject):
        mark = Custom(Opaque)
        x: float
        reading: Reading | None = None

    class Parcel(Aggregate):
        stamp = ValueObjectField(Stamp, unique=True)
        seal: Stamp | None = field(default=None, unique=True)

    for element_cls in (Reading, Stamp, Parcel):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)

    finite = Stamp(mark=Opaque("a"), x=1.0, reading=Reading(x=1.0))
    parcel = Parcel(stamp=finite, seal=finite)
    assert parcel.stamp == parcel.seal == finite

    for refused in (
        Stamp(mark=Opaque("a"), x=number),
        Stamp(mark=Opaque("a"), x=1.0, reading=Reading(x=number)),
    ):
        for field_name in ("stamp", "seal"):
            with pytest.raises(ValidationError) as exc:
                setattr(parcel, field_name, refused)
            assert list(exc.value.messages) == [field_name]

    repo = test_domain.repository_for(Parcel)
    with pytest.raises(ValidationError) as exc:
        repo._dao.update_all(
            Q(id="none"),
            {
                "stamp__mark": Opaque("a"),
                "stamp__x": number,
                "stamp__reading": None,
            },
        )
    assert list(exc.value.messages) == ["stamp"]


class TestDigestColumnClash:
    def test_a_declared_field_raises(self, test_domain):
        class Listing(Aggregate):
            price: Price = field(unique=True)
            price_digest: String(max_length=20)

        self._assert_clash(test_domain, Listing, "`price_digest`")

    def test_an_inner_field_of_the_same_value_object_raises(self, test_domain):
        class Document(ValueObject):
            digest: String(max_length=64)

        class Archive(Aggregate):
            document = ValueObjectField(Document, unique=True)

        test_domain.register(Document)
        self._assert_clash(test_domain, Archive, "`document.digest`")

    def test_a_column_of_another_value_object_raises(self, test_domain):
        class Summary(ValueObject):
            label: String(max_length=20, referenced_as="price_digest")

        class Listing(Aggregate):
            price: Price = field(unique=True)
            summary: Summary | None = None

        test_domain.register(Summary)
        self._assert_clash(test_domain, Listing, "`summary.label`")

    def test_the_name_is_free_when_the_field_is_not_unique(self, test_domain):
        class Listing(Aggregate):
            price: Price | None = None
            price_digest: String(max_length=20)

        test_domain.register(Price)
        test_domain.register(Listing)
        test_domain.init(traverse=False)

        assert Listing(price_digest="a").price_digest == "a"

    def _assert_clash(self, test_domain, element_cls, owner):
        test_domain.register(Price)
        test_domain.register(element_cls)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert f"Field {owner} of `{element_cls.__name__}` takes the name" in str(
            exc.value
        )
