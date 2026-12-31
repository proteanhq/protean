"""A shared type declared after its class gives the field that an earlier one gives, at ``Domain.init()``."""

import sys
from datetime import datetime, time
from fractions import Fraction
from types import ModuleType
from typing import TypeAliasType, get_args

import pytest
from pydantic import BaseModel, Field

from protean import (
    Aggregate,
    Command,
    Domain,
    Entity,
    Event,
    Projection,
    ValueObject,
)
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import HasMany, HasOne, String, field, timestamp
from protean.fields import ValueObject as Embedded
from protean.fields.association import Association
from protean.utils.reflection import _FIELDS, id_field

from . import outside_model_in_a_function
from .late_shared_types import add_class, build_module, info_of, spec_of, without_module

OPTIONAL_WINDOW = {"window": ("Window | None", None)}

# The base class of each owner, and the field that embeds a value object.
OWNERS = {
    "plain aggregate": (Aggregate, {}),
    "embedding aggregate": (Aggregate, OPTIONAL_WINDOW),
    "value object": (ValueObject, {}),
    "embedding value object": (ValueObject, OPTIONAL_WINDOW),
    "entity": (Entity, {}),
    "event": (Event, {}),
    "embedding event": (Event, OPTIONAL_WINDOW),
    "command": (Command, {}),
    "projection": (
        Projection,
        {"key": ("str", lambda: field(identifier=True, max_length=36))},
    ),
}
# An aggregate holds an element of each other kind as a field.
STANDALONE = (Event, Command, Projection)
AGGREGATES = ["plain aggregate", "embedding aggregate"]


@pytest.fixture(autouse=True)
def forget_modules():
    yield
    for name in ("early_module", "late_module", "other_module"):
        sys.modules.pop(name, None)


def add_window(module):
    """Add the value object that an embedding owner rebuilds after."""
    add_class(module, "Window", ValueObject, {"opens": ("PlainTime | None", None)})


def declare(late, owner, fields, add_more=None):
    """Return the module whose class ``Slot``, of the kind ``owner``, holds ``fields``."""
    base, embeds = OWNERS[owner]

    def add_classes(module):
        add_window(module)
        add_class(module, "Slot", base, {**fields, **embeds})
        if base in STANDALONE:
            add_class(module, "Root", Aggregate)
        elif base is not Aggregate:
            add_class(module, "Root", Aggregate, {"slot": ("Slot | None", None)})
        if add_more:
            add_more(module)

    return build_module(module_name(late), add_classes, late=late)


def module_name(late):
    return "late_module" if late else "early_module"


def initialize(module, *names):
    domain = Domain(name="Late")
    if hasattr(module, "Root"):
        domain.register(module.Root)
        if module.Slot.element_type.value in ("ENTITY", "EVENT", "COMMAND"):
            domain.register(module.Slot, part_of=module.Root)
        else:
            domain.register(module.Slot)
    else:
        domain.register(module.Slot)
    for name in names:
        domain.register(getattr(module, name))
    domain.init(traverse=False)
    return domain


def init_error(late, owner, *x):
    """Return the message that the field ``x`` raises, at class creation or at init."""
    with pytest.raises(IncorrectUsageError) as exc:
        initialize(declare(late, owner, {"x": x}))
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
    "x",
    [
        ("Opens | None", None),
        ("Price | None", None),
        ("Moment | None", None),
        ("Opens",),
        ("Count", 5),
        ("Flag", False),
        ("Name",),
        ("Shade | None", None),
        ("Place | None", None),
        ("Outer | None", None),
        ("Names",),
        ("Names | None", None),
        ("list[Opens]",),
        ("list[Name] | None", None),
        ("set[Count]",),
        ("dict[str, Price]",),
        ("Count", ...),
        ("Name", lambda: field(max_length=5)),
        ("list[Name]", lambda: field(default_factory=list)),
        ("Opens | None", lambda: field(description="Opening time")),
    ],
)
def test_the_late_field_equals_the_early_field(owner, x):
    early = declare(False, owner, {"x": x})
    late = declare(True, owner, {"x": x})
    initialize(early)
    initialize(late)

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")
    assert info_of(late.Slot, "x") == info_of(early.Slot, "x")
    assert_no_alias(late.Slot)


