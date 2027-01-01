"""``protean upgrade`` removes unused imports of a deleted module and lists the removed names that stay."""

import importlib

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.upgrade_rewrite.field_form import WRITTEN_FUNCTIONS

runner = CliRunner()

GUIDE = "See https://docs.proteanhq.com/guides/migration/v0-19/#the-type-named-field-functions-are-removed"


def _module(tmp_path, source):
    (tmp_path / "pyproject.toml").touch()
    path = tmp_path / "module.py"
    path.write_text(source)
    return path


def _run(*args):
    return runner.invoke(app, ["upgrade", *(str(arg) for arg in args)])


def _import_lines(result):
    """Return the place and the fix of each leftover finding, without the guide's address."""
    return [
        line.partition("module.py:")[2].removesuffix(f" {GUIDE}")
        for line in result.stdout.splitlines()
        if " OLD_FIELD_IMPORT " in line
    ]


@pytest.mark.parametrize(
    ("imports", "call", "kept"),
    [
        ("import protean.fields.simple as s", "s.String", []),
        ("import protean.fields.simple", "protean.fields.simple.String", []),
        ("from protean.fields import simple, containers", "simple.String", []),
        ("import os, protean.fields.simple as s", "s.String", ["import os"]),
        ("import protean.fields.simple as s; import os", "s.String", ["import os"]),
        ("from protean.fields.simple import String", "String", []),
    ],
)
def test_the_import_of_a_deleted_module_goes_with_its_last_use(
    tmp_path, imports, call, kept
):
    path = _module(
        tmp_path,
        f"{imports}\n\n\nclass Order:\n    name = {call}(max_length=5, required=True)\n",
    )

    result = _run(path)

    assert result.exit_code == 0, result.stdout
    assert [line for line in path.read_text().splitlines() if line] == [
        "from protean.fields import field",
        *kept,
        "class Order:",
        "    name: str = field(max_length=5)",
    ]
    assert _run("--check", path).stdout == "No old forms found.\n"


def test_an_import_of_a_deleted_module_that_is_still_read_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "import protean.fields.simple\n\n\nclass Order:\n"
        "    name = protean.fields.simple.String(max_length=5, required=True)\n\n\n"
        "VERSION = protean.__version__\n",
    )

    result = _run(path)

    assert result.exit_code == 1
    assert path.read_text().count("import protean.fields.simple\n") == 1
    assert _import_lines(result) == [
        "1: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes the module `protean.fields.simple`. Change each use by hand, then remove the import."
    ]


def test_only_the_alias_that_stays_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "import protean.fields.simple as s\nimport protean.fields.simple as t\n\n\n"
        "class Order:\n    name = s.String(max_length=5, required=True)\n\n\n"
        "KIND = t.String\n",
    )

    result = _run(path)

    assert result.exit_code == 1
    assert "import protean.fields.simple as s\n" not in path.read_text()
    assert "import protean.fields.simple as t\n" in path.read_text()
    assert _import_lines(result) == [
        "2: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes the module `protean.fields.simple`. Change each use by hand, then remove the import.",
        "9: OLD_FIELD_IMPORT Left unchanged: `String` is removed from `protean.fields`. Change this use by hand.",
    ]


def test_a_name_used_outside_a_field_declaration_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "from protean.fields import Field, FieldBase, HasMany\n\n\n"
        "class Money(Field):\n    pass\n\n\n"
        "def is_list(value):\n    return isinstance(value, HasMany)\n",
    )
    before = path.read_bytes()

    check = _run("--check", path)
    result = _run(path)

    expected = [
        "1: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes `Field`, `FieldBase`, `HasMany`. Change each use by hand, then remove the import."
    ]
    assert _import_lines(check) == expected
    assert _import_lines(result) == expected
    assert check.exit_code == result.exit_code == 1
    assert path.read_bytes() == before


def test_an_import_with_no_use_is_listed(tmp_path):
    path = _module(tmp_path, "from protean.fields import String\n")

    result = _run("--check", path)

    assert result.exit_code == 1
    assert _import_lines(result) == [
        "1: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes `String`. Remove the import."
    ]


@pytest.mark.parametrize(
    "imports", ["from protean import fields", "import protean.fields as fields"]
)
def test_a_name_read_through_the_fields_module_is_listed(tmp_path, imports):
    path = _module(
        tmp_path,
        f"{imports}\n\n\nclass Order:\n"
        "    name = fields.String(max_length=5, description=fields.String.__name__)\n\n\n"
        "def is_list(value):\n    return isinstance(value, fields.HasMany)\n",
    )

    result = _run(path)

    assert result.exit_code == 1
    assert "description=fields.String.__name__" in path.read_text()
    assert _import_lines(result) == [
        "5: OLD_FIELD_IMPORT Left unchanged: `String` is removed from `protean.fields`. Change this use by hand.",
        "9: OLD_FIELD_IMPORT Left unchanged: `HasMany` is removed from `protean.fields`. Change this use by hand.",
    ]


