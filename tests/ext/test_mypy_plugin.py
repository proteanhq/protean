"""Tests for the Protean mypy plugin.

Runs mypy programmatically on fixture files and verifies that field
factory return types are correctly resolved by the plugin, and that
decorator-based class registration injects the correct base classes.

Fixtures are grouped into two mypy invocations (cached via
``@lru_cache``) — one for field tests and one for decorator tests —
so the expensive cold-start cost is paid at most twice.
"""

import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest
from mypy import api as mypy_api

FIXTURES_DIR = Path(__file__).parent / "fixtures"
_TEST_CONFIG = Path(__file__).parent / "mypy_plugin_test_config.ini"

# Common mypy flags used for all tests. An explicit --config-file isolates the
# fixture runs from the project's pyproject [tool.mypy] (which is otherwise
# auto-discovered by mypy_api): these tests verify plugin behavior
# (reveal_type, base injection) on minimal fixtures, not strict compliance or
# ignore hygiene, so the project's `strict = true` / `warn_unused_ignores` must
# not apply to them.
_MYPY_FLAGS = [
    "--config-file",
    str(_TEST_CONFIG),
    "--no-incremental",
    "--show-error-codes",
    "--no-error-summary",
    "--hide-error-context",
]

# Field fixture files (original tests)
_FIELD_FIXTURE_FILES = [
    "simple_fields.py",
    "optional_fields.py",
    "default_fields.py",
    "container_fields.py",
    "identifier_fields.py",
    "class_fields.py",
    "status_field.py",
    "association_fields.py",
    "custom_field.py",
    "field_annotations.py",
]

# Decorator fixture files (new tests)
_DECORATOR_FIXTURE_FILES = [
    "decorator_aggregate.py",
    "decorator_entity.py",
    "decorator_command.py",
    "decorator_event.py",
    "decorator_value_object.py",
    "decorator_cross_usage.py",
    "decorator_non_domain.py",
]

# Combined list for backwards compatibility
_FIXTURE_FILES = _FIELD_FIXTURE_FILES + _DECORATOR_FIXTURE_FILES


def _run_mypy_on(fixture_files: list[str]) -> dict[str, tuple[list[str], list[str]]]:
    """Run mypy on the given fixture files and return results keyed by filename."""
    filepaths = [str(FIXTURES_DIR / f) for f in fixture_files]
    result = mypy_api.run([*_MYPY_FLAGS, *filepaths])
    stdout = result[0].strip()
    lines = stdout.splitlines() if stdout else []

    # Bucket lines by fixture filename
    results: dict[str, tuple[list[str], list[str]]] = {
        f: ([], []) for f in fixture_files
    }
    for line in lines:
        for fixture in fixture_files:
            if fixture in line:
                notes, errors = results[fixture]
                if ": note:" in line:
                    notes.append(line)
                elif ": error:" in line:
                    errors.append(line)
                break

    return results


@lru_cache(maxsize=1)
def _run_mypy_fields() -> dict[str, tuple[list[str], list[str]]]:
    """Run mypy once on all field fixture files."""
    return _run_mypy_on(_FIELD_FIXTURE_FILES)


@lru_cache(maxsize=1)
def _run_mypy_decorators() -> dict[str, tuple[list[str], list[str]]]:
    """Run mypy once on all decorator fixture files."""
    return _run_mypy_on(_DECORATOR_FIXTURE_FILES)


def _get_field_results(fixture: str) -> tuple[list[str], list[str]]:
    """Get mypy results for a specific field fixture file."""
    return _run_mypy_fields()[fixture]


def _get_decorator_results(fixture: str) -> tuple[list[str], list[str]]:
    """Get mypy results for a specific decorator fixture file."""
    return _run_mypy_decorators()[fixture]