@pytest.mark.parametrize("owner", OWNERS)
def test_a_quoted_type_inside_the_shared_type_resolves(owner):
    late = declare(True, owner, {"x": ("Quoted | None", None)})
    early = declare(False, owner, {"x": ("Quoted | None", None)})
    initialize(early, "Geo")
    initialize(late, "Geo")

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")
    assert info_of(late.Slot, "x") == info_of(early.Slot, "x")


@pytest.mark.parametrize("owner", AGGREGATES)
def test_the_field_checks_and_keeps_a_value(owner):
    late = declare(True, owner, {"x": ("Opens | None", None), "names": ("list[Name]",)})
    initialize(late)

    slot = late.Slot(x="09:00:00", names=["a"])

    assert slot.x == time(9)
    with pytest.raises(ValidationError) as exc:
        late.Slot(x="noon", names=[])
    assert set(exc.value.messages) == {"x", "names"}


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_identifier_is_the_identifier_of_the_aggregate(owner):
    late = declare(
        True, owner, {"key": ("Name", lambda: field(identifier=True, max_length=36))}
    )
    early = declare(
        False, owner, {"key": ("Name", lambda: field(identifier=True, max_length=36))}
    )
    initialize(late)
    initialize(early)

    assert id_field(late.Slot).field_name == "key"
    assert list(late.Slot.model_fields) == list(early.Slot.model_fields)
    assert spec_of(late.Slot, "key") == spec_of(early.Slot, "key")


@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize(
    ("x", "written"),
    [
        (("Email | None", None), "Annotated[str, field(max_length=8)]"),
        (("list[Email]",), "Annotated[str, field(max_length=8)]"),
        (("WorkEmail",), "Annotated[str, field(max_length=8)]"),
        (("Tight",), "Annotated[Email, field(description='Tight')]"),
        (("Email", lambda: field(min_length=2)), "Annotated[str, field(max_length=8)]"),
    ],
)
def test_a_late_shared_type_with_options_raises(owner, x, written):
    assert init_error(True, owner, *x) == (
        f"`{written}` reached Pydantic without its `field()` options. Declare each "
        "shared type before the class that uses it."
    )


@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize(
    "x",
    [
        ("Opens | int | None", None),
        ("list[Opens | None]",),
        ("dict[Name, str]",),
        ("Many[int]",),
        ("Annotated[Count, 'doc']",),
        ("Count", lambda: Field(gt=1)),
        ("Count", lambda: Field(default=3, gt=1)),
        ("Count", lambda: field(max_length=5)),
        ("Count", "many"),
        ("Piece",),
        ("Callable[[Count], str]",),
        ("Callable[[str], Count]",),
        ("Final[Count]",),
        ("Annotated[int, Count]",),
        ("Annotated[Count, Gt(5)]",),
        ("Annotated[list[Name], MinLen(3)]",),
        ("Name", lambda: field(min_length=5, max_length=2)),
        ("Price", lambda: field(scale=2)),
        ("Name", lambda: field(choices=[1])),
        ("Name", lambda: field(error_messages={"wrong": "No"})),
        ("Name", lambda: field(init=False)),
        ("Shade", lambda: field(transitions={"red": ["red"]})),
        ("list[Name]", lambda: field(default=["a"])),
        ("Recursive",),
        ("NoMember",),
        ("Failing",),
    ],
)
def test_a_declaration_refused_with_an_early_shared_type_is_refused(owner, x):
    assert init_error(True, owner, *x) == init_error(False, owner, *x)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_an_undefined_name_in_the_shared_type_is_named(owner):
    message = init_error(True, owner, "Broken | None", None)

    assert message == init_error(False, owner, "Broken | None", None)
    assert "name 'Missing' is not defined" in message


@pytest.mark.parametrize("owner", AGGREGATES)
def test_an_annotation_with_an_unknown_name_stays_pending(owner):
    late = declare(
        True, owner, {"x": ("dict[str, Nowhere] | None", None), "y": ("Opens",)}
    )

    with pytest.raises(ConfigurationError, match="Nowhere"):
        initialize(late)


