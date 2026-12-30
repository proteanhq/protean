"""``domain.init()`` refuses a unique value object field that no constraint can cover.

The rule is the same on every database. The constraint itself is tested in
``tests/adapters/database/sqlalchemy_repo/test_unique_value_object_constraints.py``.
"""

import json
from typing import Any

import pytest

from protean import Aggregate, Domain, Entity, Projection, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Integer, String, auto, computed, field
from protean.fields import ValueObject as ValueObjectField


class Phone(ValueObject):
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


class Hours:
    """A class with no legal field type of its own, stored as a dict."""

    def __init__(self, opens: dict[str, int]) -> None:
        self.opens = opens


def read_hours(value: Any) -> Hours:
    return value if isinstance(value, Hours) else Hours(value)


def write_hours(hours: Hours) -> dict[str, Any]:
    return dict(hours.opens)


def annotated(value_object_cls, **arguments):
    return value_object_cls, field(unique=True, **arguments)


def field_function(value_object_cls, **arguments):
    return ValueObjectField(value_object_cls, unique=True, **arguments), None


def register_aggregate(domain, annotation, default, **options):
    class Shop(Aggregate, **options):
        held: annotation
        if default is not None:
            held = default

    domain.register(Shop)
    return Shop


def register_entity(domain, annotation, default, **options):
    class Mall(Aggregate):
        shops: list["Shop"] = field(default_factory=list)

    class Shop(Entity, part_of=Mall, **options):
        held: annotation
        if default is not None:
            held = default

    domain.register(Mall)
    domain.register(Shop)
    return Shop


def register_projection(domain, annotation, default, **options):
    class Shop(Projection, **options):
        shop_id: str = auto(identifier=True)
        held: annotation
        if default is not None:
            held = default

    domain.register(Shop)
    return Shop


on_each_element = pytest.mark.parametrize(
    ("register", "kind"),
    [
        (register_aggregate, "Aggregate"),
        (register_entity, "Entity"),
        (register_projection, "Projection"),
    ],
)
in_each_form = pytest.mark.parametrize("declare", [annotated, field_function])


def refusal(domain) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        domain.init(traverse=False)
    return str(exc.value)


class OptionalPart(ValueObject):
    code: str = field(max_length=4)
    part: str | None = field(max_length=4, default=None)


class OptionalWithNoDefault(ValueObject):
    part: str | None = field(max_length=4)


class OptionalByFunction(ValueObject):
    part: String(max_length=4)


class NestedByAnnotation(ValueObject):
    part: Phone


class NestedByFunction(ValueObject):
    part = ValueObjectField(Phone, required=True)


class DictPart(ValueObject):
    part: dict[str, int]


class OptionalDictPart(ValueObject):
    part: dict[str, int] | None = None


class ListPart(ValueObject):
    part: list[int]


class ListOfValueObjects(ValueObject):
    part: list[Phone]


class SetPart(ValueObject):
    part: set[str]


class SerializedDictPart(ValueObject):
    part: Hours = field(converter=read_hours, serializer=write_hours)


def write_hours_as_text(hours: Hours) -> str:
    return json.dumps(hours.opens)


class SerializedStrPart(ValueObject):
    part: Hours = field(converter=read_hours, serializer=write_hours_as_text)


class DefaultedOptionalPart(ValueObject):
    part: str | None = field(max_length=5, default="a")


class UnlengthedPart(ValueObject):
    part: str


class TestARefusedInnerField:
    @on_each_element
    @in_each_form
    def test_an_optional_field(self, test_domain, register, kind, declare):
        register(test_domain, *declare(OptionalPart))

        assert refusal(test_domain) == (
            f"{kind} `Shop` declares the value object field `held` with "
            "`unique=True`, and its field `OptionalPart.part` accepts `None`. SQL "
            "databases differ on whether two values with an empty column are equal. "
            "Make `part` required, with no `| None` in its annotation, or with "
            "`required=True` in a field function such as `String()`. Or move the "
            "fields that identify `OptionalPart` into a value object of their own, "
            "and declare that one with `unique=True`."
        )

    @in_each_form
    @pytest.mark.parametrize(
        ("value_object_cls", "fault"),
        [
            (OptionalWithNoDefault, "accepts `None`"),
            (OptionalByFunction, "accepts `None`"),
            (DefaultedOptionalPart, "accepts `None`"),
            (NestedByAnnotation, "holds another value object"),
            (NestedByFunction, "holds another value object"),
            (DictPart, "holds a dict"),
            (OptionalDictPart, "holds a dict"),
            (ListPart, "holds a list"),
            (ListOfValueObjects, "holds a list"),
            (SetPart, "holds a set"),
            (SerializedDictPart, "holds a dict"),
            (UnlengthedPart, "is a `str` with no `max_length`"),
            (SerializedStrPart, "is a `str` with no `max_length`"),
        ],
    )
    def test_each_kind(self, test_domain, declare, value_object_cls, fault):
        register_aggregate(test_domain, *declare(value_object_cls))

        assert (
            "Aggregate `Shop` declares the value object field `held` with "
            f"`unique=True`, and its field `{value_object_cls.__name__}.part` {fault}."
        ) in refusal(test_domain)

    def test_a_nested_value_object_gets_the_advice_to_split(self, test_domain):
        register_aggregate(test_domain, *annotated(NestedByAnnotation))

        assert refusal(test_domain).endswith(
            "A unique constraint needs one plain column for each field. Move the "
            "fields that identify `NestedByAnnotation` into a value object of their "
            "own, and declare that one with `unique=True`."
        )

    def test_an_optional_value_object_field(self, test_domain):
        register_aggregate(test_domain, OptionalPart | None, field(unique=True))

        assert "`OptionalPart.part` accepts `None`" in refusal(test_domain)

    def test_a_field_inherited_from_an_abstract_aggregate(self, test_domain):
        class Venue(Aggregate, abstract=True):
            held: OptionalPart = field(unique=True)

        class Shop(Venue):
            name: str = field(max_length=50)

        test_domain.register(Shop)

        assert "Aggregate `Shop` declares the value object field `held`" in refusal(
            test_domain
        )

    def test_a_value_object_named_by_a_string(self, test_domain):
        class Shop(Aggregate):
            held = ValueObjectField("OptionalPart", unique=True)

        test_domain.register(OptionalPart)
        test_domain.register(Shop)

        assert "`OptionalPart.part` accepts `None`" in refusal(test_domain)

    def test_a_cache_backed_projection(self, test_domain):
        register_projection(test_domain, *annotated(OptionalPart), cache="default")

        assert "Projection `Shop` declares the value object field `held`" in refusal(
            test_domain
        )

    def test_domain_check_reports_the_error(self, test_domain):
        register_aggregate(test_domain, *annotated(OptionalPart))

        report = test_domain.check(traverse=False)

        assert report["status"] == "fail"
        assert ["`OptionalPart.part`" in str(e) for e in report["errors"]] == [True]