def _extract_revealed_types(notes: list[str]) -> list[str]:
    """Extract the revealed type strings from mypy note output.

    Each note looks like:
        /path/to/file.py:6: note: Revealed type is "str"
    Returns: ["str", ...]

    mypy 2.x prints builtin types unqualified ("str"); older releases prefixed
    them with "builtins." ("builtins.str"). Strip the prefix so the expected
    values below stay stable regardless of which mypy renders the note.
    """
    types = []
    for note in notes:
        match = re.search(r'Revealed type is "([^"]+)"', note)
        if match:
            types.append(match.group(1).replace("builtins.", ""))
    return types


# =====================================================================
# Field factory tests (original)
# =====================================================================


class TestSimpleFields:
    """Field factories for simple types resolve to the correct Python types."""

    def test_required_fields_are_not_optional(self) -> None:
        notes, errors = _get_field_results("simple_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # String(required=True)
            "str",  # Text(required=True)
            "int",  # Integer(required=True)
            "float",  # Float(required=True)
            "decimal.Decimal",  # Decimal(required=True)
            "bool",  # Boolean(required=True)
            "datetime.date",  # Date(required=True)
            "datetime.datetime",  # DateTime(required=True)
        ]
        # No errors expected (no class instantiation in this fixture)
        assert not errors

    def test_optional_fields(self) -> None:
        notes, errors = _get_field_results("optional_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str | None",  # String()
            "int | None",  # Integer()
            "float | None",  # Float()
            "bool | None",  # Boolean()
            "datetime.date | None",  # Date()
            "datetime.datetime | None",  # DateTime()
        ]
        assert not errors

    def test_fields_with_defaults_are_not_optional(self) -> None:
        notes, errors = _get_field_results("default_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # String(default="hello")
            "int",  # Integer(default=0)
            "float",  # Float(default=0.0)
            "bool",  # Boolean(default=True)
        ]
        assert not errors


class TestContainerFields:
    """List and Dict fields resolve to list/dict and are never Optional."""

    def test_container_fields_have_correct_types(self) -> None:
        notes, errors = _get_field_results("container_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "list[Any]",  # List()
            "list[Any]",  # List(content_type=int)
            "dict[str, Any]",  # Dict()
            "list[Any]",  # List(required=True)
            "dict[str, Any]",  # Dict(required=True)
        ]
        assert not errors


class TestIdentifierFields:
    """Identifier and Auto fields resolve correctly."""

    def test_identifier_fields(self) -> None:
        notes, errors = _get_field_results("identifier_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # Identifier(identifier=True) - not Optional
            "str",  # Auto(identifier=True) - not Optional
            "str | None",  # Identifier() - Optional
        ]
        assert not errors


class TestStatusField:
    """Status field factory resolves to str."""

    def test_status_fields_resolve_to_str(self) -> None:
        notes, errors = _get_field_results("status_field.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # Status(OrderStatus, required=True)
            "str",  # Status(OrderStatus, default="DRAFT")
            "str | None",  # Status(OrderStatus, transitions=...) - optional
        ]
        assert not errors


class TestClassFields:
    """Fields declared in domain element classes resolve correctly."""

    def test_aggregate_field_types(self) -> None:
        notes, errors = _get_field_results("class_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # customer_name: required
            "int | None",  # quantity: optional
            "float | None",  # price: optional
            "bool",  # is_active: has default
        ]
        # call-arg errors from Order() are expected (no __init__ synthesis)
        # but there should be no type errors
        type_errors = [e for e in errors if "[call-arg]" not in e]
        assert not type_errors