@pytest.mark.parametrize("x", [("Opens | None", None), ("list[Opens]",)])
@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_plain_mixin_gets_the_message_of_an_early_shared_type(owner, x):
    def add_classes(module):
        add_window(module)
        mixin = add_class(module, "Mixin", object, {"x": x})
        fields = {"label": ("str", "a"), **OWNERS[owner][1]}
        add_class(module, "Slot", (mixin, Aggregate), fields)

    messages = []
    for late in (False, True):
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(build_module(module_name(late), add_classes, late=late))
        messages.append(without_module(str(exc.value)))

    assert messages[0].startswith("Field `x` of `Mixin` is annotated")
    assert messages[0] == messages[1]


@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize(
    ("x", "kind"),
    [(("Piece | None", None), HasOne), (("list[Piece]",), HasMany)],
)
def test_a_late_child_entity_type_gives_a_child_field(owner, x, kind):
    built = []
    for late in (False, True):
        module = declare(late, owner, {"x": x})
        domain = Domain(name="Late")
        domain.register(module.Slot)
        domain.register(module.Part, part_of=module.Slot)
        domain.init(traverse=False)
        child = vars(module.Slot)["x"]
        assert isinstance(child, kind)
        assert child.to_cls is module.Part
        built.append(child._child_rules)

    assert built[0] == built[1]


@pytest.mark.parametrize("complete_first", [False, True])
@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize("annotation", ["Piece | None", "list[Piece]"])
def test_an_aggregate_with_a_late_child_type_builds_an_instance(
    owner, annotation, complete_first
):
    late = declare(True, owner, {"x": (annotation,)})
    if complete_first:
        late.Slot.model_rebuild()
    domain = Domain(name="Late")
    domain.register(late.Slot)
    domain.register(late.Part, part_of=late.Slot)
    domain.init(traverse=False)

    part = late.Part(label="a")
    with domain.domain_context():
        slot = late.Slot(x=[part] if annotation.startswith("list") else part)
        held = slot.x[0] if annotation.startswith("list") else slot.x

    assert held.label == "a"


@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize(
    "x",
    [
        ("list[Piece] | None", None),
        ("Pieces",),
        ("Pieces", lambda: field(default_factory=list)),
        ("list[Piece]", lambda: field(default_factory=list)),
        ("Piece | None", lambda: field()),
    ],
)
def test_a_late_child_entity_type_in_another_form_raises(owner, x):
    assert init_error(True, owner, *x) == init_error(False, owner, *x)


def class_state(cls):
    return (
        dict(cls.model_fields),
        dict(vars(cls)["__annotations__"]),
        dict(getattr(cls, "__protean_field_meta__", {})),
        dict(getattr(cls, _FIELDS)),
        {name for name, value in vars(cls).items() if isinstance(value, Association)},
        cls.__pydantic_complete__,
    )


@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize(
    "refused",
    [
        ("list[Linked]",),
        ("list[Piece] | None", None),
        ("Count", "many"),
    ],
    ids=["child clash", "child form", "default"],
)
def test_a_refused_late_field_leaves_the_class_unchanged(owner, refused):
    fields = {"first": ("list[Piece]",), "count": ("Count", 5), "refused": refused}
    late = declare(True, owner, fields)
    domain = Domain(name="Late")
    domain.register(late.Slot)
    domain.register(late.Part, part_of=late.Slot)
    domain.register(late.Tab, part_of=late.Slot)
    before = class_state(late.Slot)

    messages = []
    for _ in range(2):
        with pytest.raises(IncorrectUsageError) as exc:
            domain.init(traverse=False)
        messages.append(str(exc.value))
        assert class_state(late.Slot) == before

    assert "refused" in messages[0]
    assert messages[0] == messages[1]


