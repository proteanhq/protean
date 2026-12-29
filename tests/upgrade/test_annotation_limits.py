"""Fields that ``protean upgrade`` leaves because their annotation refuses an option or an Enum."""

import runpy
import shutil
from pathlib import Path

import pytest

from tests.support.upgrade_roles import fields, upgrade

SOURCES = Path(__file__).parent / "source_trees" / "annotation_limits"
OLD_MODULE = """\
from enum import Enum

from protean import ValueObject
from protean.fields import Boolean, Date, Dict, Float, Integer, List, String


class Channel(Enum):
    WEB = "web"


class Parcel(ValueObject):
"""


def _rewritten(root: Path, name: str) -> tuple[Path, str]:
    """Return the rewritten copy of module ``name``, and the output of the command."""
    (root / "pyproject.toml").touch()
    path = root / name
    shutil.copy(SOURCES / name, path)
    result = upgrade(path)
    assert result.exit_code == 1, result.stdout
    return path, result.stdout


@pytest.fixture(scope="module")
def options(tmp_path_factory):
    return _rewritten(tmp_path_factory.mktemp("options"), "options.py")


@pytest.fixture(scope="module")
def enums(tmp_path_factory):
    return _rewritten(tmp_path_factory.mktemp("enums"), "enums.py")


def _left_reason(root: Path, declaration: str) -> str:
    """Return the report on a field of a module that only an older Protean can import."""
    (root / "pyproject.toml").touch()
    path = root / "old.py"
    path.write_text(OLD_MODULE + f"    {declaration}\n")
    result = upgrade(path)
    assert f"    {declaration}" in path.read_text().splitlines()
    listed = [line for line in result.stdout.splitlines() if "old.py:" in line]
    assert len(listed) == 1, result.stdout
    return listed[0]


def _assert_left(case, declaration, reason):
    path, output = case
    assert f"    {declaration}" in path.read_text().splitlines()
    # The command lists the line of the module as it was.
    before = (SOURCES / path.name).read_text().splitlines()
    number = before.index(f"    {declaration}") + 1
    listed = [line for line in output.splitlines() if f"{path.name}:{number}:" in line]
    assert len(listed) == 1, output
    assert reason in listed[0]


@pytest.mark.parametrize(
    ("declaration", "option", "annotation"),
    [
        ("count = Integer(max_length=5)", "max_length", "int"),
        ("ratio = Float(sanitize=True)", "sanitize", "float"),
        ("price = Decimal(min_length=1)", "min_length", "decimal.Decimal"),
        ("active = Boolean(min_value=0)", "min_value", "bool"),
        ("born_on = Date(precision=4)", "precision", "datetime.date"),
        ("placed_at = DateTime(sanitize=False)", "sanitize", "datetime.datetime"),
        ("name = String(max_value=5)", "max_value", "str"),
        ("note = Text(precision=4)", "precision", "str"),
        ("code = Identifier(min_value=1)", "min_value", "str"),
        ("tags = List(content_type=String, sanitize=True)", "sanitize", "list[str]"),
        ("extra = Dict(min_value=1)", "min_value", "dict[str, Any] | list[Any]"),
        ('channel = String(choices=Channel, pattern="x")', "pattern", "Channel"),
        ("state = Status(Channel, min_value=1)", "min_value", "Channel"),
    ],
)
def test_an_option_that_the_annotation_refuses_keeps_the_old_call(
    options, declaration, option, annotation
):
    _assert_left(
        options,
        declaration,
        f"Left unchanged: `field()` takes no `{option}` on `{annotation}`.",
    )


@pytest.mark.parametrize(
    ("declaration", "reason"),
    [
        ('labels = List(choices=["a"])', "a `List` field takes no `choices`"),
        (
            "channels = List(content_type=String, choices=Channel)",
            "a `List` field takes no `choices`",
        ),
        ('settings = Dict(choices=["a"])', "a `Dict` field takes no `choices`"),
        ("share = Float(choices=[1, 2])", "`float`, and `1` has another type"),
        ('flag = Boolean(choices=["yes"])', '`bool`, and `"yes"` has another type'),
        ("level = Integer(choices=(1, True))", "`int`, and `True` has another type"),
        ('size = String(choices=["S", None])', "`str`, and `None` has another type"),
        (
            'day = Date(choices=["2026-01-01"])',
            '`datetime.date`, and `"2026-01-01"` has another type',
        ),
        ("empty = String(choices=[])", "`field()` refuses an empty `choices`"),
    ],
)
def test_choices_that_the_annotation_refuses_keep_the_old_call(
    tmp_path, declaration, reason
):
    assert reason in _left_reason(tmp_path, declaration)


def test_choices_that_the_annotation_takes_are_written(options):
    path, _ = options
    statements = path.read_text().partition("class Taken")[2]

    assert "level: int | None = field(choices=[-1, 2]" in statements
    assert "share: float | None = field(choices=[0.5, 1.0]" in statements
    assert 'size: str | None = field(max_length=1, choices=["S", "M"]' in statements
    assert 'field(choices=[decimal.Decimal("1.50")]' in statements


def test_an_option_that_the_annotation_takes_is_written(options):
    path, _ = options
    statements = path.read_text().partition("class Taken")[2]

    assert "count: int | None = field(max_length=None, min_value=1" in statements
    assert "name: str | None = field(max_length=5, pattern=" in statements
    assert "tags: list[str] = field(max_length=3" in statements
    assert "channel: Channel | None = None" in statements
    assert "state: Channel | None = field(transitions=" in statements
    assert not [line for line in statements.splitlines() if " = String(" in line]


@pytest.mark.parametrize(
    ("declaration", "enum"),
    [
        ("moment = DateTime(choices=Moments)", "Moments"),
        ("day = Date(choices=Days, required=True)", "Days"),
        ("price = Decimal(choices=Prices)", "Prices"),
        ("ratio = Float(choices=Ratios)", "Ratios"),
        ("status = Status(Moments)", "Moments"),
        ("rate = Float(choices=Rates)", "Rates"),
        ("holiday = Date(choices=Holidays)", "Holidays"),
    ],
)
def test_an_enum_with_values_that_no_field_takes_keeps_the_old_call(
    enums, declaration, enum
):
    _assert_left(
        enums,
        declaration,
        f"Left unchanged: a field takes an Enum whose values are all `str` or all `int`, and `{enum}` has other values.",
    )


def test_an_enum_of_text_is_written(enums):
    """A member whose value the source computes does not keep the old call."""
    path, _ = enums
    statements = path.read_text().partition("class Taken")[2]

    assert "code: Codes | None = None" in statements
    assert "state: Codes | None = None" in statements
    assert "size: Sizes | None = None" in statements


@pytest.mark.parametrize("case", ["options", "enums"])
def test_each_class_of_the_rewritten_module_builds(request, case):
    path, _ = request.getfixturevalue(case)

    classes = runpy.run_path(str(path))

    assert classes["Taken"].__name__ == "Taken"
    assert fields(path)["Taken.name" if case == "options" else "Taken.state"]