def test_each_removed_name_on_one_line_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "from protean import fields\n\nKINDS = (fields.HasMany, fields.HasOne)\n",
    )

    result = _run("--check", path)

    assert _import_lines(result) == [
        "3: OLD_FIELD_IMPORT Left unchanged: `HasMany` is removed from `protean.fields`. Change this use by hand.",
        "3: OLD_FIELD_IMPORT Left unchanged: `HasOne` is removed from `protean.fields`. Change this use by hand.",
    ]


def test_a_quoted_annotation_that_reads_a_removed_name_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "from protean import fields\n\n\n"
        'def target(value: "fields.HasMany"):\n    return value\n',
    )

    result = _run("--check", path)

    assert _import_lines(result) == [
        "4: OLD_FIELD_IMPORT Left unchanged: `HasMany` is removed from `protean.fields`. Change this use by hand."
    ]


def test_a_removed_name_from_the_base_module_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "from protean.fields import base\n"
        "from protean.fields.base import Field, FieldBase\n\n\n"
        "class Money(Field):\n    pass\n\n\n"
        "def is_field(value):\n    return isinstance(value, base.FieldBase)\n",
    )

    result = _run("--check", path)

    assert result.exit_code == 1
    assert _import_lines(result) == [
        "2: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes `Field`, `FieldBase`. Change each use by hand, then remove the import.",
        "10: OLD_FIELD_IMPORT Left unchanged: `FieldBase` is removed from `protean.fields`. Change this use by hand.",
    ]


@pytest.mark.parametrize(
    ("other", "listed"),
    [("from protean.fields.base import *", 1), ("from app.models import *", 0)],
)
def test_a_bare_name_is_listed_when_every_star_import_is_from_a_field_module(
    tmp_path, other, listed
):
    path = _module(
        tmp_path, f"from protean.fields import *\n{other}\n\nKIND = HasMany\n"
    )

    assert len(_import_lines(_run("--check", path))) == listed


def test_a_name_read_through_a_star_import_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "from protean.fields import *\n\n\n"
        "def is_list(value):\n    return isinstance(value, HasMany)\n",
    )

    result = _run("--check", path)

    assert _import_lines(result) == [
        "5: OLD_FIELD_IMPORT Left unchanged: `HasMany` is removed from `protean.fields`. Change this use by hand."
    ]


def test_an_import_inside_a_function_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "def is_list(value):\n    from protean.fields import HasMany\n\n"
        "    return isinstance(value, HasMany)\n",
    )

    result = _run("--check", path)

    (line,) = _import_lines(result)
    assert line.startswith("2: OLD_FIELD_IMPORT ")
    assert "removes `HasMany`" in line


def test_an_import_whose_only_use_is_a_listed_call_gets_no_finding_of_its_own(tmp_path):
    path = _module(
        tmp_path,
        "from protean.fields import String\n\nEmail = String(max_length=254)\n",
    )

    result = _run("--check", path)

    assert "module.py:3: OLD_FIELD_FUNCTION Left unchanged" in result.stdout
    assert _import_lines(result) == []
    assert result.stdout.endswith("1 old form(s) found\n")


def test_an_import_with_one_listed_and_one_unlisted_use_is_listed(tmp_path):
    path = _module(
        tmp_path,
        "from protean.fields import String\n\nEmail = String(max_length=254)\n\n"
        "KINDS = (String,)\n",
    )

    result = _run("--check", path)

    assert "module.py:3: OLD_FIELD_FUNCTION Left unchanged" in result.stdout
    assert _import_lines(result) == [
        "1: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes `String`. Change each use by hand, then remove the import."
    ]


@pytest.mark.parametrize(
    ("source", "fix"),
    [
        (
            "from protean.fields.simple import auto\n\nmake = auto\n",
            "Import `auto` from `protean.fields`, then remove this import.",
        ),
        (
            "from protean.fields.simple import String, auto\n\nKINDS = (String, auto)\n",
            "Import `auto` from `protean.fields` and change each other use by hand, then remove this import.",
        ),
        ("from protean.fields.simple import auto\n", "Remove the import."),
        ("from protean.fields import simple\n", "Remove the import."),
    ],
)
def test_an_import_from_a_deleted_module_is_listed_with_its_fix(tmp_path, source, fix):
    path = _module(tmp_path, source)

    result = _run("--check", path)

    assert result.exit_code == 1
    assert _import_lines(result) == [
        f"1: OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`, because Protean 0.19 removes the module `protean.fields.simple`. {fix}"
    ]


@pytest.mark.parametrize(
    "source",
    [
        "from protean.fields import FieldSpec, ValueObjectList, auto, field, timestamp\n",
        "from pydantic import Field\n\n\nclass A:\n    x: int = Field(default=1)\n",
        "from app.fields import String\n\nprint(String)\n",
        "from .fields import HasMany\n\nprint(HasMany)\n",
    ],
)
def test_a_name_that_is_not_removed_is_not_listed(tmp_path, source):
    path = _module(tmp_path, source)

    assert _run("--check", path).stdout == "No old forms found.\n"


@pytest.mark.parametrize("function", sorted(WRITTEN_FUNCTIONS))
def test_the_named_module_defines_each_function_the_command_writes(function):
    module = importlib.import_module(WRITTEN_FUNCTIONS[function])

    written = getattr(module, function)

    assert written.__module__ == module.__name__
    assert getattr(importlib.import_module("protean.fields"), function) is written