@pytest.mark.parametrize("owner", AGGREGATES)
@pytest.mark.parametrize(
    ("x", "at_creation"),
    [
        (("Names", []), True),
        (("Count", int), True),
        (("Count", "many"), False),
        (("Names", lambda: field(default=["a"])), False),
        (("Count", lambda: field(default=int)), False),
    ],
)
def test_when_a_refused_default_raises(owner, x, at_creation):
    if at_creation:
        with pytest.raises(IncorrectUsageError, match="Field `x` has the"):
            declare(True, owner, {"x": x})
        return
    late = declare(True, owner, {"x": x})
    with pytest.raises(IncorrectUsageError, match="Field `x` has the"):
        initialize(late)


def add_subclasses(module):
    """Add subclasses of ``Slot``, two of which replace a default with no annotation."""
    add_class(module, "Plain", module.Slot)
    other = add_class(module, "Other", module.Slot, count=7, opens=time(9))
    add_class(module, "OtherChild", other)
    add_class(module, "Required", module.Slot, count=...)


SUBCLASS_NAMES = ["OtherChild", "Required", "Plain", "Other"]


@pytest.mark.parametrize(
    "names",
    [SUBCLASS_NAMES, [*SUBCLASS_NAMES, "Slot"], ["Slot", *SUBCLASS_NAMES]],
    ids=["base not registered", "base last", "base first"],
)
@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_subclass_created_before_init_gets_the_early_field(owner, names):
    fields = {
        "count": ("Count", 5),
        "opens": ("Opens | None", None),
        "name": ("Name", lambda: field(default="a", max_length=5)),
    }
    modules = []
    for late in (False, True):
        module = declare(late, owner, fields, add_subclasses)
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
    late = declare(True, owner, {"x": ("Opens | None", None), "names": ("list[Name]",)})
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
    early = declare(False, owner, {"x": ("Opens | None", None)})
    late = declare(True, owner, {"x": ("Opens | None", None)})
    initialize(early)
    domain = Domain(name="Late")
    domain.register(late.Slot)

    domain.check(traverse=False)
    domain.init(traverse=False)

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")


@pytest.mark.parametrize("owner", AGGREGATES)
def test_the_ir_of_the_late_field_equals_the_early_one(owner):
    fields_of_slot = {
        "x": ("Opens | None", None),
        "names": ("list[Name]",),
        "place": ("Place | None", None),
    }
    irs = []
    for late in (False, True):
        module = declare(late, owner, fields_of_slot)
        ir = initialize(module).to_ir()
        fields = ir["clusters"][f"{module.__name__}.Slot"]["aggregate"]["fields"]
        irs.append(
            repr((fields, ir["shared_types"])).replace(module.__name__, "module")
        )

    assert "module.Opens" in irs[1]
    assert irs[0] == irs[1]


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_copy_of_the_aggregate_holds_no_shared_type(owner):
    late = declare(True, owner, {"x": ("Opens | None", None), "count": ("Count", 5)})
    before = _value_object_from_entity(late.Slot, name="Before")
    initialize(late)
    after = _value_object_from_entity(late.Slot, name="After")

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
    def add_classes(module):
        add_window(module)
        outside = add_class(module, "Outside", BaseModel, {"x": ("Opens | None", None)})
        fields = {"label": ("str", "a"), **OWNERS[owner][1]}
        add_class(module, "Slot", (outside, Aggregate), fields)

    initialize(build_module("early_module", add_classes, late=False))

    with pytest.raises(IncorrectUsageError, match="Field `x` of `Outside`"):
        initialize(build_module("late_module", add_classes, late=True))


def rebuild(outside):
    outside.model_rebuild()


def instantiate(outside):
    outside(x=1)


@pytest.mark.parametrize("complete", [rebuild, instantiate])
@pytest.mark.parametrize("subclass_first", [False, True])
@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_completed_model_outside_protean_still_refuses_a_late_shared_type(
    owner, subclass_first, complete
):
    def add_outside(module):
        add_window(module)
        add_class(module, "Outside", BaseModel, {"x": ("Count | None", None)})
        if subclass_first:
            add_slot(module)

    def add_slot(module):
        fields = {"label": ("str", "a"), **OWNERS[owner][1]}
        add_class(module, "Slot", (module.Outside, Aggregate), fields)

    def finish(late):
        module = build_module(module_name(late), add_outside, late=late)
        complete(module.Outside)
        if not subclass_first:
            add_slot(module)
        return module

    initialize(finish(False))

    with pytest.raises(IncorrectUsageError, match="Field `x` of `Outside`"):
        initialize(finish(True))


