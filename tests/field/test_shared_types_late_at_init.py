"""A shared type declared after its class gives the field that an earlier one gives, at ``Domain.init()``."""

import sys
from datetime import time
from typing import TypeAliasType, get_args

import pytest

from protean import Domain
from protean.core.value_object import value_object_from_entity
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import HasMany, HasOne
from protean.utils.reflection import id_field

from .late_shared_types import build_module, info_of, spec_of, without_module

TYPES = """
from datetime import date, datetime, time as PlainTime, timedelta
from decimal import Decimal
from uuid import UUID

class Color(Enum):
    RED = "red"

class Geo(ValueObject):
    lat: float

class Part(Entity):
    label: str = "part"

type Opens = PlainTime
type Price = Decimal
type Moment = datetime
type Count = int
type Flag = bool
type Name = str
type Shade = Color
type Place = Geo
type Inner = PlainTime
type Outer = Inner
type Names = list[Name]
type Piece = Part
type Pieces = list[Part]
type Quoted = list["Geo"]
type Many[T] = list[T]
type Email = Annotated[str, field(max_length=8)]
type WorkEmail = Email
type Tight = Annotated[Email, field(description="Tight")]
type Key = Annotated[str, auto()]
type Broken = Missing
"""

# The value object that an embedding owner rebuilds after.
WINDOW = """
class Window(ValueObject):
    opens: PlainTime | None = None
"""

OWNERS = {
    "plain aggregate": ("Aggregate", ""),
    "embedding aggregate": ("Aggregate", "    window: Window | None = None"),
    "value object": ("ValueObject", ""),
    "embedding value object": ("ValueObject", "    window: Window | None = None"),
    "entity": ("Entity", ""),
    "event": ("Event", ""),
    "embedding event": ("Event", "    window: Window | None = None"),
}
AGGREGATES = ["plain aggregate", "embedding aggregate"]


@pytest.fixture(autouse=True)
def forget_modules():
    yield
    for name in ("early_module", "late_module"):
        sys.modules.pop(name, None)


def declare(late, owner="plain aggregate", *lines, extra=""):
    """Return the module whose class ``Slot``, of the kind ``owner``, holds the fields ``lines``."""
    base, embeds = OWNERS[owner]
    body = "\n".join(f"    {line}" for line in lines)
    classes = f"{WINDOW}\nclass Slot({base}):\n{body}\n{embeds}\n"
    if base != "Aggregate":
        held = "pass" if base == "Event" else "slot: Slot | None = None"
        classes += f"class Root(Aggregate):\n    {held}\n"
    name = "late_module" if late else "early_module"
    return build_module(name, TYPES, classes + extra, late=late)


def initialize(module, *names):
    domain = Domain(name="Late")
    if hasattr(module, "Root"):
        domain.register(module.Root)
        if module.Slot.element_type.value in ("ENTITY", "EVENT"):
            domain.register(module.Slot, part_of=module.Root)
        else:
            domain.register(module.Slot)
    else:
        domain.register(module.Slot)
    for name in names:
        domain.register(getattr(module, name))
    domain.init(traverse=False)
    return domain


def init_error(late, owner, *lines):
    """Return the message that the declaration raises, at class creation or at init."""
    with pytest.raises(IncorrectUsageError) as exc:
        initialize(declare(late, owner, *lines))
    return without_module(str(exc.value))


def holds_alias(annotation):
    return isinstance(annotation, TypeAliasType) or any(
        map(holds_alias, get_args(annotation))
    )


def assert_no_alias(cls):
    assert cls.model_fields
    assert [n for n, i in cls.model_fields.items() if holds_alias(i.annotation)] == []


@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize(
    "line",
    [
        "x: Opens | None = None",
        "x: Price | None = None",
        "x: Moment | None = None",
        "x: Opens",
        "x: Count = 5",
        "x: Flag = False",
        "x: Name",
        "x: Shade | None = None",
        "x: Place | None = None",
        "x: Outer | None = None",
        "x: Names",
        "x: Names | None = None",
        "x: list[Opens]",
        "x: list[Name] | None = None",
        "x: set[Count]",
        "x: dict[str, Price]",
        "x: Count = ...",
        "x: Name = field(max_length=5)",
        "x: list[Name] = field(default_factory=list)",
        "x: Opens | None = field(description='Opening time')",
    ],
)
def test_the_late_field_equals_the_early_field(owner, line):
    early = declare(False, owner, line)
    late = declare(True, owner, line)
    initialize(early)
    initialize(late)

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")
    assert info_of(late.Slot, "x") == info_of(early.Slot, "x")
    assert_no_alias(late.Slot)


@pytest.mark.parametrize("owner", OWNERS)
def test_a_quoted_type_inside_the_shared_type_resolves(owner):
    late = declare(True, owner, "x: Quoted | None = None")
    early = declare(False, owner, "x: Quoted | None = None")
    initialize(early, "Geo")
    initialize(late, "Geo")

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")
    assert info_of(late.Slot, "x") == info_of(early.Slot, "x")