class TestAssociationFields:
    """Association fields resolve to the correct generic types."""

    def test_has_one_resolves_to_optional_entity(self) -> None:
        notes, _errors = _get_field_results("association_fields.py")
        types = _extract_revealed_types(notes)
        # HasOne(OrderItem) → OrderItem | None
        assert "| None" in types[0]
        assert "OrderItem" in types[0]

    def test_has_many_resolves_to_list(self) -> None:
        notes, _errors = _get_field_results("association_fields.py")
        types = _extract_revealed_types(notes)
        # HasMany(OrderItem) → list[OrderItem]
        assert types[1].startswith("list[")
        assert "OrderItem" in types[1]

    def test_value_object_resolves_to_optional_vo(self) -> None:
        notes, _errors = _get_field_results("association_fields.py")
        types = _extract_revealed_types(notes)
        # ValueObject(Address) → Address | None
        assert "| None" in types[2]
        assert "Address" in types[2]


class TestCustomField:
    """The Custom factory resolves to the type given as its first argument."""

    def test_custom_resolves_to_the_declared_type(self) -> None:
        notes, errors = _get_field_results("custom_field.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "tests.ext.fixtures.custom_field.Color | None",  # Custom(Color)
            "tests.ext.fixtures.custom_field.Color",  # required=True
            "tests.ext.fixtures.custom_field.Color",  # default=Color(...)
            "tests.ext.fixtures.custom_field.Color",  # Brand.color attribute
        ]
        assert not errors


class TestFieldAnnotations:
    """Field descriptors used as type annotations resolve to Python types."""

    def test_field_annotations_resolve_correctly(self) -> None:
        notes, errors = _get_field_results("field_annotations.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # String
            "str",  # Text
            "int",  # Integer
            "float",  # Float
            "bool",  # Boolean
            "datetime.date",  # Date
            "datetime.datetime",  # DateTime
            "str",  # Identifier
        ]
        assert not errors


# =====================================================================
# Decorator base class injection tests
# =====================================================================


class TestDecoratorAggregate:
    """@domain.aggregate injects BaseAggregate methods and auto-id."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_aggregate.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # customer.id (auto-injected)
            "str",  # customer.name
            "def () -> dict[str, Any]",  # customer.to_dict
        ]

    def test_no_attribute_errors(self) -> None:
        _notes, errors = _get_decorator_results("decorator_aggregate.py")
        # raise_ and _events should be accessible without errors
        assert not errors


class TestDecoratorEntity:
    """@domain.entity injects BaseEntity methods and auto-id."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_entity.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # addr.id (auto-injected)
            "def () -> dict[str, Any]",  # addr.to_dict
        ]

    def test_no_attribute_errors(self) -> None:
        _notes, errors = _get_decorator_results("decorator_entity.py")
        assert not errors


class TestDecoratorCommand:
    """@domain.command injects BaseCommand methods."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_command.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "def () -> dict[str, Any]",  # cmd.to_dict
        ]

    def test_no_attribute_errors(self) -> None:
        _notes, errors = _get_decorator_results("decorator_command.py")
        assert not errors


class TestDecoratorEvent:
    """@domain.event injects BaseEvent methods."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_event.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "def () -> dict[str, Any]",  # evt.to_dict
        ]

    def test_no_attribute_errors(self) -> None:
        _notes, errors = _get_decorator_results("decorator_event.py")
        assert not errors


class TestDecoratorValueObject:
    """@domain.value_object injects BaseValueObject methods."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_value_object.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "def () -> dict[str, Any]",  # money.to_dict
        ]

    def test_no_attribute_errors(self) -> None:
        _notes, errors = _get_decorator_results("decorator_value_object.py")
        assert not errors


class TestDecoratorCrossUsage:
    """Cross-type usage: decorator with parens, explicit inheritance."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_cross_usage.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # order.id (with parens)
            "def () -> dict[str, Any]",  # order.to_dict
            "def () -> dict[str, Any]",  # product.to_dict
        ]

    def test_no_attribute_errors(self) -> None:
        _notes, errors = _get_decorator_results("decorator_cross_usage.py")
        assert not errors


# =====================================================================
# Non-Domain decorator and debug print coverage tests
# =====================================================================