def test_a_model_in_a_function_refuses_only_a_shared_type_declared_after_it():
    initialize(outside_model_in_a_function.early())
    initialize(outside_model_in_a_function.early_in_the_module())

    with pytest.raises(IncorrectUsageError, match="Field `x` of `Outside`"):
        initialize(outside_model_in_a_function.late())


@pytest.mark.skipif(
    sys.version_info < (3, 14), reason="Python evaluates the annotations at once"
)
def test_a_model_with_lazy_annotations_refuses_only_a_late_shared_type():
    from . import outside_model_with_lazy_annotations as models

    module = ModuleType("lazy_module")
    sys.modules["lazy_module"] = module
    fields = {"label": ("str", "a")}
    add_class(module, "Slot", (models.EarlyOutside, Aggregate), fields)
    initialize(module)

    add_class(module, "Slot", (models.LateOutside, Aggregate), fields)
    with pytest.raises(IncorrectUsageError, match="Field `x` of `LateOutside`"):
        initialize(module)


def test_a_generic_model_outside_protean_keeps_an_early_shared_type():
    initialize(outside_model_in_a_function.early_generic())


def test_a_field_function_keeps_its_own_type():
    fields = {"x": ("Name", lambda: String(max_length=5))}
    late = declare(True, "plain aggregate", fields)
    early = declare(False, "plain aggregate", fields)
    initialize(late)
    initialize(early)

    assert late.Slot.__protean_field_meta__["x"].max_length == 5
    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")


@pytest.mark.parametrize("base", [Aggregate, ValueObject, Event])
def test_a_value_object_descriptor_beside_a_late_shared_type_works(base):
    def add_classes(module):
        add_window(module)
        hours = Embedded(module.Window)
        add_class(module, "Slot", base, {"x": ("Opens | None", None)}, hours=hours)
        if base is not Aggregate:
            add_class(module, "Root", Aggregate, {"label": ("str", "a")})

    late = build_module("late_module", add_classes, late=True)
    early = build_module("early_module", add_classes, late=False)
    initialize(late)
    initialize(early)

    assert spec_of(late.Slot, "x") == spec_of(early.Slot, "x")
    slot = late.Slot(x=time(8), hours=late.Window(opens=time(9)))
    assert (slot.x, slot.hours.opens) == (time(8), time(9))


@pytest.mark.parametrize("owner", OWNERS)
def test_a_late_shared_type_with_auto_raises(owner):
    message = init_error(True, owner, "Key | None", None)

    assert message == (
        "`Annotated[str, auto()]` holds `auto()`. Declare `auto()` on the field, "
        "not inside `Annotated[...]`."
    )


def test_a_late_field_that_is_frozen_with_no_argument_is_refused():
    x = ("Name | None", lambda: field(frozen=True, init=False))

    message = init_error(True, "plain aggregate", *x)

    assert "frozen" in message
    assert message == init_error(False, "plain aggregate", *x)


@pytest.mark.parametrize("owner", ["event", "command", "value object"])
def test_a_late_frozen_field_of_an_immutable_element_is_refused(owner):
    x = ("Name", lambda: field(frozen=True))

    message = init_error(True, owner, *x)

    assert "frozen" in message
    assert message == init_error(False, owner, *x)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_second_init_records_a_late_identifier(owner):
    """An init that raises on another field leaves the late identifier for the next init."""
    late = declare(
        True,
        owner,
        {
            "key": ("Name", lambda: field(identifier=True, max_length=36)),
            "x": ("Broken | None", None),
        },
    )
    domain = Domain(name="Late")
    domain.register(late.Slot)
    with pytest.raises(IncorrectUsageError, match="'Missing' is not defined"):
        domain.init(traverse=False)

    late.Missing = int
    domain.init(traverse=False)

    assert id_field(late.Slot).field_name == "key"
    with domain.domain_context():
        domain.repository_for(late.Slot).add(late.Slot(key="a", x=3))
        assert domain.repository_for(late.Slot).get("a").x == 3


