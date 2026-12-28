"""Class-form elements checked by pyright, by mypy with no plugin and by mypy with the plugin.

The marked fixture states the lines each checker reports and the types it
reveals. CI does not run pyright. The pyright tests skip only when no
``pyright`` executable is on PATH.
"""

import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest
from mypy import api as mypy_api

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.fields import HasMany, HasOne, Reference, auto, field, timestamp
from protean.fields.spec import _ARGUMENT_KEYS, ErrorMessages, FieldSpec
from protean.utils.eventing import BaseMessageType
from tests.ext.test_typed_dispatch import _parse_pyright_report

_EXT_DIR = Path(__file__).parent
_FIXTURE = _EXT_DIR / "fixtures" / "class_form_field_declarations.py"
_NO_PLUGIN = "class_form_mypy_no_plugin_config.ini"
_PLUGIN = "mypy_plugin_strict_config.ini"

_MYPY_LINE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+): (?P<kind>error|note): (?P<text>.*)$"
)


def _run_mypy(path: Path, config: str, *flags: str) -> list[tuple[int, str, str]]:
    """Return the line, kind and text of each diagnostic mypy reports in *path*."""
    stdout, stderr, _ = mypy_api.run(
        [
            "--config-file",
            str(_EXT_DIR / config),
            "--no-error-summary",
            *(flags or ("--no-incremental",)),
            str(path),
        ]
    )
    assert stderr == ""
    diagnostics = []
    for line in stdout.splitlines():
        match = _MYPY_LINE.match(line)
        assert match is not None, line
        assert Path(match["file"]).name == path.name, line
        diagnostics.append((int(match["line"]), match["kind"], match["text"]))
    return diagnostics


@lru_cache(maxsize=2)
def _mypy_results(config: str) -> tuple[set[int], dict[int, str]]:
    """Return the error lines and the revealed type per line of the marked fixture."""
    diagnostics = _run_mypy(_FIXTURE, config)
    revealed = {
        line: match[1]
        for line, _, text in diagnostics
        if (match := re.match(r'Revealed type is "(.+)"', text))
    }
    return {line for line, kind, _ in diagnostics if kind == "error"}, revealed


@lru_cache(maxsize=1)
def _pyright_results() -> tuple[set[int], dict[int, str]]:
    """Return the error lines and the revealed type per line of the marked fixture."""
    pyright = shutil.which("pyright")
    if pyright is None:
        pytest.skip("pyright executable not found on PATH")
    proc = subprocess.run(
        [pyright, "--outputjson", str(_FIXTURE)],
        capture_output=True,
        text=True,
        check=False,
    )
    report = _parse_pyright_report(proc.stdout)
    assert report is not None, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    errors: set[int] = set()
    revealed: dict[int, str] = {}
    for diagnostic in report["generalDiagnostics"]:
        # pyright numbers lines from 0.
        line = diagnostic["range"]["start"]["line"] + 1
        if diagnostic["severity"] == "error":
            errors.add(line)
        if match := re.match(r'Type of ".*" is "(.+)"', diagnostic["message"]):
            revealed[line] = match[1]
    return errors, revealed


def _marked_errors() -> set[int]:
    lines = _FIXTURE.read_text().splitlines()
    marked = {n for n, line in enumerate(lines, 1) if line.rstrip().endswith("# E")}
    assert len(marked) > 0
    return marked


def _marked_reveals() -> dict[int, str]:
    marked = {
        n: line.rpartition("# R: ")[2].strip()
        for n, line in enumerate(_FIXTURE.read_text().splitlines(), 1)
        if line.startswith("reveal_type(")
    }
    assert len(marked) > 0
    return marked


def _short(revealed: dict[int, str]) -> dict[int, str]:
    """Drop the module path from each type, which pyright leaves out."""
    return {line: name.rpartition(".")[2] for line, name in revealed.items()}


class TestEachCheckerReadsTheFields:
    def test_pyright_reports_the_marked_lines(self) -> None:
        assert _pyright_results()[0] == _marked_errors()

    def test_pyright_reveals_the_annotations(self) -> None:
        assert _short(_pyright_results()[1]) == _marked_reveals()

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_mypy_reports_the_marked_lines(self, config: str) -> None:
        assert _mypy_results(config)[0] == _marked_errors()

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_mypy_reveals_the_annotations(self, config: str) -> None:
        assert _short(_mypy_results(config)[1]) == _marked_reveals()


_HEADER = """\
from protean import Aggregate, Domain, ValueObject
from protean.fields import String, field

domain = Domain()


"""


def _missing(path: Path, config: str, *flags: str) -> dict[int, str]:
    """Return the call errors of *path*, keyed by the line of the call."""
    return {
        line: text
        for line, kind, text in _run_mypy(path, config, *flags)
        if kind == "error"
    }


def _check(tmp_path: Path, config: str, code: str) -> list[str]:
    path = tmp_path / "shop.py"
    path.write_text(_HEADER + code)
    return list(_missing(path, config).values())


