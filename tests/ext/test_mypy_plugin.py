"""Fixtures are grouped into two mypy runs, one for field tests and one for decorator tests.

``@lru_cache`` caches each run, so mypy starts cold at most twice.
"""

import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest
from mypy import api as mypy_api

from tests.ext.test_typed_dispatch import _parse_pyright_report

FIXTURES_DIR = Path(__file__).parent / "fixtures"
_TEST_CONFIG = Path(__file__).parent / "mypy_plugin_test_config.ini"
_REPO_ROOT = Path(__file__).parents[2]

# An explicit --config-file stops mypy_api from reading the project's
# [tool.mypy]. These tests check reveal_type output and base injection on
# minimal fixtures, so these runs leave out the project's `strict = true` and
# `warn_unused_ignores`.
_MYPY_FLAGS = [
    "--config-file",
    str(_TEST_CONFIG),
    "--no-incremental",
    "--show-error-codes",
    "--no-error-summary",
    "--hide-error-context",
]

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
    "field_function.py",
    "auto_function.py",
]

_DECORATOR_FIXTURE_FILES = [
    "decorator_aggregate.py",
    "decorator_entity.py",
    "decorator_projection.py",
    "decorator_command.py",
    "decorator_event.py",
    "decorator_value_object.py",
    "decorator_cross_usage.py",
    "decorator_non_domain.py",
]

_FIXTURE_FILES = _FIELD_FIXTURE_FILES + _DECORATOR_FIXTURE_FILES


def _run_mypy_on(fixture_files: list[str]) -> dict[str, tuple[list[str], list[str]]]:
    """Return the mypy notes and errors for each fixture, keyed by file name."""
    filepaths = [str(FIXTURES_DIR / f) for f in fixture_files]
    result = mypy_api.run([*_MYPY_FLAGS, *filepaths])
    stdout = result[0].strip()
    lines = stdout.splitlines() if stdout else []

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
    return _run_mypy_on(_FIELD_FIXTURE_FILES)


@lru_cache(maxsize=1)
def _run_mypy_decorators() -> dict[str, tuple[list[str], list[str]]]:
    return _run_mypy_on(_DECORATOR_FIXTURE_FILES)


def _get_field_results(fixture: str) -> tuple[list[str], list[str]]:
    return _run_mypy_fields()[fixture]


def _get_decorator_results(fixture: str) -> tuple[list[str], list[str]]:
    return _run_mypy_decorators()[fixture]


def _extract_revealed_types(notes: list[str]) -> list[str]:
    """Return the revealed type in each mypy note, without the ``builtins.`` prefix.

    mypy 2.x prints builtin types unqualified ("str"). Older releases print
    "builtins.str". The expected values in these tests hold on both.
    """
    types = []
    for note in notes:
        match = re.search(r'Revealed type is "([^"]+)"', note)
        if match:
            types.append(match.group(1).replace("builtins.", ""))
    return types


class TestSimpleFields:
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
        # The fixture instantiates no class, so mypy reports no error.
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
    def test_aggregate_field_types(self) -> None:
        notes, errors = _get_field_results("class_fields.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # customer_name: required
            "int | None",  # quantity: optional
            "float | None",  # price: optional
            "bool",  # is_active: has default
        ]
        # mypy reports ``[call-arg]`` errors on ``Order()`` because the plugin
        # synthesizes no ``__init__`` for it.
        type_errors = [e for e in errors if "[call-arg]" not in e]
        assert not type_errors


class TestAssociationFields:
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