class TestAnAcceptedField:
    @on_each_element
    @in_each_form
    def test_required_plain_fields(self, test_domain, register, kind, declare):
        shop_cls = register(test_domain, *declare(Phone))

        test_domain.init(traverse=False)

        assert shop_cls(held=Phone(country_code="+91", number="1")).held.number == "1"

    @pytest.mark.parametrize(
        "value_object_cls",
        [OptionalPart, NestedByAnnotation, DictPart, ListPart, SetPart, UnlengthedPart],
    )
    def test_a_field_that_is_not_unique(self, test_domain, value_object_cls):
        shop_cls = register_aggregate(
            test_domain, value_object_cls | None, field(default=None)
        )

        test_domain.init(traverse=False)

        assert shop_cls().held is None

    def test_a_default_that_is_not_none(self, test_domain):
        class Checksum(ValueObject):
            digest: str = field(max_length=64)
            algorithm: str = field(default="sha256", max_length=20)
            rounds: Integer(default=1)

        shop_cls = register_aggregate(test_domain, *annotated(Checksum))

        test_domain.init(traverse=False)

        assert shop_cls(held=Checksum(digest="a")).held.rounds == 1

    def test_a_computed_field(self, test_domain):
        class Seat(ValueObject):
            number: int

            @computed
            def label(self) -> str | None:
                return f"seat {self.number}"

        shop_cls = register_aggregate(test_domain, *annotated(Seat))

        test_domain.init(traverse=False)

        assert shop_cls(held=Seat(number=4)).held.label == "seat 4"

    def test_an_abstract_aggregate(self):
        class Venue(Aggregate, abstract=True):
            held: OptionalPart = field(unique=True)

        assert Venue.meta_.abstract is True


def test_an_entity_of_an_event_sourced_aggregate_gets_the_event_sourcing_error():
    domain = Domain(name="Malls")

    class Mall(Aggregate, event_sourced=True):
        shops: list["Shop"] = field(default_factory=list)

    class Shop(Entity, part_of=Mall):
        held: OptionalPart = field(unique=True)

    domain.register(Mall)
    domain.register(Shop)

    message = refusal(domain)

    assert "event" in message
    assert "`OptionalPart.part`" not in message


@pytest.mark.basic_storage
class TestTheRepositoryCheck:
    @pytest.fixture
    def shop_cls(self, test_domain):
        shop_cls = register_aggregate(
            test_domain, Phone | None, field(unique=True, default=None)
        )
        test_domain.init(traverse=False)
        return shop_cls

    @pytest.fixture(autouse=True)
    def tables(self, shop_cls, db):
        yield

    def test_an_equal_value_raises_a_validation_error(self, test_domain, shop_cls):
        repository = test_domain.repository_for(shop_cls)
        repository.add(shop_cls(held=Phone(country_code="+91", number="1")))

        with pytest.raises(ValidationError) as exc:
            repository.add(shop_cls(held=Phone(country_code="+91", number="1")))

        assert list(exc.value.messages) == ["held"]
        assert repository.query.all().total == 1

    def test_a_value_that_differs_in_one_column_is_saved(self, test_domain, shop_cls):
        repository = test_domain.repository_for(shop_cls)
        repository.add(shop_cls(held=Phone(country_code="+91", number="1")))
        repository.add(shop_cls(held=Phone(country_code="+44", number="1")))
        repository.add(shop_cls(held=Phone(country_code="+91", number="2")))

        assert repository.query.all().total == 3
