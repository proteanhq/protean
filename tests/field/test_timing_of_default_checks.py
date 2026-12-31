"""When a refused default raises, for each cell of the table on the field system page."""

import re
import sys
from pathlib import Path

import pytest
from pydantic import field_validator

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field

from .late_shared_types import add_class, build_module

pytestmark = pytest.mark.no_test_domain

PAGE = Path(__file__).parents[2] / "docs/concepts/internals/field-system.md"

ERRORS = {
    "Class creation": IncorrectUsageError,
    "`domain.init()`": IncorrectUsageError,
    "First instance": ValidationError,
}

COLUMNS = {
    "plain": "Function, class or mutable value as a plain value",
    "call": "Function, class or mutable value in `field(default=...)`",
    "rejected": "Value that the field rejects",
}

NO_LATE_NAME = "No late name"
LATE_TYPE = "A late `type` statement with no `field()`"
OTHER_CHECKED = (
    "Another late name, on a field that uses `field()` or holds a `time` or a "
    "`timedelta`"
)
OTHER = "Another late name, on any other field"

# Each entry holds the row of the table, the annotation, whether the names in it come
# after the class, whether the field uses ``field()``, and a value the field rejects.
FIELDS = [
    (NO_LATE_NAME, "int", True, False, "many"),
    (NO_LATE_NAME, "int", True, True, "many"),
    (NO_LATE_NAME, "Count", False, False, "many"),
    (NO_LATE_NAME, "Count", False, True, "many"),
    (NO_LATE_NAME, "PlainTime", False, False, "x"),
    (NO_LATE_NAME, "PlainDuration", False, False, "x"),
    (LATE_TYPE, "Count", True, False, "many"),
    (LATE_TYPE, "Count", True, True, "many"),
    (LATE_TYPE, "Name | None", True, False, 5),
    (LATE_TYPE, "Opens", True, False, "x"),
    (LATE_TYPE, "Grace", True, False, "x"),
    (LATE_TYPE, "Place | None", True, False, 5),
    (LATE_TYPE, "list[Count]", True, False, 5),
    (OTHER_CHECKED, "LateInt", True, True, "many"),
    (OTHER_CHECKED, "Geo | None", True, True, 5),
    (OTHER_CHECKED, "PlainTime", True, False, "x"),
    (OTHER_CHECKED, "list[PlainTime]", True, False, 5),
    (OTHER_CHECKED, "PlainDuration", True, False, "x"),
    (OTHER_CHECKED, "list[PlainDuration]", True, False, 5),
    (OTHER, "LateInt", True, False, "many"),
    (OTHER, "Geo | None", True, False, 5),
    (OTHER, "list[LateInt]", True, False, 5),
]
FIELD_IDS = [
    f"{'late' if late else 'early'} {annotation}{' field()' if call else ''}"
    for _, annotation, late, call, _ in FIELDS
]

OWNERS = {
    "aggregate": (Aggregate, {}),
    "embedding aggregate": (Aggregate, {"window": ("Window | None", None)}),
    "value object": (ValueObject, {}),
    "embedding value object": (ValueObject, {"window": ("Window | None", None)}),
    "entity": (Entity, {}),
    "event": (Event, {}),
    "command": (Command, {}),
    "projection": (
        Projection,
        {"key": ("str", lambda: field(identifier=True, max_length=36))},
    ),
}

CHECKS = {
    "wrap": lambda cls, v, handler: handler(v),
    "plain": lambda cls, v: refuse(v),
}


def refuse(value):
    raise ValueError(f"{value!r} is refused")


def documented():
    """Return the time in each cell of the table, by row label and column label."""
    section = PAGE.read_text(encoding="utf-8").split(
        "\n### Timing of the default checks\n"
    )[1]
    section = re.split(r"^#", section, flags=re.MULTILINE)[0]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    header, _, *rows = (
        [cell.strip() for cell in line.strip("|").split("|")] for line in lines
    )
    return {label: dict(zip(header[1:], cells, strict=True)) for label, *cells in rows}


@pytest.fixture(autouse=True)
def forget_module():
    yield
    sys.modules.pop("timing_module", None)