class TestDecoratorNonDomain:
    """Non-Domain object with aggregate() method should not inject base classes.

    Exercises the mypy_plugin branch where the decorator receiver
    resolves to a non-Domain type, so _extract_decorator_name_from_expr returns None.
    """

    def test_no_base_injection_for_non_domain(self) -> None:
        notes, _errors = _get_decorator_results("decorator_non_domain.py")
        types = _extract_revealed_types(notes)
        # Should reveal str for obj.name, NOT inject BaseAggregate methods
        assert "str" in types

    def test_no_attribute_errors_for_non_domain(self) -> None:
        _notes, errors = _get_decorator_results("decorator_non_domain.py")
        # Should not have attribute errors (we're not accessing injected methods)
        assert not errors


class TestMypyDebugPrints:
    """Running with PROTEAN_MYPY_DEBUG=1 covers the debug print statements.

    Exercises the _DEBUG gated print statements in:
    - _customize_class_mro_callback
    - _inject_base_class
    - _factory_field
    """

    def test_debug_output_on_stderr(self) -> None:
        import os
        import subprocess

        fixture = str(FIXTURES_DIR / "decorator_aggregate.py")
        env = {**os.environ, "PROTEAN_MYPY_DEBUG": "1"}
        result = subprocess.run(
            ["mypy", *_MYPY_FLAGS, fixture],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        # Debug output goes to stderr, one line per field factory call examined
        assert "[protean-mypy-debug]" in result.stderr
        assert (
            "[protean-mypy-debug]   name: callee=NameExpr, "
            "fullname=protean.fields.simple.String"
        ) in result.stderr


# =====================================================================
# Class keywords and the class-form __init__
# =====================================================================

_CLASS_KEYWORD_FIXTURE_FILES = [
    "class_keywords_valid.py",
    "class_keywords_wrong.py",
    "class_keywords_init.py",
]

_NO_PLUGIN_CONFIG = Path(__file__).parent / "typed_dispatch_mypy_no_plugin_config.ini"


@lru_cache(maxsize=1)
def _run_mypy_class_keywords() -> dict[str, tuple[list[str], list[str]]]:
    """Run mypy once on all class keyword fixture files."""
    return _run_mypy_on(_CLASS_KEYWORD_FIXTURE_FILES)


def _line_of(fixture: str, text: str) -> int:
    """Return the number of the single fixture line that contains *text*."""
    lines = (FIXTURES_DIR / fixture).read_text().splitlines()
    found = [number for number, line in enumerate(lines, 1) if text in line]
    assert len(found) == 1, found
    return found[0]


def _errors_on(fixture: str, text: str) -> list[str]:
    """Return mypy's errors on the fixture line that contains *text*."""
    _notes, errors = _run_mypy_class_keywords()[fixture]
    return [e for e in errors if f"{fixture}:{_line_of(fixture, text)}:" in e]


def _keyword_errors_on(fixture: str, text: str) -> list[str]:
    """Return the ``[call-arg]`` and ``[arg-type]`` errors on a fixture line."""
    return [
        e for e in _errors_on(fixture, text) if e.endswith(("[call-arg]", "[arg-type]"))
    ]


class TestClassKeywordsWrongName:
    """A wrong keyword name on a Pydantic kind gives one ``[call-arg]`` error."""

    def test_misspelt_stream_category_on_aggregate(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class Order(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "stream_categroy"' in errors[0]
        assert 'did you mean "stream_category"?' in errors[0]
        assert errors[0].endswith("[call-arg]")

    def test_misspelt_part_of_on_event(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class OrderPlaced(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "part_off"' in errors[0]
        assert 'did you mean "part_of"?' in errors[0]

    def test_misspelt_part_of_on_value_object(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class Price(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "part_off"' in errors[0]

    def test_extra_is_not_an_aggregate_keyword(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class Extra(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "extra"' in errors[0]
        assert errors[0].endswith("[call-arg]")

    def test_frozen_gives_the_plugin_error_and_the_dataclass_error(self) -> None:
        errors = _errors_on("class_keywords_wrong.py", "class Frozen(")
        assert len(errors) == 2
        assert any(
            'Unexpected keyword argument "frozen"' in e and e.endswith("[call-arg]")
            for e in errors
        )
        assert any(
            "Frozen dataclass cannot inherit from a non-frozen dataclass" in e
            and e.endswith("[misc]")
            for e in errors
        )

    @pytest.mark.parametrize(
        ("header", "keyword"),
        [
            ("class LineItem(", "part_off"),
            ("class PlaceOrder(", "part_off"),
            ("class FindOrder(", "part_off"),
            ("class OrderSummary(", "limt"),
            ("class Fulfilment(", "stream_categroy"),
        ],
    )
    def test_misspelt_keyword_on_the_other_pydantic_kinds(
        self, header: str, keyword: str
    ) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", header)
        assert len(errors) == 1
        assert f'Unexpected keyword argument "{keyword}"' in errors[0]
        assert errors[0].endswith("[call-arg]")

    def test_database_is_not_an_entity_keyword(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class StoredItem(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "database"' in errors[0]
        assert '"__init_subclass__" of "BaseEntity"' in errors[0]


class TestClassKeywordsWrongType:
    """A wrong keyword type on a Pydantic kind gives one ``[arg-type]`` error."""

    def test_abstract_takes_a_bool(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class BadAbstract(")
        assert len(errors) == 1
        assert 'Argument "abstract"' in errors[0]
        assert 'incompatible type "str"; expected "bool"' in errors[0]
        assert errors[0].endswith("[arg-type]")

    def test_domain_takes_a_domain(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class BadDomain(")
        assert len(errors) == 1
        assert 'Argument "domain"' in errors[0]
        assert errors[0].endswith("[arg-type]")


class TestClassKeywordsThroughOtherBases:
    """The check finds the base that defines ``__init_subclass__`` in the MRO."""

    def test_subclass_of_abstract_aggregate_is_checked(self) -> None:
        errors = _keyword_errors_on("class_keywords_wrong.py", "class Account(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "stream_categroy"' in errors[0]

    def test_mixin_before_the_base_reports_once(self) -> None:
        # mypy merges identical messages on one line, so this test cannot see
        # a duplicate call. ``test_second_run_adds_no_second_call`` in
        # ``test_mypy_plugin_unit.py`` covers that.
        errors = _keyword_errors_on("class_keywords_wrong.py", "class Tagged(")
        assert len(errors) == 1
        assert 'Unexpected keyword argument "stream_categroy"' in errors[0]
        assert '"__init_subclass__" of "BaseAggregate"' in errors[0]

    def test_plain_class_kind_keeps_mypys_own_single_error(self) -> None:
        fixture = "class_keywords_wrong.py"
        errors = _errors_on(fixture, "class OrderRepository(")

        line = _line_of(fixture, "class OrderRepository(")
        stdout, _stderr, _status = mypy_api.run(
            [
                "--config-file",
                str(_NO_PLUGIN_CONFIG),
                "--no-incremental",
                "--show-error-codes",
                "--no-error-summary",
                "--hide-error-context",
                str(FIXTURES_DIR / fixture),
            ]
        )
        no_plugin_errors = [
            e
            for e in stdout.splitlines()
            if f"{fixture}:{line}:" in e and ": error:" in e
        ]

        assert len(errors) == 1
        assert 'Unexpected keyword argument "part_off"' in errors[0]
        assert errors == no_plugin_errors

    def test_keywords_passed_as_double_star_go_unchecked(self) -> None:
        assert _errors_on("class_keywords_wrong.py", "class Hidden(") == []


class TestClassKeywordsValid:
    """Correct keywords on each Pydantic kind give no error."""

    def test_no_errors_for_correct_keywords(self) -> None:
        _notes, errors = _run_mypy_class_keywords()["class_keywords_valid.py"]
        assert errors == []

    def test_enum_and_baseless_classes_are_checked_without_a_crash(self) -> None:
        """mypy checks an enum module and a class with no bases with no error.

        The plugin's hook sees every class. This test guards the order of the
        checks before ``calculate_metaclass_type()``.
        """
        fixture = FIXTURES_DIR / "class_keywords_valid.py"
        text = fixture.read_text()
        assert "class Flag(enum.IntFlag, boundary=enum.STRICT):" in text
        assert "class NoBases:" in text

        # A mypy crash prints a traceback to stderr and exits with status 2.
        stdout, stderr, status = mypy_api.run([*_MYPY_FLAGS, str(fixture)])
        assert (stdout, stderr, status) == ("", "", 0)


class TestClassFormInit:
    """A class-form element gets an ``__init__`` from its fields."""

    def test_constructor_accepts_its_fields_and_types_the_id(self) -> None:
        notes, errors = _run_mypy_class_keywords()["class_keywords_init.py"]
        assert _extract_revealed_types(notes) == [
            "str",  # order.id (auto-injected)
            "int",  # account.id (declared on the subclass)
        ]
        assert errors == _errors_on(
            "class_keywords_init.py", 'Invoice(count="bad")'
        ) + _errors_on("class_keywords_init.py", 'Note(id="x"')

    def test_auto_add_id_field_false_gives_no_id_keyword(self) -> None:
        errors = _errors_on("class_keywords_init.py", 'Note(id="x"')
        assert len(errors) == 1
        assert 'Unexpected keyword argument "id" for "Note"' in errors[0]
        assert errors[0].endswith("[call-arg]")

    def test_plain_annotation_keeps_its_type(self) -> None:
        errors = _errors_on("class_keywords_init.py", 'Invoice(count="bad")')
        assert len(errors) == 1
        assert 'Argument "count" to "Invoice" has incompatible type "str"' in errors[0]
        assert errors[0].endswith("[arg-type]")

    def test_decorated_init_is_kept(self) -> None:
        assert _errors_on("class_keywords_init.py", "def __init__(self") == []
        assert _errors_on("class_keywords_init.py", "Cart(size=1)") == []

    def test_fixture_calls_the_constructor_without_ignores(self) -> None:
        text = (FIXTURES_DIR / "class_keywords_init.py").read_text()
        assert 'Order(id="x", name="a", qty=1)' in text
        assert "type: ignore" not in text

    def test_subclass_of_abstract_base_declares_its_own_id(self) -> None:
        assert (
            _errors_on("class_keywords_init.py", "id = Integer(identifier=True)") == []
        )


class TestDaemonRecheck:
    """dmypy rechecks an edited module that holds a synthesized ``__init__``."""

    def test_second_run_after_an_edit_does_not_crash(self, tmp_path: Path) -> None:
        module = tmp_path / "shop.py"
        shutil.copyfile(FIXTURES_DIR / "daemon_recheck_before.py", module)
        status_file = tmp_path / "dmypy.json"
        dmypy = [sys.executable, "-m", "mypy.dmypy", "--status-file", str(status_file)]

        def run() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [*dmypy, "run", "--", *_MYPY_FLAGS[:2], str(module)],
                capture_output=True,
                text=True,
                cwd=tmp_path,
                timeout=300,
                check=False,
            )

        try:
            first = run()
            shutil.copyfile(FIXTURES_DIR / "daemon_recheck_after.py", module)
            second = run()
        finally:
            subprocess.run(
                [*dmypy, "kill"], capture_output=True, timeout=60, check=False
            )

        assert first.returncode == 0, first.stdout + first.stderr
        assert "Traceback" not in second.stdout + second.stderr
        assert second.stdout.splitlines()[0] == (
            'shop.py:16: error: Unexpected keyword argument "nme" for "Order"; '
            'did you mean "name"?  [call-arg]'
        )
