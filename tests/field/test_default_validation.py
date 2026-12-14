"""``KINDS`` leaves out value objects, which validate defaults already and have their own tests.

``ALL_KINDS`` adds them for the checks that run when a class is created.
"""

import datetime
from enum import Enum
from typing import Any, ClassVar, Literal

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    Auto,
    DateTime,
    Identifier,
    Integer,
    List,
    String,
    field,
)
from protean.utils.mixins import handle

KINDS = [
    "aggregate",
    "entity",
    "command",
    "event",
    "projection",
    "query",
    "process_manager",
]

ALL_KINDS = [*KINDS, "value_object"]


class Holder(BaseAggregate):
    name = String()


class HolderCreated(BaseEvent):
    holder_id = Identifier()


class Board(BaseProjection):
    board_id = Identifier(identifier=True)


def _build(test_domain, kind: str, fields: dict[str, Any]) -> type:
    """Register a class of ``kind`` that declares ``fields`` and return it."""
    test_domain.register(Holder)
    test_domain.register(HolderCreated, part_of=Holder)
    namespace = dict(fields)

    if kind == "aggregate":
        cls = type("Subject", (BaseAggregate,), namespace)
        test_domain.register(cls)
    elif kind == "entity":
        cls = type("Subject", (BaseEntity,), namespace)
        test_domain.register(cls, part_of=Holder)
    elif kind == "command":
        cls = type("Subject", (BaseCommand,), namespace)
        test_domain.register(cls, part_of=Holder)
    elif kind == "event":
        cls = type("Subject", (BaseEvent,), namespace)
        test_domain.register(cls, part_of=Holder)
    elif kind == "projection":
        namespace["subject_id"] = Identifier(identifier=True)
        cls = type("Subject", (BaseProjection,), namespace)
        test_domain.register(cls)
    elif kind == "value_object":
        cls = type("Subject", (BaseValueObject,), namespace)
        test_domain.register(cls)
    elif kind == "query":
        test_domain.register(Board)
        cls = type("Subject", (BaseQuery,), namespace)
        test_domain.register(cls, part_of=Board)
    else:
        namespace["holder_id"] = Identifier()

        @handle(HolderCreated, start=True, correlate="holder_id")
        def on_created(self, event: HolderCreated) -> None:
            self.holder_id = event.holder_id

        namespace["on_created"] = on_created
        cls = type("Subject", (BaseProcessManager,), namespace)
        test_domain.register(cls, stream_categories=["test::holder"])

    test_domain.init(traverse=False)
    return cls


def _construct(cls: type, **kwargs: Any) -> Any:
    # A projection needs its identifier. The other kinds generate or skip theirs.
    if issubclass(cls, BaseProjection):
        kwargs.setdefault("subject_id", "1")
    return cls(**kwargs)