def add_slot(module, owner, annotation, call, place, value, mode):
    """Add the class ``Slot``, whose field ``x`` takes the default ``value``."""
    base, embeds = OWNERS[owner]
    own = (value,) if place == "own body" else ()
    if call:
        # ``add_class`` calls a function that it gets as a default.
        default = {"default": value} if own else {}
        own = (lambda: field(**default),)
    values = {}
    if mode is not None:
        check = CHECKS.get(mode, lambda cls, v: v)
        values["check"] = field_validator("x", mode=mode)(classmethod(check))

    add_class(module, "Window", ValueObject, {"label": ("str", "a")})
    keywords = {"part_of": "Root"} if base in (Entity, Event, Command) else {}
    held = add_class(
        module, "Slot", base, {"x": (annotation, *own), **embeds}, keywords, **values
    )
    if place == "subclass body":
        add_class(module, "Slot", held, None, keywords, x=value)
    elif place == "mixin":
        mixin = add_class(module, "Mixin", object, x=value)
        add_class(module, "Slot", (mixin, held), None, keywords)


def register(domain, module, base):
    if base in (Entity, Event, Command):
        domain.register(module.Root)
    domain.register(module.Slot)


def raised(owner, annotation, late, call, place, value, mode=None):
    """Return when the default ``value`` of the field raises, and the error."""
    base = OWNERS[owner][0]

    def add_classes(module):
        add_slot(module, owner, annotation, call, place, value, mode)
        add_class(module, "Root", Aggregate)

    domain = Domain(name="Timing")
    stage = "Class creation"
    try:
        module = build_module("timing_module", add_classes, late=late)
        stage = "`domain.init()`"
        register(domain, module, base)
        domain.init(traverse=False)
        stage = "First instance"
        with domain.domain_context():
            module.Slot(**({"key": "k"} if base is Projection else {}))
    except (IncorrectUsageError, ValidationError) as exc:
        return stage, exc
    return "never", None


def assert_raised(outcome, stage):
    when, error = outcome
    assert when == stage
    assert type(error) is ERRORS[stage]
    if isinstance(error, ValidationError):
        assert list(error.messages) == ["x"]
    else:
        assert str(error).startswith("Field `x` has the")


def test_the_table_has_the_rows_and_columns_that_the_tests_cover():
    table = documented()

    assert set(table) == {row for row, *_ in FIELDS}
    for cells in table.values():
        assert set(cells) == set(COLUMNS.values())
    assert table[OTHER][COLUMNS["call"]] == "Not possible"


@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize("place", ["own body", "subclass body", "mixin"])
@pytest.mark.parametrize("kind", ["rejected", "class", "function", "mutable"])
@pytest.mark.parametrize(
    ("row", "annotation", "late", "call", "bad"), FIELDS, ids=FIELD_IDS
)
def test_a_refused_default_raises_when_the_table_says(
    owner, place, kind, row, annotation, late, call, bad
):
    value = {"rejected": bad, "class": int, "function": len, "mutable": [object()]}[
        kind
    ]
    if kind == "rejected" or (kind == "mutable" and place == "mixin"):
        column = COLUMNS["rejected"]
    elif call and place == "own body":
        column = COLUMNS["call"]
    else:
        column = COLUMNS["plain"]

    outcome = raised(owner, annotation, late, call, place, value)

    assert_raised(outcome, documented()[row][column])


@pytest.mark.filterwarnings("ignore:Use of the Pydantic validator")
@pytest.mark.parametrize("owner", OWNERS)
@pytest.mark.parametrize("place", ["own body", "subclass body", "mixin"])
@pytest.mark.parametrize("mode", ["before", "wrap", "plain", "after"])
@pytest.mark.parametrize(
    ("row", "annotation", "late", "call", "bad"), FIELDS, ids=FIELD_IDS
)
def test_an_input_validator_moves_a_rejected_default_to_the_first_instance(
    owner, place, mode, row, annotation, late, call, bad
):
    outcome = raised(owner, annotation, late, call, place, bad, mode)

    expected = documented()[row][COLUMNS["rejected"]]
    assert_raised(outcome, expected if mode == "after" else "First instance")