class TestRequiredKeywordsAcrossInheritance:
    """The nearest parent whose ``__init__`` takes a field decides whether it is required."""

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_redeclaring_without_a_default_makes_the_field_required(
        self, tmp_path: Path, config: str
    ) -> None:
        code = """\
class Named(ValueObject):
    name: str = "a"


class Titled(Named):
    name: str


Named()
Titled(name="a")
Titled()
"""
        assert _check(tmp_path, config, code) == [
            'Missing named argument "name" for "Titled"  [call-arg]'
        ]

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_first_parent_decides_when_two_disagree(
        self, tmp_path: Path, config: str
    ) -> None:
        code = """\
class Optional(ValueObject):
    size: int = 1


class Required(ValueObject):
    size: int


class OptionalFirst(Optional, Required):
    pass


class RequiredFirst(Required, Optional):
    pass


OptionalFirst()
RequiredFirst()
"""
        assert _check(tmp_path, config, code) == [
            'Missing named argument "size" for "RequiredFirst"  [call-arg]'
        ]

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_diamond_takes_the_first_parent(self, tmp_path: Path, config: str) -> None:
        code = """\
class Root(ValueObject):
    name: str


class Same(Root):
    pass


class Defaulted(Root):
    name: str = "a"


class SameFirst(Same, Defaulted):
    pass


class DefaultedFirst(Defaulted, Same):
    pass


DefaultedFirst()
SameFirst()
"""
        assert _check(tmp_path, config, code) == [
            'Missing named argument "name" for "SameFirst"  [call-arg]'
        ]

    def test_diamond_matches_the_running_program(self) -> None:
        class Root(BaseValueObject):
            name: str

        class Same(Root):
            pass

        class Defaulted(Root):
            name: str = "a"

        class SameFirst(Same, Defaulted):
            pass

        class DefaultedFirst(Defaulted, Same):
            pass

        assert SameFirst.model_fields["name"].is_required() is True
        assert DefaultedFirst.model_fields["name"].is_required() is False

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_parent_read_from_the_mypy_cache(self, tmp_path: Path, config: str) -> None:
        package = tmp_path / "cached_shop"
        package.mkdir()
        (package / "__init__.py").write_text("")
        (package / "base.py").write_text(
            "from protean import ValueObject\n\n\n"
            "class Named(ValueObject):\n    name: str\n    size: int = 1\n"
        )
        child = package / "child.py"
        code = (
            "from cached_shop.base import Named\n\n\n"
            "class Titled(Named):\n    title: str\n\n\n"
            'Titled(name="a", title="b")\n'
            'Titled(title="b")\n'
        )
        flags = ("--cache-dir", str(tmp_path / "cache"))
        expected = {9: 'Missing named argument "name" for "Titled"  [call-arg]'}
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("MYPYPATH", str(tmp_path))
            child.write_text(code)
            assert _missing(child, config, *flags) == expected
            # The edit makes mypy recheck this file and load the parent from its cache.
            child.write_text(code + "# edited\n")
            assert _missing(child, config, *flags) == expected


class TestKeywordsTheTwoMypyRunsTreatDifferently:
    def test_added_id_is_a_keyword_only_with_the_plugin(self, tmp_path: Path) -> None:
        code = """\
class Order(Aggregate):
    name: str


Order(name="a", id="1")
"""
        assert _check(tmp_path, _PLUGIN, code) == []
        assert _check(tmp_path, _NO_PLUGIN, code) == [
            'Unexpected keyword argument "id" for "Order"  [call-arg]'
        ]

    def test_decorated_class_keeps_optional_keywords(self, tmp_path: Path) -> None:
        code = """\
@domain.aggregate
class Order:
    name: str


@domain.aggregate
class Audited(Order):
    note: str = field(max_length=5)


class Sized(Order):
    size: int


Order()
Audited()
Sized()
"""
        assert _check(tmp_path, _PLUGIN, code) == [
            'Missing named argument "size" for "Sized"  [call-arg]'
        ]

    def test_old_form_field_stays_an_optional_keyword(self, tmp_path: Path) -> None:
        code = """\
class Order(Aggregate):
    name: str = String(required=True)
    note = String(required=True)
    size: int


Order(size=1)
Order()
"""
        assert _check(tmp_path, _PLUGIN, code) == [
            'Missing named argument "size" for "Order"  [call-arg]'
        ]

    def test_overriding_a_required_field_with_an_old_form_makes_it_optional(
        self, tmp_path: Path
    ) -> None:
        code = """\
class Order(Aggregate):
    name: str


class Titled(Order):
    name: str = String(required=True)


Titled()
"""
        assert _check(tmp_path, _PLUGIN, code) == []

    def test_last_declaration_of_a_name_decides(self, tmp_path: Path) -> None:
        code = """\
class Order(ValueObject):
    name: str
    name = "a"


Order()
"""
        assert _check(tmp_path, _PLUGIN, code) == []


class TestDataclassTransform:
    def test_metaclass_lists_field_as_the_specifier(self) -> None:
        transform = type(BaseValueObject).__dataclass_transform__
        assert transform["field_specifiers"] == (field,)
        assert transform["kw_only_default"] is True

    @pytest.mark.parametrize(
        "base",
        [
            BaseAggregate,
            BaseEntity,
            BaseMessageType,
            BaseProcessManager,
            BaseProjection,
            BaseQuery,
        ],
    )
    def test_every_base_shares_the_metaclass(self, base: type) -> None:
        assert type(base) is type(BaseValueObject)

    def test_entity_lists_its_associations_too(self) -> None:
        transform = BaseEntity.__dict__["__dataclass_transform__"]
        assert transform["kw_only_default"] is True
        specifiers = transform["field_specifiers"]
        assert {field, FieldSpec, HasMany, HasOne, Reference} <= set(specifiers)
        assert not {auto, timestamp} & set(specifiers)


class TestErrorMessages:
    def test_keys_are_the_constraints_plus_required_and_type(self) -> None:
        assert set(ErrorMessages.__annotations__) == {
            *_ARGUMENT_KEYS,
            "required",
            "type",
        }
        assert ErrorMessages.__total__ is False