@pytest.mark.parametrize("owner", AGGREGATES)
def test_the_field_checks_and_keeps_a_value(owner):
    late = declare(True, owner, "x: Opens | None = None", "names: list[Name]")
    initialize(late)

    slot = late.Slot(x="09:00:00", names=["a"])

    assert slot.x == time(9)
    with pytest.raises(ValidationError) as exc:
        late.Slot(x="noon", names=[])
    assert set(exc.value.messages) == {"x", "names"}


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_identifier_is_the_identifier_of_the_aggregate(owner):
    late = declare(True, owner, "key: Name = field(identifier=True, max_length=36)")
    early = declare(False, owner, "key: Name = field(identifier=True, max_length=36)")
    initialize(late)
    initialize(early)

    assert id_field(late.Slot).field_name == "key"
    assert list(late.Slot.model_fields) == list(early.Slot.model_fields)
    assert spec_of(late.Slot, "key") == spec_of(early.Slot, "key")


@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize(
    ("line", "written"),
    [
        ("x: Email | None = None", "Annotated[str, field(max_length=8)]"),
        ("x: list[Email]", "Annotated[str, field(max_length=8)]"),
        ("x: WorkEmail", "Annotated[str, field(max_length=8)]"),
        ("x: Tight", "Annotated[Email, field(description='Tight')]"),
        ("x: Email = field(min_length=2)", "Annotated[str, field(max_length=8)]"),
    ],
)
def test_a_late_shared_type_with_options_raises(owner, line, written):
    assert init_error(True, owner, line) == (
        f"`{written}` reached Pydantic without its `field()` options. Declare each "
        "shared type before the class that uses it."
    )


@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize(
    "line",
    [
        "x: Opens | int | None = None",
        "x: list[Opens | None]",
        "x: dict[Name, str]",
        "x: Many[int]",
        "x: Annotated[Count, 'doc']",
        "x: Count = Field(gt=1)",
        "x: Count = Field(default=3, gt=1)",
        "x: Count = field(max_length=5)",
        "x: Count = 'many'",
        "x: Piece",
    ],
)
def test_a_declaration_refused_with_an_early_shared_type_is_refused(owner, line):
    assert init_error(True, owner, line) == init_error(False, owner, line)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_an_undefined_name_in_the_shared_type_is_named(owner):
    message = init_error(True, owner, "x: Broken | None = None")

    assert message == init_error(False, owner, "x: Broken | None = None")
    assert "name 'Missing' is not defined" in message


@pytest.mark.parametrize("owner", AGGREGATES)
def test_an_annotation_with_an_unknown_name_stays_pending(owner):
    late = declare(True, owner, "x: dict[str, Nowhere] | None = None", "y: Opens")

    with pytest.raises(ConfigurationError, match="Nowhere"):
        initialize(late)


@pytest.mark.parametrize("line", ["x: Opens | None = None", "x: list[Opens]"])
@pytest.mark.parametrize("window", ["", "    window: Window | None = None"])
def test_a_plain_mixin_gets_the_message_of_an_early_shared_type(line, window):
    classes = (
        f"{WINDOW}\nclass Mixin:\n    {line}\n"
        f"class Slot(Mixin, Aggregate):\n    label: str = 'a'\n{window}\n"
    )
    messages = []
    for name, late in (("early_module", False), ("late_module", True)):
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(build_module(name, TYPES, classes, late=late))
        messages.append(without_module(str(exc.value)))

    assert messages[0].startswith("Field `x` of `Mixin` is annotated")
    assert messages[0] == messages[1]


@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize(
    ("line", "kind"),
    [("x: Piece | None = None", HasOne), ("x: list[Piece]", HasMany)],
)
def test_a_late_child_entity_type_gives_a_child_field(owner, line, kind):
    built = []
    for late in (False, True):
        module = declare(late, owner, line)
        domain = Domain(name="Late")
        domain.register(module.Slot)
        domain.register(module.Part, part_of=module.Slot)
        domain.init(traverse=False)
        child = vars(module.Slot)["x"]
        assert isinstance(child, kind)
        assert child.to_cls is module.Part
        built.append(child._child_rules)

    assert built[0] == built[1]


@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize(
    "line", ["x: list[Piece] | None = None", "x: Pieces", "x: Piece | None = field()"]
)
def test_a_late_child_entity_type_in_another_form_raises(owner, line):
    assert init_error(True, owner, line) == init_error(False, owner, line)


SUBCLASSES = """
class Plain(Slot):
    pass

class Other(Slot):
    count = 7
    opens = PlainTime(9)

class OtherChild(Other):
    pass

class Required(Slot):
    count = ...
"""


SUBCLASS_NAMES = ["OtherChild", "Required", "Plain", "Other"]


