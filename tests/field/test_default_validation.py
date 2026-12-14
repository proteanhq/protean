"""``KINDS`` leaves out value objects, which validate defaults already and have their own tests.

``ALL_KINDS`` adds them for the checks that run when a class is created.
"""

import datetime
import sys
import types
from collections import defaultdict
from collections.abc import Callable
from enum import Enum
from typing import Annotated, Any, ClassVar, ForwardRef, Literal, Optional

import pytest
from pydantic import (
    BaseModel,
    ConfigDict,
    field_serializer,
    field_validator,
    validator,
)
from pydantic import Field as PydanticField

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
from protean.utils.class_form import FRAMEWORK_BUILT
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


def test_a_callable_default_hint_shows_how_to_hold_the_callable(module):
    class Carrier:
        pass

    with pytest.raises(IncorrectUsageError) as exc:
        _define(module, "Order", BaseAggregate, _declare(type, Carrier, "carrier"))

    assert "`field(default_factory=lambda: Carrier)`" in str(exc.value)


class Priority(Enum):
    LOW = 1

    def __call__(self) -> int:
        return self.value


def test_a_callable_value_that_is_not_a_function_or_class_is_a_value(test_domain):
    cls = _build(test_domain, "aggregate", _declare(Priority, Priority.LOW))

    assert _construct(cls).quantity is Priority.LOW


def test_a_mutable_default_hint_names_the_default_type(test_domain):
    message = _creation_error(
        test_domain,
        "aggregate",
        _declare(dict[str, list[str]], defaultdict(list), name="index"),
    )

    assert "field(default_factory=defaultdict)" in message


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
    assert "which the field rejects: Input should be a valid integer" in message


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


@pytest.fixture
def module(monkeypatch) -> types.ModuleType:
    """Return an empty module that test classes resolve their annotations against."""
    scratch = types.ModuleType("tests.field.forward_references")
    monkeypatch.setitem(sys.modules, scratch.__name__, scratch)
    return scratch


def _define(module: types.ModuleType, name: str, base: type, namespace: dict) -> Any:
    """Create a class in ``module``, so its string annotations resolve there."""
    cls = type(name, (base,), {"__module__": module.__name__, **namespace})
    setattr(module, name, cls)
    return cls


def test_a_default_on_a_class_defined_later_is_checked_at_instance_build(
    test_domain, module
):
    order = _define(
        module, "Order", BaseAggregate, _declare("OrderStatus", "UNKNOWN", "status")
    )
    module.OrderStatus = Enum("OrderStatus", {"PLACED": "PLACED"})
    test_domain.register(order)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        order()

    assert list(exc.value.messages) == ["status"]


def test_a_default_under_a_nested_forward_reference_is_checked_at_instance_build(
    test_domain, module
):
    shipment = _define(
        module,
        "Shipment",
        BaseAggregate,
        _declare(list[ForwardRef("Parcel")] | None, None),
    )
    parcel = _define(module, "Parcel", BaseValueObject, _declare(int | None, None))
    test_domain.register(shipment)
    test_domain.register(parcel)
    test_domain.init(traverse=False)

    assert shipment().quantity is None


def test_a_default_of_a_class_pydantic_cannot_build_yet_is_checked_at_instance_build(
    test_domain, module
):
    leg = _define(
        module, "Leg", BaseValueObject, _declare("NextLeg | None", None, "next_leg")
    )
    route = _define(module, "Route", BaseAggregate, _declare(leg | None, None, "leg"))
    next_leg = _define(
        module, "NextLeg", BaseValueObject, _declare(str | None, None, "label")
    )
    for cls in (route, leg, next_leg):
        test_domain.register(cls)
    test_domain.init(traverse=False)

    built = route(leg=leg(next_leg=next_leg(label="dock")))

    assert route().leg is None
    assert built.leg.next_leg.label == "dock"


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param("int", id="string"),
        pytest.param(Optional["int"], id="nested-string"),
        pytest.param(list["int"] | None, id="string-in-a-generic"),
    ],
)
def test_a_string_annotation_that_resolves_is_checked_at_creation(
    test_domain, module, annotation
):
    with pytest.raises(IncorrectUsageError) as exc:
        _define(module, "Order", BaseAggregate, _declare(annotation, "one"))

    assert "`quantity`" in str(exc.value)
    assert "which the field rejects" in str(exc.value)