class TestFieldFunction:
    """A field declared as ``name: T = field()`` types as ``T`` in the constructor and on access."""

    def test_field_function_resolves_to_the_annotation(self) -> None:
        notes, errors = _get_field_results("field_function.py")
        types = _extract_revealed_types(notes)
        assert types == ["str", "list[str]"]
        assert not errors

    def test_field_is_a_field_specifier_of_the_base_class(self) -> None:
        """Without the plugin, mypy reads only the ``field_specifiers`` tuple.

        A ``field()`` with no default then declares a required argument.
        """
        config = Path(__file__).parent / "mypy_no_plugin_test_config.ini"
        fixture = FIXTURES_DIR / "field_specifier.py"
        stdout, _stderr, _status = mypy_api.run(
            ["--config-file", str(config), *_MYPY_FLAGS[2:], str(fixture)]
        )
        errors = [line for line in stdout.splitlines() if ": error:" in line]
        assert len(errors) == 1
        assert 'Missing named argument "name" for "Customer"' in errors[0]
        assert "field_specifier.py:13:" in errors[0]


class TestAutoFunction:
    def test_auto_field_resolves_to_its_annotation(self) -> None:
        notes, errors = _get_field_results("auto_function.py")

        assert _extract_revealed_types(notes) == ["str"]
        assert not errors


class TestDecoratorAggregate:
    """@domain.aggregate injects BaseAggregate methods and auto-id."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_aggregate.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # customer.id (auto-injected)
            "str",  # customer.name
            "def () -> dict[str, Any]",  # customer.to_dict
            "str",  # Named.id (abstract, still added)
            "Any",  # account.id (BaseAggregate's, since number is the identifier)
        ]

    def test_only_error_is_the_id_keyword_on_an_aggregate_with_an_identifier(
        self,
    ) -> None:
        _notes, errors = _get_decorator_results("decorator_aggregate.py")
        # The fixture reads ``raise_`` and ``_events``, which only the injected
        # base classes define.
        assert len(errors) == 1, errors
        assert 'Unexpected keyword argument "id" for "Account"' in errors[0]


class TestDecoratorEntity:
    """@domain.entity injects BaseEntity methods and auto-id."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_entity.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # addr.id (auto-injected)
            "def () -> dict[str, Any]",  # addr.to_dict
            "str",  # Located.id (abstract, still added)
            "Any",  # parcel.id (BaseEntity's, since barcode is the identifier)
        ]

    def test_only_error_is_the_id_keyword_on_an_entity_with_an_identifier(
        self,
    ) -> None:
        _notes, errors = _get_decorator_results("decorator_entity.py")
        assert len(errors) == 1, errors
        assert 'Unexpected keyword argument "id" for "Parcel"' in errors[0]


class TestDecoratorProjection:
    """@domain.projection adds ``id`` only to a concrete projection that declares no identifier."""

    def test_revealed_types(self) -> None:
        notes, _errors = _get_decorator_results("decorator_projection.py")
        types = _extract_revealed_types(notes)
        assert types == [
            "str",  # summary.id (added)
            "Any",  # book.id (BaseProjection's, since isbn is the identifier)
            "Any",  # Base.id (BaseProjection's, since Base is abstract)
            "Any",  # shelf.id (BaseProjection's, since code is the identifier)
        ]

    def test_only_errors_are_the_id_keyword_on_projections_with_an_identifier(
        self,
    ) -> None:
        _notes, errors = _get_decorator_results("decorator_projection.py")
        assert len(errors) == 2, errors
        assert 'Unexpected keyword argument "id" for "Book"' in errors[0]
        assert 'Unexpected keyword argument "id" for "Shelf"' in errors[1]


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


class TestDecoratorNonDomain:
    """The fixture decorates a class with ``aggregate()`` on an object that is not a ``Domain``."""

    def test_no_base_injection_for_non_domain(self) -> None:
        notes, _errors = _get_decorator_results("decorator_non_domain.py")
        types = _extract_revealed_types(notes)
        # ``str`` is the revealed type of ``obj.name``.
        assert "str" in types

    def test_no_attribute_errors_for_non_domain(self) -> None:
        _notes, errors = _get_decorator_results("decorator_non_domain.py")
        # The fixture reads no injected method, so mypy reports no attribute error.
        assert not errors


class TestMypyDebugPrints:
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
        # The plugin prints one debug line to stderr for each field factory call.
        assert "[protean-mypy-debug]" in result.stderr
        assert (
            "[protean-mypy-debug]   name: callee=NameExpr, "
            "fullname=protean.fields.simple.String"
        ) in result.stderr