BAD_DEFAULTS = [
    pytest.param(String(default=5), id="string-default-int"),
    pytest.param(Integer(default="many"), id="integer-default-word"),
    pytest.param(String(default=lambda: 7), id="string-callable-default-int"),
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("field", BAD_DEFAULTS)
def test_a_default_of_the_wrong_type_raises_at_creation(test_domain, kind, field):
    cls = _build(test_domain, kind, {"qty": field})

    with pytest.raises(ValidationError) as exc:
        _construct(cls)

    assert list(exc.value.messages) == ["qty"]
    assert "required" not in exc.value.messages["qty"][0]


@pytest.mark.parametrize("field", BAD_DEFAULTS)
def test_a_process_manager_started_by_an_event_validates_its_defaults(
    test_domain, field
):
    cls = _build(test_domain, "process_manager", {"qty": field})

    with pytest.raises(ValidationError) as exc:
        cls._load_or_create("abc", is_start=True)

    assert list(exc.value.messages) == ["qty"]


def test_a_process_manager_started_by_an_event_coerces_its_defaults(test_domain):
    cls = _build(
        test_domain,
        "process_manager",
        {"qty": Integer(default="3"), "label": String(default="draft")},
    )

    pm = cls._load_or_create("abc", is_start=True)

    assert pm.qty == 3
    assert isinstance(pm.qty, int)
    assert pm.label == "draft"


def test_a_process_manager_reports_a_value_of_the_wrong_type_by_field(test_domain):
    cls = _build(test_domain, "process_manager", {"qty": Integer()})

    with pytest.raises(ValidationError) as exc:
        _construct(cls, qty="many")

    assert list(exc.value.messages) == ["qty"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_valid_default_applies_unchanged(test_domain, kind):
    cls = _build(test_domain, kind, {"label": String(default="draft")})

    assert _construct(cls).label == "draft"


@pytest.mark.parametrize("kind", KINDS)
def test_a_default_is_coerced_like_an_assigned_value(test_domain, kind):
    cls = _build(test_domain, kind, {"qty": Integer(default="3")})

    from_default = _construct(cls).qty
    assert from_default == 3
    assert isinstance(from_default, int)
    assert from_default == _construct(cls, qty="3").qty


@pytest.mark.parametrize("kind", KINDS)
def test_an_optional_field_without_a_default_starts_as_none(test_domain, kind):
    cls = _build(test_domain, kind, {"note": String()})

    assert _construct(cls).note is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_default_of_none_starts_as_none(test_domain, kind):
    cls = _build(test_domain, kind, {"note": String(default=None)})

    assert _construct(cls).note is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_field_with_a_default_of_none_accepts_none(test_domain, kind):
    # A default of None makes the field Optional, so an explicit None passes too.
    cls = _build(test_domain, kind, {"note": String(default=None)})

    assert _construct(cls, note=None).note is None


@pytest.mark.parametrize("kind", ["aggregate", "entity", "projection"])
def test_a_field_with_a_default_of_none_accepts_a_later_none(test_domain, kind):
    cls = _build(test_domain, kind, {"qty": Integer(default=None)})
    subject = _construct(cls, qty=3)

    subject.qty = None

    assert subject.qty is None


DATETIME_LISTS = [
    pytest.param(List(content_type=DateTime(), default=None), id="flat"),
    pytest.param(
        List(content_type=List(content_type=DateTime()), default=None), id="nested"
    ),
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("field", DATETIME_LISTS)
def test_a_datetime_list_with_a_default_of_none_starts_as_none(
    test_domain, kind, field
):
    cls = _build(test_domain, kind, {"stamps": field})

    assert _construct(cls).stamps is None
    assert _construct(cls, stamps=None).stamps is None


def test_an_identifier_with_a_default_of_none_starts_as_none(test_domain):
    # The database assigns this identifier, so the object holds None until then.
    cls = _build(
        test_domain, "aggregate", {"code": Identifier(identifier=True, default=None)}
    )

    assert _construct(cls).code is None


def test_an_auto_increment_identifier_starts_as_none(test_domain):
    cls = _build(
        test_domain,
        "aggregate",
        {"number": Auto(identifier=True, increment=True)},
    )

    assert _construct(cls).number is None


def _declare(annotation: Any, value: Any = ..., name: str = "quantity") -> dict:
    """Return a class namespace that annotates ``name``, with ``value`` as its default."""
    namespace: dict[str, Any] = {"__annotations__": {name: annotation}}
    if value is not ...:
        namespace[name] = value
    return namespace


def _creation_error(test_domain, kind: str, namespace: dict) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        _build(test_domain, kind, namespace)
    return str(exc.value)


class _ListOfTags(list):
    pass


class _DictOfCounts(dict):
    pass


MUTABLE_DEFAULTS = [
    pytest.param("tags", list[str], [], id="empty-list"),
    pytest.param("counts", dict[str, int], {}, id="empty-dict"),
    pytest.param("labels", set[str], set(), id="empty-set"),
    pytest.param("tags", list[str], ["a"], id="non-empty-list"),
    pytest.param("tags", list[str], field(default=[]), id="field-default-list"),
    pytest.param("tags", list[str], _ListOfTags(), id="list-subclass"),
    pytest.param("counts", dict[str, int], _DictOfCounts(), id="dict-subclass"),
]


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize(("name", "annotation", "value"), MUTABLE_DEFAULTS)
def test_a_mutable_default_raises_at_creation(
    test_domain, kind, name, annotation, value
):
    message = _creation_error(test_domain, kind, _declare(annotation, value, name=name))

    assert f"`{name}`" in message
    assert "default_factory" in message


def _make_name() -> str:
    return "Ann"


CALLABLE_DEFAULTS = [
    pytest.param(datetime.date, field(default=datetime.date.today), id="date-today"),
    pytest.param(list[str], field(default=list), id="class"),
    pytest.param(str, _make_name, id="bare-function"),
]


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize(("annotation", "value"), CALLABLE_DEFAULTS)
def test_a_callable_default_raises_at_creation(test_domain, kind, annotation, value):
    message = _creation_error(test_domain, kind, _declare(annotation, value))

    assert "`quantity`" in message
    assert "default_factory" in message


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_default_of_the_wrong_type_raises_at_creation_on_the_annotation_form(
    test_domain, kind
):
    message = _creation_error(test_domain, kind, _declare(int, "one"))

    assert "`quantity`" in message
    assert "'one'" in message


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_default_of_none_raises_when_the_annotation_does_not_accept_none(
    test_domain, kind
):
    message = _creation_error(test_domain, kind, _declare(int, None))

    assert "`quantity`" in message


def test_a_default_that_fails_the_field_pattern_raises(test_domain):
    message = _creation_error(
        test_domain, "aggregate", _declare(str, field(default="A1", pattern=r"^\d+$"))
    )

    assert "`quantity`" in message


def test_a_default_outside_a_literal_raises(test_domain):
    message = _creation_error(
        test_domain, "aggregate", _declare(Literal["small", "large"], "huge")
    )

    assert "`quantity`" in message


class Shade(Enum):
    LIGHT = "LIGHT"


def test_a_wrong_default_on_an_annotation_without_a_spec_raises(test_domain):
    message = _creation_error(test_domain, "aggregate", _declare(Shade, "DARK"))

    assert "`quantity`" in message


def test_a_date_default_that_does_not_parse_raises(test_domain):
    message = _creation_error(
        test_domain, "aggregate", _declare(datetime.date, "not a date")
    )

    assert "`quantity`" in message


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_default_of_none_is_valid_when_the_annotation_accepts_none(test_domain, kind):
    cls = _build(test_domain, kind, _declare(int | None, None))

    assert _construct(cls).quantity is None


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_default_is_coerced_on_the_annotation_form(test_domain, kind):
    cls = _build(test_domain, kind, _declare(int, "3"))

    quantity = _construct(cls).quantity
    assert quantity == 3
    assert isinstance(quantity, int)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_factory_value_of_the_wrong_type_raises_when_an_instance_is_built(
    test_domain, kind
):
    cls = _build(test_domain, kind, _declare(int, field(default_factory=lambda: "one")))

    with pytest.raises(ValidationError) as exc:
        _construct(cls)

    assert list(exc.value.messages) == ["quantity"]


def test_a_factory_is_called_once_for_each_instance_and_never_at_creation(
    test_domain,
):
    calls: list[int] = []

    def count() -> int:
        calls.append(1)
        return len(calls)

    cls = _build(test_domain, "aggregate", _declare(int, field(default_factory=count)))
    assert calls == []

    first, second = _construct(cls), _construct(cls)

    assert len(calls) == 2
    assert (first.quantity, second.quantity) == (1, 2)


def test_a_list_factory_gives_each_instance_its_own_list(test_domain):
    cls = _build(
        test_domain,
        "aggregate",
        _declare(list[str], field(default_factory=list), name="tags"),
    )
    first, second = _construct(cls), _construct(cls)

    first.tags.append("vip")

    assert second.tags == []


class _Order(BaseAggregate):
    status: "OrderStatus" = "UNKNOWN"


class OrderStatus(Enum):
    PLACED = "PLACED"


def test_a_default_on_a_class_defined_later_is_checked_at_instance_build(test_domain):
    test_domain.register(_Order)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        _Order()

    assert list(exc.value.messages) == ["status"]


class _Shipment(BaseAggregate):
    parcels: list["_Parcel"] | None = None


class _Parcel(BaseValueObject):
    weight: int | None = None


def test_a_default_under_a_nested_forward_reference_is_checked_at_instance_build(
    test_domain,
):
    test_domain.register(_Shipment)
    test_domain.register(_Parcel)
    test_domain.init(traverse=False)

    assert _Shipment().parcels is None


class _Leg(BaseValueObject):
    next_leg: "_NextLeg | None" = None


class _Route(BaseAggregate):
    first_leg: _Leg | None = None


class _NextLeg(BaseValueObject):
    label: str | None = None


def test_a_default_of_a_class_pydantic_cannot_build_yet_is_checked_at_instance_build(
    test_domain,
):
    test_domain.register(_Route)
    test_domain.register(_Leg)
    test_domain.register(_NextLeg)
    test_domain.init(traverse=False)

    route = _Route(first_leg=_Leg(next_leg=_NextLeg(label="dock")))

    assert _Route().first_leg is None
    assert route.first_leg.next_leg.label == "dock"


class _Stop(BaseValueObject):
    city: str | None = None


class _Itinerary(BaseAggregate):
    stop: _Stop = ...


def test_an_ellipsis_default_on_an_annotation_without_a_spec_is_required(
    test_domain,
):
    test_domain.register(_Itinerary)
    test_domain.register(_Stop)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        _Itinerary()

    assert list(exc.value.messages) == ["stop"]
    assert _Itinerary(stop=_Stop(city="Pune")).stop.city == "Pune"


class _Gauge(BaseAggregate):
    reading: int = property(lambda self: 7)


def test_a_descriptor_default_is_checked_at_instance_build(test_domain):
    test_domain.register(_Gauge)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        _Gauge()

    assert list(exc.value.messages) == ["reading"]


OLD_FORM_DEFAULTS = [
    pytest.param(String(default=lambda: "generated"), "generated", id="callable"),
    pytest.param(List(content_type=String, default=[]), [], id="list"),
    pytest.param(Integer(default=None), None, id="none"),
]


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize(("declaration", "expected"), OLD_FORM_DEFAULTS)
def test_an_old_form_default_keeps_its_behaviour(
    test_domain, kind, declaration, expected
):
    cls = _build(test_domain, kind, {"value": declaration})

    assert _construct(cls).value == expected


def test_an_old_form_list_default_is_copied_for_each_instance(test_domain):
    cls = _build(
        test_domain, "aggregate", {"tags": List(content_type=String, default=[])}
    )
    first, second = _construct(cls), _construct(cls)

    first.tags.append("vip")

    assert second.tags == []


def test_a_class_variable_and_a_private_attribute_keep_their_mutable_defaults(
    test_domain,
):
    namespace = {
        "__annotations__": {"registry": ClassVar[list[str]], "_cache": dict},
        "registry": [],
        "_cache": {},
    }
    cls = _build(test_domain, "aggregate", namespace)

    assert cls.registry == []


def test_a_subclass_inherits_a_valid_default(test_domain):
    class Parent(BaseAggregate):
        quantity: int = 3

    class Child(Parent):
        label: str = "draft"

    test_domain.register(Child)
    test_domain.init(traverse=False)

    assert Child().quantity == 3