def test_a_string_inside_annotated_is_checked_at_creation(module):
    annotation = Annotated["int", PydanticField(ge=5)]

    with pytest.raises(IncorrectUsageError) as exc:
        _define(module, "Order", BaseAggregate, _declare(annotation, 1))

    assert "greater than or equal to 5" in str(exc.value)


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(Callable[[ForwardRef("int")], int] | None, id="callable"),
        pytest.param(
            Annotated[ForwardRef("Later"), PydanticField(ge=1)], id="annotated"
        ),
    ],
)
def test_a_string_annotation_that_cannot_be_rebuilt_defers_its_check(
    module, annotation
):
    order = _define(module, "Order", BaseAggregate, _declare(annotation, None))

    assert order.model_fields["quantity"].default is None


def test_an_alias_that_refers_to_itself_reaches_pydantic(module):
    # The check stops at the repeated name and leaves the alias to Pydantic.
    module.Tags = list[ForwardRef("Tags")]

    with pytest.raises(RecursionError, match="recursive type alias"):
        _define(module, "Order", BaseAggregate, _declare("Tags", None))


def test_a_mutable_default_raises_when_the_annotation_does_not_resolve(module):
    with pytest.raises(IncorrectUsageError) as exc:
        _define(module, "Order", BaseAggregate, _declare("Later", [], "tags"))

    assert "mutable default" in str(exc.value)


def test_a_class_variable_string_that_does_not_resolve_keeps_its_default(module):
    order = _define(
        module, "Order", BaseAggregate, _declare("ClassVar[list[Later]]", [], "tags")
    )

    assert order.tags == []


def test_a_string_that_names_class_var_without_brackets_is_a_field(module):
    with pytest.raises(IncorrectUsageError) as exc:
        _define(
            module, "Order", BaseAggregate, _declare("ClassVar | Later", [], "tags")
        )

    assert "mutable default" in str(exc.value)


def test_an_ellipsis_default_on_an_annotation_without_a_spec_is_required(
    test_domain,
):
    class Stop(BaseValueObject):
        city: str | None = None

    class Itinerary(BaseAggregate):
        stop: Stop = ...

    test_domain.register(Itinerary)
    test_domain.register(Stop)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Itinerary()

    assert list(exc.value.messages) == ["stop"]
    assert Itinerary(stop=Stop(city="Pune")).stop.city == "Pune"


def test_a_descriptor_default_is_checked_at_instance_build(test_domain):
    class Gauge(BaseAggregate):
        reading: int = property(lambda self: 7)

    test_domain.register(Gauge)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Gauge()

    assert list(exc.value.messages) == ["reading"]


PYDANTIC_FIELD_DEFAULTS = [
    pytest.param(list[str], PydanticField(default=[]), "mutable default", id="list"),
    pytest.param(int, PydanticField(default="one"), "field rejects", id="wrong-type"),
    pytest.param(
        Annotated[list[str], PydanticField(default=[])],
        ...,
        "mutable default",
        id="annotated-list",
    ),
    pytest.param(
        Annotated[int, PydanticField(default="one")],
        ...,
        "field rejects",
        id="annotated-wrong-type",
    ),
    pytest.param(
        Annotated[int, PydanticField(ge=5)], 1, "field rejects", id="annotated-rule"
    ),
    pytest.param(int, PydanticField(default=1, ge=5), "field rejects", id="rule"),
]


@pytest.mark.parametrize(("annotation", "value", "reason"), PYDANTIC_FIELD_DEFAULTS)
def test_a_pydantic_field_default_is_checked_at_creation(
    test_domain, annotation, value, reason
):
    message = _creation_error(test_domain, "aggregate", _declare(annotation, value))

    assert "`quantity`" in message
    assert reason in message
    assert "FieldInfo" not in message


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(PydanticField(default_factory=lambda: "one"), id="factory"),
        pytest.param(
            PydanticField(default="one", validate_default=False),
            id="validate-default-off",
        ),
    ],
)
def test_a_pydantic_field_default_that_pydantic_does_not_validate_builds(
    test_domain, value
):
    cls = _build(test_domain, "aggregate", _declare(int, value))

    assert cls.model_fields["quantity"].annotation is int