_CLASS_KEYWORD_FIXTURE_FILES = [
    "class_keywords_valid.py",
    "class_keywords_wrong.py",
    "class_keywords_init.py",
    "init_false_fields.py",
    "init_false_user_field.py",
    "annotation_only_identifier.py",
]

_NO_PLUGIN_CONFIG = Path(__file__).parent / "typed_dispatch_mypy_no_plugin_config.ini"


@lru_cache(maxsize=1)
def _run_mypy_class_keywords() -> dict[str, tuple[list[str], list[str]]]:
    return _run_mypy_on(_CLASS_KEYWORD_FIXTURE_FILES)


def _line_of(fixture: str, text: str) -> int:
    lines = (FIXTURES_DIR / fixture).read_text().splitlines()
    found = [number for number, line in enumerate(lines, 1) if text in line]
    assert len(found) == 1, found
    return found[0]


def _errors_on(fixture: str, text: str) -> list[str]:
    _notes, errors = _run_mypy_class_keywords()[fixture]
    return [e for e in errors if f"{fixture}:{_line_of(fixture, text)}:" in e]


def _keyword_errors_on(fixture: str, text: str) -> list[str]:
    return [
        e for e in _errors_on(fixture, text) if e.endswith(("[call-arg]", "[arg-type]"))
    ]