@pytest.mark.parametrize(
    "names",
    [SUBCLASS_NAMES, [*SUBCLASS_NAMES, "Slot"], ["Slot", *SUBCLASS_NAMES]],
    ids=["base not registered", "base last", "base first"],
)
@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_subclass_created_before_init_gets_the_early_field(owner, names):
    subclasses = SUBCLASSES.replace("PlainTime(9)", "clock(9)")
    lines = [
        "count: Count = 5",
        "opens: Opens | None = None",
        "name: Name = field(default='a', max_length=5)",
    ]
    modules = []
    for late in (False, True):
        extra = "from datetime import time as clock\n" + subclasses
        module = declare(late, owner, *lines, extra=extra)
        domain = Domain(name="Late")
        for name in names:
            domain.register(getattr(module, name))
        domain.init(traverse=False)
        modules.append(module)

    early, late = modules
    for name in names:
        for fname in ("count", "opens", "name"):
            assert spec_of(getattr(late, name), fname) == spec_of(
                getattr(early, name), fname
            ), (name, fname)
        assert_no_alias(getattr(late, name))
    assert late.OtherChild().count == 7
    assert late.Plain().count == 5
    if "Slot" not in names:
        assert "count" not in vars(late.Slot).get("__protean_field_meta__", {})


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_second_domain_and_a_second_init_keep_the_field(owner):
    late = declare(True, owner, "x: Opens | None = None", "names: list[Name]")
    domain = initialize(late)
    built = [(spec_of(late.Slot, n), info_of(late.Slot, n)) for n in ("x", "names")]

    domain.init(traverse=False)
    domain.close()
    initialize(late)

    assert built == [
        (spec_of(late.Slot, n), info_of(late.Slot, n)) for n in ("x", "names")
    ]


@pytest.mark.parametrize("owner", AGGREGATES)
def test_check_before_init_gives_the_same_field(owner):
    early = declare(False, owner, "x: Opens | None = None")
    late = declare(True, owner, "x: Opens | None = None")
    initialize(early)
    domain = Domain(name="Late")
    domain.register(late.Slot)

    domain.check(traverse=False)
    domain.init(traverse=False)

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")


@pytest.mark.parametrize("owner", AGGREGATES)
def test_the_ir_of_the_late_field_equals_the_early_one(owner):
    lines = [
        "x: Opens | None = None",
        "names: list[Name]",
        "place: Place | None = None",
    ]
    irs = []
    for late in (False, True):
        module = declare(late, owner, *lines)
        ir = initialize(module).to_ir()
        fields = ir["clusters"][f"{module.__name__}.Slot"]["aggregate"]["fields"]
        irs.append(
            repr((fields, ir["shared_types"])).replace(module.__name__, "module")
        )

    assert "module.Opens" in irs[1]
    assert irs[0] == irs[1]


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_copy_of_the_aggregate_holds_no_shared_type(owner):
    late = declare(True, owner, "x: Opens | None = None", "count: Count = 5")
    before = value_object_from_entity(late.Slot, name="Before")
    initialize(late)
    after = value_object_from_entity(late.Slot, name="After")

    assert_no_alias(after)
    assert after(id="1", x="09:00:00").x == time(9)
    assert after(id="1").count == 5
    # The names of a copy made before init resolve in no module.
    domain = Domain(name="Copy")
    domain.register(before)
    with pytest.raises(ConfigurationError, match="undefined `Opens`"):
        domain.init(traverse=False)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_model_outside_protean_keeps_an_early_shared_type_and_refuses_a_late_one(
    owner,
):
    classes = (
        "from pydantic import BaseModel\n"
        f"{WINDOW}\nclass Outside(BaseModel):\n    x: Opens | None = None\n"
        f"class Slot(Outside, Aggregate):\n    label: str = 'a'\n{OWNERS[owner][1]}\n"
    )
    initialize(build_module("early_module", TYPES, classes, late=False))

    with pytest.raises(IncorrectUsageError, match="Field `x` of `Outside`"):
        initialize(build_module("late_module", TYPES, classes, late=True))


def test_a_field_function_keeps_its_own_type():
    classes = (
        "from protean.fields import String\n"
        "class Slot(Aggregate):\n    x: Name = String(max_length=5)\n"
    )
    late = build_module("late_module", TYPES, classes, late=True)
    early = build_module("early_module", TYPES, classes, late=False)
    initialize(late)
    initialize(early)

    assert late.Slot.__protean_field_meta__["x"].max_length == 5
    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")


@pytest.mark.parametrize("base", ["Aggregate", "ValueObject", "Event"])
def test_a_value_object_descriptor_beside_a_late_shared_type_works(base):
    classes = (
        "from protean.fields import ValueObject as Embedded\n"
        f"{WINDOW}\nclass Slot({base}):\n"
        "    x: Opens | None = None\n"
        "    hours = Embedded(Window)\n"
    )
    if base != "Aggregate":
        classes += "class Root(Aggregate):\n    label: str = 'a'\n"
    late = build_module("late_module", TYPES, classes, late=True)
    early = build_module("early_module", TYPES, classes, late=False)
    initialize(late)
    initialize(early)

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")
    slot = late.Slot(x=time(8), hours=late.Window(opens=time(9)))
    assert (slot.x, slot.hours.opens) == (time(8), time(9))


@pytest.mark.parametrize("owner", OWNERS)
def test_a_late_shared_type_with_auto_raises(owner):
    message = init_error(True, owner, "x: Key | None = None")

    assert message == (
        "`Annotated[str, auto()]` holds `auto()`. Declare `auto()` on the field, "
        "not inside `Annotated[...]`."
    )