def test_a_plain_default_beside_annotated_validate_default_off_builds(test_domain):
    annotation = Annotated[int, PydanticField(validate_default=False)]
    cls = _build(test_domain, "aggregate", _declare(annotation, "one"))

    assert cls.model_fields["quantity"].default == "one"


def test_the_check_applies_the_class_model_config(test_domain):
    namespace = _declare(str, 5)
    namespace["model_config"] = ConfigDict(coerce_numbers_to_str=True)
    cls = _build(test_domain, "aggregate", namespace)

    assert _construct(cls).quantity == "5"


def test_a_strict_model_config_refuses_a_default_it_would_coerce(test_domain):
    namespace = _declare(int, "5")
    namespace["model_config"] = ConfigDict(strict=True)

    message = _creation_error(test_domain, "aggregate", namespace)

    assert "Input should be a valid integer" in message


def test_a_subclass_that_assigns_an_inherited_field_a_mutable_default_raises():
    class Parent(BaseAggregate):
        tags: list[str] = field(default_factory=list)

    with pytest.raises(IncorrectUsageError) as exc:

        class Child(Parent):
            tags = []

    assert "Field `tags` has the mutable default" in str(exc.value)


class _Point(BaseModel):
    x: int = 0


def test_a_default_of_a_pydantic_model_is_checked_with_its_own_config(test_domain):
    cls = _build(test_domain, "aggregate", _declare(_Point, _Point(x=1), "origin"))

    assert _construct(cls).origin.x == 1


def test_a_subclass_that_assigns_an_inherited_field_a_wrong_value_raises():
    class Parent(BaseAggregate):
        code: str = field(max_length=3)

    with pytest.raises(IncorrectUsageError) as exc:

        class Child(Parent):
            code = "toolong"

    assert "Field `code` has the default `'toolong'`" in str(exc.value)


def test_a_subclass_that_redeclares_an_inherited_field_with_a_field_function_builds(
    test_domain,
):
    class Parent(BaseAggregate):
        label: str = "draft"

    class Child(Parent):
        label = String(default="final")

    test_domain.register(Child)
    test_domain.init(traverse=False)

    assert Child().label == "final"


class _Tagged:
    tags: list[str] = []


class _Labelled:
    label: str = "draft"
    note: str | None
    _cache: dict = {}
    registry: ClassVar[list[str]] = []
    code = String(default="A1")


def test_a_mixin_field_with_a_mutable_default_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Order(BaseAggregate, _Tagged):
            pass

    assert "Field `tags` has the mutable default" in str(exc.value)


def test_a_mixin_field_with_a_valid_default_builds(test_domain):
    class Order(BaseAggregate, _Labelled):
        pass

    test_domain.register(Order)
    test_domain.init(traverse=False)

    assert Order(note="gift").label == "draft"


class _ReTagged(_Tagged):
    tags: tuple[str, ...] = ()


def test_a_mixin_field_that_a_subclass_redeclares_checks_only_the_redeclaration(
    test_domain,
):
    class Order(BaseAggregate, _ReTagged):
        pass

    test_domain.register(Order)
    test_domain.init(traverse=False)

    assert Order().tags == ()


def _framework_built(name: str, base: type, namespace: dict) -> type:
    return type(name, (base,), {FRAMEWORK_BUILT: True, **namespace})


def test_a_class_the_framework_builds_keeps_its_copied_defaults():
    cls = _framework_built("Copied", BaseAggregate, _declare(list[str], [], "tags"))

    assert cls.model_fields["tags"].default == []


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


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(ClassVar[list[str]], id="class-var"),
        pytest.param(Annotated[ClassVar[list[str]], "metadata"], id="annotated"),
    ],
)
def test_a_class_variable_and_a_private_attribute_keep_their_mutable_defaults(
    test_domain, annotation
):
    namespace = {
        "__annotations__": {"registry": annotation, "_cache": dict},
        "registry": [],
        "_cache": {},
    }
    cls = _build(test_domain, "aggregate", namespace)

    assert cls.registry == []