class TestClassKeywordsWrongName:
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
    def test_no_errors_for_correct_keywords(self) -> None:
        _notes, errors = _run_mypy_class_keywords()["class_keywords_valid.py"]
        assert errors == []

    def test_enum_and_baseless_classes_are_checked_without_a_crash(self) -> None:
        """The plugin's keyword hook runs for every class.

        An early version of the keyword check crashed mypy on enum classes.
        Guards in ``_check_class_keywords`` return before
        ``calculate_metaclass_type()`` for such a class.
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
            "Any",  # memo.id (turned off in the class statement)
            "Any",  # draft.id (turned off in the class statement)
            "Any",  # receipt.id (turned off in the class statement)
        ]
        assert errors == [
            error
            for call in (
                'Invoice(count="bad")',
                'Note(id="x"',
                'Memo(id="x"',
                'Receipt(id="x"',
            )
            for error in _errors_on("class_keywords_init.py", call)
        ]

    @pytest.mark.parametrize("name", ["Note", "Memo", "Receipt"])
    def test_auto_add_id_field_false_gives_no_id_keyword(self, name: str) -> None:
        errors = _errors_on("class_keywords_init.py", f'{name}(id="x"')
        assert len(errors) == 1
        assert f'Unexpected keyword argument "id" for "{name}"' in errors[0]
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
            _errors_on("class_keywords_init.py", "id: int = field(identifier=True)")
            == []
        )


_ANNOTATION_ONLY = "annotation_only_identifier.py"


def _revealed_on(fixture: str, text: str) -> list[str]:
    notes, _errors = _run_mypy_class_keywords()[fixture]
    prefix = f"{fixture}:{_line_of(fixture, text)}:"
    return _extract_revealed_types([n for n in notes if prefix in n])


class TestAnnotationOnlyIdentifier:
    """``pid: Identifier(identifier=True)`` stops the added ``id``, as the assigned form does."""

    _CLASSES = [
        f"{form}{factory}{element}"
        for form in ("Dec", "Sub")
        for factory in ("Identifier", "Auto")
        for element in ("Aggregate", "Entity", "Projection")
    ] + [
        "SubLocalAggregate",
        "SubUnderscored",
        "DecSubUnderscored",
        "SubAssignedIdentifier",
        "SubPlainDefault",
        "DecConflict",
    ]
    _NO_IDENTIFIER_CLASSES = [
        "DecPlain",
        "DecNotIdentifier",
        "SubPlain",
        "SubNotIdentifier",
        "DecUnderscored",
        "DecUnderscoredAssigned",
        "SubConflict",
        "DecSubConflict",
        "SubModuleConflict",
    ]

    @pytest.mark.parametrize("name", _CLASSES)
    def test_id_is_not_added(self, name: str) -> None:
        assert _revealed_on(_ANNOTATION_ONLY, f"# {name} id") == ["Any"]
        assert _errors_on(_ANNOTATION_ONLY, f"# {name} id") == []

        errors = _errors_on(_ANNOTATION_ONLY, f"# {name} call")
        assert len(errors) == 1, errors
        assert f'Unexpected keyword argument "id" for "{name}"' in errors[0]
        assert errors[0].endswith("[call-arg]")

    @pytest.mark.parametrize("name", _NO_IDENTIFIER_CLASSES)
    def test_id_is_added_without_a_true_identifier(self, name: str) -> None:
        assert _revealed_on(_ANNOTATION_ONLY, f"# {name} id") == ["str"]
        assert _errors_on(_ANNOTATION_ONLY, f"# {name} id") == []


def _run_dmypy_before_and_after(
    module: Path, before: str, after: str, *others: Path
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    """Check *module* with one dmypy daemon, holding *before* and then *after*.

    Both runs also check the *others*, which stay unchanged.
    """
    status_file = module.parent / "dmypy.json"
    dmypy = [sys.executable, "-m", "mypy.dmypy", "--status-file", str(status_file)]

    def run(source: str) -> subprocess.CompletedProcess[str]:
        module.write_text(source)
        return subprocess.run(
            [*dmypy, "run", "--", *_MYPY_FLAGS[:2], *map(str, (module, *others))],
            capture_output=True,
            text=True,
            cwd=module.parent,
            timeout=300,
            check=False,
        )

    try:
        return run(before), run(after)
    finally:
        subprocess.run([*dmypy, "kill"], capture_output=True, timeout=60, check=False)


class TestDaemonRecheck:
    """dmypy rechecks an edited module that holds a synthesized ``__init__``."""

    def test_second_run_after_an_edit_does_not_crash(self, tmp_path: Path) -> None:
        first, second = _run_dmypy_before_and_after(
            tmp_path / "shop.py",
            (FIXTURES_DIR / "daemon_recheck_before.py").read_text(),
            (FIXTURES_DIR / "daemon_recheck_after.py").read_text(),
        )

        assert first.returncode == 0, first.stdout + first.stderr
        assert "Traceback" not in second.stdout + second.stderr
        assert second.stdout.splitlines()[0] == (
            'shop.py:16: error: Unexpected keyword argument "nme" for "Order"; '
            'did you mean "name"?  [call-arg]'
        )

    @pytest.mark.parametrize(
        "after",
        [
            "daemon_identifier_after.py",
            # The keyword makes the plugin read the file again after the edit.
            "daemon_identifier_false.py",
        ],
    )
    def test_id_returns_when_an_annotation_only_field_stops_being_the_identifier(
        self, tmp_path: Path, after: str
    ) -> None:
        first, second = _run_dmypy_before_and_after(
            tmp_path / "shop.py",
            (FIXTURES_DIR / "daemon_identifier_before.py").read_text(),
            (FIXTURES_DIR / after).read_text(),
        )

        assert _extract_revealed_types(first.stdout.splitlines()) == ["Any"], (
            first.stdout + first.stderr
        )
        assert _extract_revealed_types(second.stdout.splitlines()) == ["str"], (
            second.stdout + second.stderr
        )

    def test_subclass_in_another_module_follows_a_moved_default(
        self, tmp_path: Path
    ) -> None:
        package = tmp_path / "daemon_shop"
        shutil.copytree(
            FIXTURES_DIR / "daemon_shop",
            package,
            ignore=shutil.ignore_patterns("__pycache__", "parent_after.py"),
        )
        first, second = _run_dmypy_before_and_after(
            package / "parent.py",
            (FIXTURES_DIR / "daemon_shop" / "parent.py").read_text(),
            (FIXTURES_DIR / "daemon_shop" / "parent_after.py").read_text(),
            package / "child.py",
            package / "calls.py",
        )

        def errors(result: subprocess.CompletedProcess[str]) -> list[str]:
            return [line for line in result.stdout.splitlines() if ": error:" in line]

        assert errors(first) == [
            'calls.py:5: error: Missing named argument "number" for "PricedSeat"  [call-arg]'
        ], first.stdout + first.stderr
        assert errors(second) == [
            'calls.py:6: error: Missing named argument "row" for "PricedSeat"  [call-arg]'
        ], second.stdout + second.stderr


_INIT_FALSE = "init_false_fields.py"

# Each call that passes an ``init=False`` field, with the class and keyword
# mypy names.
_INIT_FALSE_PASSING_CALLS = {
    "# class form passes": ("Order", "status"),
    "# decorator form passes": ("Invoice", "status"),
    "# subclass passes": ("Shipment", "status"),
    "# redeclared passes": ("Redeclared", "name"),
    "# grandchild passes": ("Extended", "name"),
    "# nearest parent passes": ("Combined", "status"),
    "# qualified passes": ("Qualified", "code"),
    "# identifier passes": ("Stamped", "id"),
    "# inherited identifier passes": ("StampedChild", "id"),
    "# own name passes": ("SelfNamed", "field"),
    "# annotation-only name passes": ("DeclaredOnly", "status"),
}


class TestInitFalseFields:
    """An ``init=False`` field declared with ``field()`` is not an ``__init__`` keyword."""

    @pytest.mark.parametrize("marker", list(_INIT_FALSE_PASSING_CALLS))
    def test_call_passing_the_field_is_reported(self, marker: str) -> None:
        errors = _errors_on(_INIT_FALSE, marker)
        class_name, keyword = _INIT_FALSE_PASSING_CALLS[marker]
        assert len(errors) == 1, errors
        assert errors[0].endswith(
            f'Unexpected keyword argument "{keyword}" for "{class_name}"  [call-arg]'
        )

    def test_no_other_line_is_reported(self) -> None:
        _notes, errors = _run_mypy_class_keywords()[_INIT_FALSE]
        expected = sorted(
            _line_of(_INIT_FALSE, marker) for marker in _INIT_FALSE_PASSING_CALLS
        )
        reported = sorted(int(error.split(":")[1]) for error in errors)
        assert reported == expected

    @pytest.mark.parametrize(
        "marker",
        [
            "# class form omits",
            "# decorator form omits",
            "# subclass omits",
            "# kept keywords",
            "# class binding keeps",
            "# qualified class binding keeps",
            "# class import keeps",
            "# class module import keeps",
            "# restored keeps",
            "# inherited identifier omits",
        ],
    )
    def test_call_omitting_the_field_is_clean(self, marker: str) -> None:
        assert _errors_on(_INIT_FALSE, marker) == []

    def test_user_function_named_field_keeps_the_keyword(self) -> None:
        _notes, errors = _run_mypy_class_keywords()["init_false_user_field.py"]
        assert errors == []

    def test_declaration_with_transitions_is_clean(self) -> None:
        lines = (FIXTURES_DIR / _INIT_FALSE).read_text().splitlines()
        declarations = [
            number
            for number, line in enumerate(lines, 1)
            if "init=False, transitions=" in line
        ]
        assert len(declarations) == 2
        _notes, errors = _run_mypy_class_keywords()[_INIT_FALSE]
        assert [e for e in errors if int(e.split(":")[1]) in declarations] == []


# ``a`` reaches ``field`` through ``b``, and ``b`` imports ``a``, so mypy
# defers ``A`` until ``b`` is analyzed.
_CYCLE_MODULES = {
    "__init__.py": "",
    "b.py": "from protean.fields import field as field\nfrom cyc.a import A as A\n",
    "a.py": (
        "from protean import Aggregate\n"
        "{import_line}\n\n\n"
        "class A(Aggregate):\n"
        '    s: str = {callee}(init=False, default="x")\n\n\n'
        'A(s="y")\n'
    ),
}


class TestInitFalseFieldsInImportCycle:
    @pytest.mark.parametrize("b_first", [True, False])
    @pytest.mark.parametrize(
        ("import_line", "callee"),
        [("from cyc.b import field", "field"), ("import cyc.b as b", "b.field")],
    )
    def test_call_passing_the_field_is_reported(
        self, tmp_path: Path, b_first: bool, import_line: str, callee: str
    ) -> None:
        package = tmp_path / "cyc"
        package.mkdir()
        for name, text in _CYCLE_MODULES.items():
            (package / name).write_text(
                text.format(import_line=import_line, callee=callee)
            )
        order = ["b.py", "a.py"] if b_first else ["a.py", "b.py"]
        stdout, _stderr, _status = mypy_api.run(
            [*_MYPY_FLAGS, *(str(package / name) for name in order)]
        )
        assert stdout.strip().endswith(
            'a.py:9: error: Unexpected keyword argument "s" for "A"  [call-arg]'
        ), stdout
        assert stdout.count(": error:") == 1, stdout


class TestAnnotationOnlyIdentifierInImportCycle:
    """The plugin finds the identifier in either file order.

    With ``b.py`` first, mypy defers the class and runs the plugin on it twice.
    """

    @pytest.mark.parametrize("b_first", [True, False])
    def test_id_keyword_is_reported(self, tmp_path: Path, b_first: bool) -> None:
        # Outside ``tests``, mypy resolves the package as ``cyc``.
        package = tmp_path / "cyc"
        shutil.copytree(
            FIXTURES_DIR / "cyc",
            package,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        line = _line_of("cyc/a.py", "# passes id")
        order = ["b.py", "a.py"] if b_first else ["a.py", "b.py"]
        stdout, _stderr, _status = mypy_api.run(
            [*_MYPY_FLAGS, *(str(package / name) for name in order)]
        )
        assert (
            f'a.py:{line}: error: Unexpected keyword argument "id" for "A"' in stdout
        ), stdout


@lru_cache(maxsize=1)
def _pyright_init_false_errors() -> list[tuple[int, str]]:
    pyright = shutil.which("pyright")
    if pyright is None:
        pytest.skip("pyright executable not found on PATH")
    proc = subprocess.run(
        [pyright, "--outputjson", str(FIXTURES_DIR / _INIT_FALSE)],
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
        check=False,
    )
    report = _parse_pyright_report(proc.stdout)
    if report is None:
        raise AssertionError(
            f"pyright did not emit JSON:\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )
    # pyright numbers lines from 0.
    return [
        (diag["range"]["start"]["line"] + 1, diag["message"])
        for diag in report["generalDiagnostics"]
        if diag["severity"] == "error"
    ]


def _pyright_errors_on(marker: str) -> list[str]:
    line = _line_of(_INIT_FALSE, marker)
    return [
        message for number, message in _pyright_init_false_errors() if number == line
    ]


class TestInitFalseFieldsPyright:
    """pyright in standard mode reads the ``init=False`` fixture."""

    def test_fixture_imports_resolve(self) -> None:
        # Without Protean, pyright reports no error on the calls below either.
        assert [
            m for _, m in _pyright_init_false_errors() if "could not be resolved" in m
        ] == []

    def test_call_passing_the_field_is_reported(self) -> None:
        errors = _pyright_errors_on("# class form passes")
        assert errors == ['No parameter named "status"']

    def test_call_omitting_the_field_is_clean(self) -> None:
        assert _pyright_errors_on("# class form omits") == []

    def test_declarations_are_clean(self) -> None:
        lines = (FIXTURES_DIR / _INIT_FALSE).read_text().splitlines()
        declarations = {
            number
            for number, line in enumerate(lines, 1)
            if "init=False, transitions=" in line
        }
        assert len(declarations) == 2
        assert [n for n, _ in _pyright_init_false_errors() if n in declarations] == []