@pytest.mark.parametrize("owner", AGGREGATES)
def test_two_late_identifiers_raise_on_every_init(owner):
    late = declare(
        True,
        owner,
        {
            "key": ("Name", lambda: field(identifier=True)),
            "code": ("Name", lambda: field(identifier=True)),
        },
    )
    domain = Domain(name="Late")
    domain.register(late.Slot)

    for _ in range(2):
        with pytest.raises(NotSupportedError, match="more than one identifier"):
            domain.init(traverse=False)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_field_after_a_late_identifier_keeps_the_identifier(owner):
    late = declare(
        True,
        owner,
        {
            "key": ("Name", lambda: field(identifier=True, max_length=36)),
            "x": ("Opens | None", None),
        },
    )
    initialize(late)

    assert id_field(late.Slot).field_name == "key"


@pytest.mark.parametrize(
    "x", [("Annotated[Count, Gt(5)]",), ("Annotated[list[Name], MinLen(3)]",)]
)
@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_rule_on_a_base_that_is_not_registered_is_refused(owner, x):
    early = init_error(False, owner, *x)

    late = declare(
        True, owner, {"x": x}, lambda module: add_class(module, "Night", module.Slot)
    )
    domain = Domain(name="Late")
    domain.register(late.Night)
    with pytest.raises(IncorrectUsageError) as exc:
        domain.init(traverse=False)

    assert without_module(str(exc.value)) == early


def with_mixin(late, owner, mixin_fields, fields, **mixin_values):
    """Return a module whose ``Slot`` takes ``fields`` after a plain mixin."""

    def add_classes(module):
        add_window(module)
        mixin = add_class(module, "Mixin", object, mixin_fields, **mixin_values)
        add_class(module, "Slot", (mixin, Aggregate), {**fields, **OWNERS[owner][1]})

    return build_module(module_name(late), add_classes, late=late)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_mixin_value_is_no_default_of_a_late_field(owner):
    specs = []
    for late in (False, True):
        module = with_mixin(late, owner, {}, {"x": ("Count",)}, x=8)
        initialize(module)
        specs.append(spec_of(module.Slot, "x"))
        with pytest.raises(ValidationError) as exc:
            module.Slot()
        assert exc.value.messages == {"x": ["is required"]}

    assert specs[0] == specs[1]


def with_mixin_over_base(late, owner, mixin_fields, fields, **mixin_values):
    """Return a module whose ``Slot`` puts a plain mixin before the ``Base`` that declares ``fields``."""

    def add_classes(module):
        add_window(module)
        base = add_class(module, "Base", Aggregate, {**fields, **OWNERS[owner][1]})
        mixin = add_class(module, "Mixin", object, mixin_fields, **mixin_values)
        add_class(module, "Slot", (mixin, base))

    return build_module(module_name(late), add_classes, late=late)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_mixin_floor_applies_to_a_late_field_of_a_base(owner):
    infos = []
    for late in (False, True):
        module = with_mixin_over_base(
            late, owner, {"x": ("str",)}, {"x": ("Name | None", None)}
        )
        initialize(module)
        infos.append(info_of(module.Slot, "x"))
        with pytest.raises(ValidationError) as exc:
            module.Slot(x="")
        assert list(exc.value.messages) == ["x"]
        assert module.Slot(x="a").x == "a"

    assert infos[0] == infos[1]


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_mixin_list_replaces_the_default_of_a_late_field(owner):
    specs = []
    for late in (False, True):
        module = with_mixin_over_base(
            late, owner, {}, {"names": ("list[Name]",)}, names=["m"]
        )
        initialize(module)
        specs.append(spec_of(module.Slot, "names"))
        first = module.Slot()
        first.names.append("n")
        assert module.Slot().names == ["m"]

    assert specs[0] == specs[1]


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_shared_type_on_a_mixin_over_a_base_is_refused(owner):
    messages = []
    for late in (False, True):
        with pytest.raises(IncorrectUsageError) as exc:
            initialize(
                with_mixin_over_base(
                    late,
                    owner,
                    {"x": ("Opens | None",)},
                    {"x": ("PlainTime | None", None)},
                )
            )
        messages.append(without_module(str(exc.value)))

    assert "`Mixin`" in messages[0]
    assert messages[0] == messages[1]


