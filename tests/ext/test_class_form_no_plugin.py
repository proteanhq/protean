"""Class-form elements checked by pyright, by mypy with no plugin and by mypy with the plugin.

The marked fixture states the lines each checker reports and the types it
reveals. The pyright tests skip only when no ``pyright`` executable is on PATH.
"""

import inspect
import re
import shutil
import subprocess
import typing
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
def _mypy_results(config: str) -> tuple[list[tuple[int, str]], dict[int, str]]:
    """Return the errors, each with its line, and the revealed types of the marked fixture."""
    diagnostics = _run_mypy(_FIXTURE, config)
    revealed = {
        line: match[1]
        for line, _, text in diagnostics
        if (match := re.match(r'Revealed type is "(.+)"', text))
    }
    errors = [(line, text) for line, kind, text in diagnostics if kind == "error"]
    return errors, revealed


@lru_cache(maxsize=2)
def _pyright_results(path: Path) -> tuple[set[int], dict[int, str]]:
    """Return the error lines and the revealed type per line of *path*."""
    pyright = shutil.which("pyright")
    if pyright is None:
        pytest.skip("pyright executable not found on PATH")
    proc = subprocess.run(
        [pyright, "--outputjson", str(path)],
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


def _marked_errors(path: Path = _FIXTURE) -> set[int]:
    lines = path.read_text().splitlines()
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
        assert _pyright_results(_FIXTURE)[0] == _marked_errors()

    def test_pyright_reveals_the_annotations(self) -> None:
        assert _short(_pyright_results(_FIXTURE)[1]) == _marked_reveals()

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_mypy_reports_the_marked_lines(self, config: str) -> None:
        assert {line for line, _ in _mypy_results(config)[0]} == _marked_errors()

    def test_mypy_gives_the_same_errors_with_and_without_the_plugin(self) -> None:
        without_plugin = _mypy_results(_NO_PLUGIN)[0]
        assert len(without_plugin) > 0
        assert _mypy_results(_PLUGIN)[0] == without_plugin

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_mypy_reveals_the_annotations(self, config: str) -> None:
        assert _short(_mypy_results(config)[1]) == _marked_reveals()

    def test_pyright_reports_a_misspelled_error_messages_key_in_auto(self) -> None:
        path = _EXT_DIR / "fixtures" / "class_form_auto_error_messages.py"
        assert _pyright_results(path)[0] == _marked_errors(path)


def _call_errors(path: Path, config: str, *flags: str) -> list[str]:
    """Return the text of each error mypy reports in *path*, in line order."""
    return [
        text for _, kind, text in _run_mypy(path, config, *flags) if kind == "error"
    ]


class TestRequiredKeywordsAcrossInheritance:
    """The nearest parent whose ``__init__`` takes a field decides whether it is required."""

    @pytest.mark.parametrize("config", [_NO_PLUGIN, _PLUGIN])
    def test_nearest_declaration_decides(self, config: str) -> None:
        path = _EXT_DIR / "fixtures" / "class_form_inherited_required.py"
        assert _call_errors(path, config) == [
            'Missing named argument "name" for "Titled"  [call-arg]',
            'Missing named argument "size" for "RequiredSizeFirst"  [call-arg]',
            'Missing named argument "name" for "SameFirst"  [call-arg]',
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
    def test_parent_read_from_the_mypy_cache(
        self, tmp_path: Path, config: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        package = tmp_path / "cached_shop"
        shutil.copytree(
            _EXT_DIR / "fixtures" / "cached_shop",
            package,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        child = package / "child.py"
        flags = ("--cache-dir", str(tmp_path / "cache"))
        expected = ['Missing named argument "name" for "Titled"  [call-arg]']
        monkeypatch.setenv("MYPYPATH", str(tmp_path))
        assert _call_errors(child, config, *flags) == expected
        # The edit makes mypy recheck this file and load the parent from its cache.
        with child.open("a") as source:
            source.write("# edited\n")
        assert _call_errors(child, config, *flags) == expected


class TestKeywordsTheTwoMypyRunsTreatDifferently:
    def test_added_id_is_a_keyword_only_with_the_plugin(self) -> None:
        path = _EXT_DIR / "fixtures" / "class_form_added_id.py"
        assert _call_errors(path, _PLUGIN) == []
        assert _call_errors(path, _NO_PLUGIN) == [
            'Unexpected keyword argument "id" for "Order"  [call-arg]'
        ]

    def test_plugin_keeps_decorated_and_old_form_keywords_optional(self) -> None:
        path = _EXT_DIR / "fixtures" / "class_form_optional_keywords.py"
        assert _call_errors(path, _PLUGIN) == [
            'Missing named argument "size" for "Sized"  [call-arg]',
            'Missing named argument "size" for "OldForm"  [call-arg]',
        ]

    @pytest.mark.parametrize("config", [_PLUGIN, _NO_PLUGIN])
    def test_decorated_subclass_of_a_base_requires_a_field_with_no_default(
        self, config: str
    ) -> None:
        path = _EXT_DIR / "fixtures" / "class_form_decorated_subclass.py"
        assert _call_errors(path, config) == [
            'Missing named argument "city" for "Address"  [call-arg]'
        ]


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
        # The metaclass of entities is a subclass, and it inherits the transform.
        assert isinstance(base, type(BaseValueObject))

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


class TestFieldOverloads:
    # The keywords each overload leaves out. A call that passes one of them
    # matches another overload.
    _LEFT_OUT: typing.ClassVar[list[set[str]]] = [
        set(),
        {"transitions"},
        {"default", "transitions"},
        {"default", "transitions"},
        {"default", "transitions"},
    ]

    def test_each_overload_carries_the_other_runtime_keywords(self) -> None:
        # The catch-all only refuses a keyword, so no overload declares it.
        runtime = {
            name
            for name, parameter in inspect.signature(field).parameters.items()
            if parameter.kind is not inspect.Parameter.VAR_KEYWORD
        }
        assert "transitions" in runtime
        carried = [
            set(inspect.signature(overload).parameters)
            for overload in typing.get_overloads(field)
        ]
        assert carried == [runtime - left_out for left_out in self._LEFT_OUT]