def test_an_iterator_default_keeps_its_items_after_the_check(test_domain):
    cls = _build(test_domain, "aggregate", _declare(list[int], iter([1, 2]), "ids"))

    assert _construct(cls).ids == [1, 2]


def test_a_subclass_inherits_a_valid_default(test_domain):
    class Parent(BaseAggregate):
        quantity: int = 3

    class Child(Parent):
        label: str = "draft"

    test_domain.register(Child)
    test_domain.init(traverse=False)

    assert Child().quantity == 3


def test_a_subclass_checks_only_the_defaults_it_declares():
    # The check refuses ``tags = []``, so a check that read inherited defaults
    # would raise for the child.
    parent = _framework_built("Parent", BaseAggregate, _declare(list[str], [], "tags"))

    class Child(parent):
        label: str = "draft"

    assert Child.model_fields["tags"].default == []


def _word_to_number(cls: type, value: Any) -> Any:
    return 1 if value == "one" else value


@pytest.mark.parametrize("kind", ALL_KINDS)
@pytest.mark.parametrize("mode", ["before", "wrap", "plain"])
def test_a_default_that_a_field_validator_converts_builds(test_domain, kind, mode):
    if mode == "wrap":

        def convert(cls: type, value: Any, handler: Any) -> Any:
            return handler(_word_to_number(cls, value))

    else:
        convert = _word_to_number
    namespace = {
        **_declare(int, "one", "quantity"),
        "convert": field_validator("quantity", mode=mode)(classmethod(convert)),
    }
    cls = _build(test_domain, kind, namespace)

    assert _construct(cls).quantity == 1


def test_an_inherited_field_validator_lets_a_subclass_default_build(test_domain):
    class Parent(BaseAggregate):
        quantity: int = 2

        @field_validator("*", mode="before")
        @classmethod
        def convert(cls, value: Any) -> Any:
            return _word_to_number(cls, value)

    class Child(Parent):
        quantity: int = "one"

    test_domain.register(Child)
    test_domain.init(traverse=False)

    assert Child().quantity == 1


def test_a_subclass_after_validator_overrides_an_inherited_before_validator():
    class Parent(BaseAggregate):
        quantity: int = 2

        @field_validator("quantity", mode="before")
        @classmethod
        def convert(cls, value: Any) -> Any:
            return _word_to_number(cls, value)

    with pytest.raises(IncorrectUsageError) as exc:

        class Child(Parent):
            quantity: int = "one"

            @field_validator("quantity")
            @classmethod
            def convert(cls, value: Any) -> Any:
                return value

    assert "Field `quantity` has the default `'one'`" in str(exc.value)


def test_an_after_validator_leaves_the_default_check_in_place():
    with pytest.raises(IncorrectUsageError) as exc:

        class Order(BaseAggregate):
            quantity: int = "one"

            @field_validator("quantity")
            @classmethod
            def convert(cls, value: Any) -> Any:
                return value

    assert "Field `quantity` has the default `'one'`" in str(exc.value)


def test_a_field_serializer_leaves_the_default_check_in_place():
    with pytest.raises(IncorrectUsageError) as exc:

        class Order(BaseAggregate):
            quantity: int = "one"

            @field_serializer("quantity")
            def serialize(self, value: Any) -> Any:
                return value

    assert "Field `quantity` has the default `'one'`" in str(exc.value)


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_a_default_that_a_pre_validator_converts_builds(test_domain):
    class Order(BaseAggregate):
        quantity: int = "one"

        @validator("quantity", pre=True)
        @classmethod
        def convert(cls, value: Any) -> Any:
            return _word_to_number(cls, value)

    test_domain.register(Order)
    test_domain.init(traverse=False)

    assert Order().quantity == 1


class _Uncopyable:
    def __deepcopy__(self, memo: dict[int, Any]) -> Any:
        raise TypeError("cannot copy")


@pytest.mark.parametrize("kind", KINDS)
def test_a_default_that_does_not_copy_waits_for_instance_build(test_domain, kind):
    default = _Uncopyable()
    cls = _build(test_domain, kind, _declare(int, default))

    assert cls.model_fields["quantity"].default is default
