"""Three type checkers read the same type for each field of the annotation form.

The checkers are pyright, mypy with no plugin and mypy with the plugin. The pyright
tests skip only when no ``pyright`` executable is on PATH.
"""

import re
from functools import lru_cache
from pathlib import Path

import pytest

from tests.ext.test_class_form_no_plugin import (
    _NO_PLUGIN,
    _PLUGIN,
    _marked_errors,
    _pyright_results,
    _run_mypy,
)

_FIXTURE = Path(__file__).parent / "fixtures" / "field_form.py"
_REMOVED_KEYWORD_FIXTURE = (
    Path(__file__).parent / "fixtures" / "referenced_as_removed.py"
)
_REMOVED_IMPORT_FIXTURE = Path(__file__).parent / "fixtures" / "removed_field_import.py"
_CONFIGS = [_NO_PLUGIN, _PLUGIN]

# mypy writes the module of each class, inside brackets too, and pyright does not.
_MODULE_PREFIX = re.compile(r"\b(?:[a-z_][a-z0-9_]*\.)+(?=[A-Za-z_])")


@lru_cache(maxsize=2)
def _mypy_results(config: str) -> tuple[list[tuple[int, str]], dict[int, str]]:
    """Return the errors and the revealed type per line, from one mypy run."""
    errors: list[tuple[int, str]] = []
    revealed: dict[int, str] = {}
    for line, kind, text in _run_mypy(_FIXTURE, config):
        if kind == "error":
            errors.append((line, text))
        elif match := re.match(r'Revealed type is "(.+)"', text):
            revealed[line] = _MODULE_PREFIX.sub("", match[1])
    return errors, revealed


def _marked_reveals() -> dict[int, str]:
    marked = {
        number: line.rpartition("# R: ")[2]
        for number, line in enumerate(_FIXTURE.read_text().splitlines(), 1)
        if line.startswith("reveal_type(")
    }
    assert len(marked) > 0
    return marked


def _wrong_none(argument: str, expected: str) -> str:
    return (
        f'Argument "{argument}" to "Note" has incompatible type "None"; '
        f'expected "{expected}"  [arg-type]'
    )


class TestRevealedTypes:
    @pytest.mark.parametrize("config", _CONFIGS)
    def test_mypy_reveals_the_annotation_of_each_field(self, config: str) -> None:
        assert _mypy_results(config)[1] == _marked_reveals()

    def test_pyright_reveals_the_annotation_of_each_field(self) -> None:
        assert _pyright_results(_FIXTURE)[1] == _marked_reveals()


class TestConstructorArguments:
    """A field with no default is required, and only ``| None`` accepts ``None``."""

    @pytest.mark.parametrize("config", _CONFIGS)
    def test_mypy_reports_the_marked_calls(self, config: str) -> None:
        assert {line for line, _ in _mypy_results(config)[0]} == _marked_errors(
            _FIXTURE
        )

    def test_mypy_names_the_wrong_argument(self) -> None:
        assert [text for _, text in _mypy_results(_NO_PLUGIN)[0]] == [
            'Missing named argument "title" for "Note"  [call-arg]',
            'Missing named argument "size" for "Note"  [call-arg]',
            _wrong_none("title", "str"),
            _wrong_none("page", "int"),
        ]

    def test_the_plugin_changes_no_error(self) -> None:
        assert _mypy_results(_PLUGIN)[0] == _mypy_results(_NO_PLUGIN)[0]

    def test_pyright_reports_the_marked_calls(self) -> None:
        assert _pyright_results(_FIXTURE)[0] == _marked_errors(_FIXTURE)


class TestRemovedKeyword:
    """``field()`` declares no ``referenced_as``, so each checker reports it."""

    @pytest.mark.parametrize("config", _CONFIGS)
    def test_mypy_reports_the_marked_line(self, config: str) -> None:
        errors = {
            line
            for line, kind, _ in _run_mypy(_REMOVED_KEYWORD_FIXTURE, config)
            if kind == "error"
        }

        assert errors == _marked_errors(_REMOVED_KEYWORD_FIXTURE)

    def test_pyright_reports_the_marked_line(self) -> None:
        assert _pyright_results(_REMOVED_KEYWORD_FIXTURE)[0] == _marked_errors(
            _REMOVED_KEYWORD_FIXTURE
        )


class TestRemovedFieldImports:
    """An import of a removed field name is a type error."""

    @pytest.mark.parametrize("config", _CONFIGS)
    def test_mypy_reports_each_import(self, config: str) -> None:
        errors = [
            (line, text)
            for line, kind, text in _run_mypy(_REMOVED_IMPORT_FIXTURE, config)
            if kind == "error"
        ]

        assert {line for line, _ in errors} == _marked_errors(_REMOVED_IMPORT_FIXTURE)
        assert all("[attr-defined]" in text for _, text in errors)

    def test_pyright_reports_each_import(self) -> None:
        errors, _ = _pyright_results(_REMOVED_IMPORT_FIXTURE)

        assert errors == _marked_errors(_REMOVED_IMPORT_FIXTURE)