@pytest.mark.parametrize("other_type", [None, str])
@pytest.mark.parametrize("owner", AGGREGATES)
def test_an_inherited_late_field_reads_the_module_of_the_base(owner, other_type):
    fields = {"x": ("Opens | None", None)}
    early = declare(False, owner, fields)
    initialize(early)
    late = declare(True, owner, fields)
    other = build_module(
        "other_module",
        lambda module: add_class(module, "Night", late.Slot),
        late=True,
    )
    del other.Opens
    if other_type:
        other.Opens = TypeAliasType("Opens", other_type)

    domain = Domain(name="Late")
    domain.register(other.Night)
    domain.init(traverse=False)

    assert spec_of(other.Night, "x") == spec_of(early.Slot, "x")
    assert info_of(other.Night, "x") == info_of(early.Slot, "x")


@pytest.mark.parametrize("annotation", ["list[Count]", 'list["Count"]'])
@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_field_call_of_a_mixin_reads_the_module_of_the_mixin(owner, annotation):
    slots = []

    def add_classes(module):
        add_window(module)
        fields = {"x": (annotation, lambda: field(default_factory=list))}
        mixin = add_class(module, "Mixin", object, fields)
        other = ModuleType("other_module")
        sys.modules["other_module"] = other
        other.Window = module.Window
        add_class(other, "Slot", (mixin, Aggregate), OWNERS[owner][1])

    for late in (False, True):
        build_module(module_name(late), add_classes, late=late)
        other = sys.modules["other_module"]
        initialize(other)
        assert other.Slot().x == []
        assert other.Slot(x=[2]).x == [2]
        with pytest.raises(ValidationError) as exc:
            other.Slot(x=["a"])
        assert list(exc.value.messages) == ["x"]
        assert_no_alias(other.Slot)
        slots.append(other.Slot)

    assert spec_of(slots[0], "x") == spec_of(slots[1], "x")
    assert info_of(slots[0], "x") == info_of(slots[1], "x")


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_registered_value_object_does_not_replace_a_late_shared_type(owner):
    late = declare(True, owner, {"x": ("Opens | None", None)})
    other = build_module("other_module", lambda module: None, late=True)
    add_class(other, "Opens", ValueObject, {"lat": ("float",)})
    domain = Domain(name="Late")
    domain.register(other.Opens)
    domain.register(late.Slot)
    domain.init(traverse=False)

    assert late.Slot.model_fields["x"].annotation == time | None


def write_ratio(ratio) -> str:
    return str(ratio)


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_shared_type_of_a_plain_class_takes_a_converter(owner):
    x = ("Ratio", lambda: field(converter=Fraction, serializer=write_ratio))
    specs = []
    for late in (False, True):
        module = declare(late, owner, {"x": x})
        initialize(module)
        specs.append(spec_of(module.Slot, "x"))
        slot = module.Slot(x="2/4")
        assert slot.x == Fraction(1, 2)
        assert slot.to_dict()["x"] == "1/2"

    assert specs[0] == specs[1]


@pytest.mark.parametrize("owner", ["value object", "embedding value object"])
def test_a_value_object_built_before_init_gets_the_late_field(owner):
    late = declare(True, owner, {"x": ("Count | None", None)})
    # Pydantic resolves the alias and completes the class at the first instance.
    late.Slot(x=3)

    initialize(late)

    assert_no_alias(late.Slot)
    assert late.Slot(x=3).x == 3
    with pytest.raises(ValidationError) as exc:
        late.Slot(x=True)
    assert list(exc.value.messages) == ["x"]


@pytest.mark.parametrize("owner", AGGREGATES)
def test_a_late_time_role_fills_the_field(owner):
    for late in (False, True):
        module = declare(late, owner, {"x": ("Moment", lambda: timestamp(on="create"))})
        domain = initialize(module)
        with domain.domain_context():
            slot = module.Slot()
            domain.repository_for(module.Slot).add(slot)
            assert isinstance(
                domain.repository_for(module.Slot).get(slot.id).x, datetime
            )
