"""Tests for the source hash and the validator entry the IR records."""

import functools
import hashlib
import importlib.util
import linecache
import re
import shutil
import types
from datetime import date
from decimal import Decimal
from enum import Enum

import pytest
from pydantic import BaseModel

from protean.exceptions import IncorrectUsageError
from protean.fields.resolved import json_form
from protean.fields.validators import (
    MaxLengthValidator,
    MaxValueValidator,
    MinLengthValidator,
    MinValueValidator,
    PatternValidator,
    RegexValidator,
)
from protean.ir.source_hash import source_hash, validator_entry
from tests.ir.support.source_hash import edited, plain, reformatted, reparsed


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


class Colour(Enum):
    RED = "red"


class Opaque(Enum):
    MARKER = object()
    PAIR = (1, 2)


class TestSourceHash:
    def test_a_function_hashes_to_a_fixed_value(self):
        assert source_hash(plain.is_even) == (
            "sha256:2c9c705db96bbebbc0dd662b65c715447534b313056a99ed3406ec63673f8c96"
        )

    def test_a_function_hashes_its_unparsed_source(self):
        assert source_hash(plain.is_even) == _sha(
            "def is_even(value):\n    return value % 2 == 0"
        )

    def test_comments_spacing_and_docstrings_keep_the_hash(self):
        assert source_hash(reformatted.is_even) == source_hash(plain.is_even)
        assert source_hash(reformatted.is_short) == source_hash(plain.is_short)

    def test_a_body_edit_changes_the_hash(self):
        assert source_hash(edited.is_even) != source_hash(plain.is_even)

    def test_two_lambdas_on_one_line_hash_apart(self):
        positive, small = plain.POSITIVE_AND_SMALL
        assert source_hash(positive) == _sha("lambda v: v > 0")
        assert source_hash(small) == _sha("lambda v: v < 10")

    def test_a_lambda_whose_body_is_a_lambda_hashes_the_outer_one(self):
        outer = plain.NESTED[0]
        assert source_hash(outer) == _sha("lambda x: lambda y: y + x")
        assert source_hash(outer(1)) == _sha("lambda y: y + x")

    def test_a_lambda_body_on_two_lines_hashes_the_whole_body(self):
        assert source_hash(plain.TWO_LINES[0]) == _sha("lambda value: value > 0")

    def test_a_lambda_after_a_non_ascii_character_hashes_its_own_text(self):
        assert source_hash(plain.NOT_ACCENT) == _sha("lambda v: v != 'é'")

    def test_a_lambda_built_by_exec_has_no_hash(self):
        namespace: dict = {}
        exec("check = lambda v: v > 0", namespace)
        assert source_hash(namespace["check"]) is None

    def test_a_lambda_from_an_empty_file_has_no_hash(self, tmp_path):
        source = tmp_path / "empty.py"
        source.write_text("")
        check = eval(compile("lambda v: v > 0", str(source), "eval"))
        assert source_hash(check) is None

    def test_a_lambda_with_no_code_positions_has_no_hash(self):
        code = plain.POSITIVE_AND_SMALL[0].__code__.replace(co_linetable=b"")
        check = types.FunctionType(code, plain.__dict__)
        assert source_hash(check) is None

    def test_a_builtin_has_no_hash(self):
        assert source_hash(len) is None

    def test_a_partial_hashes_the_function_it_wraps(self):
        assert source_hash(plain.SHORT) == source_hash(plain.is_short)
        assert source_hash(plain.SHORT) == _sha(
            "def is_short(value, limit):\n    return len(value) <= limit"
        )

    def test_a_validator_object_hashes_its_class(self):
        validator = plain.LengthBetween(1, 5)
        assert source_hash(validator) == source_hash(plain.LengthBetween)
        assert source_hash(validator) is not None

    def test_a_class_docstring_keeps_the_hash(self):
        assert source_hash(reformatted.Checked()) == source_hash(plain.Checked())

    def test_a_subclass_hash_follows_its_inherited_call(self):
        assert source_hash(plain.Strict(1, 5)) != source_hash(edited.Strict(1, 5))

    def test_a_method_hashes_the_same_as_the_same_function_at_module_level(self):
        assert source_hash(plain.Holder.is_even) == source_hash(plain.is_even)

    def test_a_method_with_a_string_line_at_column_zero_has_a_hash(self):
        assert source_hash(plain.Holder.query) == _sha(
            "def query(self):\n    sql = 'select *\\nfrom orders'\n    return sql"
        )

    @pytest.mark.parametrize("name", ["check", "lam"])
    def test_a_source_that_no_longer_parses_has_no_hash(self, tmp_path, name):
        source = tmp_path / "reparsed.py"
        shutil.copy(reparsed.__file__, source)
        spec = importlib.util.spec_from_file_location("reparsed_copy", source)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert source_hash(getattr(module, name)) is not None
        source.write_text(source.read_text().replace("v > 0", "v >"))
        linecache.checkcache(str(source))
        assert source_hash(getattr(module, name)) is None

    def test_a_wrapped_loop_has_no_hash(self):
        def check(value):
            return value

        check.__wrapped__ = check  # type: ignore[attr-defined]
        assert source_hash(check) is None

    def test_a_callable_object_named_lambda_has_no_hash(self):
        class Named:
            def __call__(self, value):
                return value

        validator = Named()
        validator.__name__ = "<lambda>"  # type: ignore[attr-defined]
        validator.__qualname__ = "<lambda>"  # type: ignore[attr-defined]
        assert source_hash(validator) is None

    def test_an_object_of_a_standard_library_class_has_no_hash(self):
        assert source_hash(functools.cmp_to_key(lambda a, b: 0)) is None


class TestValidatorEntry:
    def test_a_function_records_its_name_and_hash(self):
        assert validator_entry(plain.is_even, "field `Order.code`") == {
            "name": "tests.ir.support.source_hash.plain.is_even",
            "hash": source_hash(plain.is_even),
        }

    def test_a_partial_records_the_arguments_it_binds(self):
        assert validator_entry(plain.SHORT, "field `Order.code`") == {
            "name": "functools.partial(tests.ir.support.source_hash.plain.is_short)",
            "hash": source_hash(plain.is_short),
            "args": {"limit": 5},
        }

    def test_a_validator_object_records_its_constructor_arguments(self):
        entry = validator_entry(plain.LengthBetween(1, 5), "field `Order.code`")
        assert entry == {
            "name": "tests.ir.support.source_hash.plain.LengthBetween",
            "hash": source_hash(plain.LengthBetween),
            "args": {"low": 1, "high": 5},
        }

    def test_arguments_take_their_json_form(self):
        validator = plain.LengthBetween(
            {"b", "a"}, [Decimal("1.5"), date(2026, 1, 2), Colour.RED]
        )
        assert validator_entry(validator, "field `Order.code`")["args"] == {
            "low": ["a", "b"],
            "high": ["1.5", "2026-01-02", "red"],
        }

    def test_a_compiled_pattern_records_its_text(self):
        validator = plain.LengthBetween(re.compile(r"^\d+$"), None)
        assert validator_entry(validator, "field `Order.code`")["args"] == {
            "low": r"^\d+$",
            "high": None,
        }

    @pytest.mark.parametrize(
        ("validator", "args"),
        [
            (MinLengthValidator(2), {"min_length": 2}),
            (MaxLengthValidator(9), {"max_length": 9}),
            (MinValueValidator(Decimal("0.5")), {"min_value": "0.5"}),
            (MaxValueValidator(date(2030, 1, 1)), {"max_value": "2030-01-01"}),
            (PatternValidator("^[a-z]+$"), {"pattern": "^[a-z]+$"}),
        ],
        ids=["min-length", "max-length", "min-value", "max-value", "pattern"],
    )
    def test_each_builtin_validator_records_its_arguments(self, validator, args):
        entry = validator_entry(validator, "field `Order.code`")
        assert entry["args"] == args
        assert entry["hash"] == source_hash(type(validator))

    def test_a_regex_validator_records_its_flags_inline(self):
        entry = validator_entry(
            RegexValidator("x+", flags=re.IGNORECASE), "field `Order.code`"
        )
        assert entry["args"]["regex"] == "(?i)x+"
        assert entry["args"]["flags"] == 2

    @pytest.mark.parametrize(
        ("pattern", "text"),
        [
            (re.compile("x+", re.IGNORECASE | re.MULTILINE), "(?im)x+"),
            (re.compile("(?i)x+"), "(?i)x+"),
            (re.compile(b"x+", re.IGNORECASE), json_form(b"(?i)x+")),
        ],
        ids=["passed-flags", "inline-flags", "bytes"],
    )
    def test_a_compiled_pattern_records_its_flags(self, pattern, text):
        validator = plain.LengthBetween(pattern, None)
        assert validator_entry(validator, "field `Order.code`")["args"]["low"] == text

    def test_a_partial_records_a_positional_argument_by_name(self):
        def check(limit, value):
            return len(value) <= limit

        validator = functools.partial(check, 5)
        assert validator_entry(validator, "field `Order.code`")["args"] == {"limit": 5}

    def test_a_partial_flattens_its_keyword_arguments(self):
        def check(value, **options):
            return value

        validator = functools.partial(check, low=1, high=2)
        assert validator_entry(validator, "field `Order.code`")["args"] == {
            "low": 1,
            "high": 2,
        }

    @pytest.mark.parametrize(
        "value",
        [object(), float("nan"), Decimal("Infinity"), {1: "a"}],
        ids=["object", "nan", "infinite-decimal", "int-key"],
    )
    def test_an_argument_with_no_json_form_raises(self, value):
        with pytest.raises(IncorrectUsageError) as exc:
            validator_entry(plain.LengthBetween(value, 1), "field `Order.code`")
        message = str(exc.value)
        assert "LengthBetween" in message
        assert "field `Order.code`" in message
        assert "`low`" in message

    @pytest.mark.parametrize(
        "member", [Opaque.MARKER, Opaque.PAIR], ids=["object", "tuple"]
    )
    def test_an_enum_argument_whose_value_has_no_json_form_raises(self, member):
        with pytest.raises(IncorrectUsageError) as exc:
            validator_entry(plain.LengthBetween(member, 1), "field `Order.code`")
        assert "`low`" in str(exc.value)

    def test_a_constructor_argument_kept_under_another_name_raises(self):
        class Renamed:
            def __init__(self, limit):
                self.max_length = limit

            def __call__(self, value):
                return value

        with pytest.raises(IncorrectUsageError) as exc:
            validator_entry(Renamed(5), "field `Order.code`")
        assert "Store `limit` as `self.limit`" in str(exc.value)

    def test_a_constructor_with_star_args_raises(self):
        class Starred:
            def __init__(self, *limits):
                self.limits = limits

            def __call__(self, value):
                return value

        with pytest.raises(IncorrectUsageError) as exc:
            validator_entry(Starred(1, 2), "field `Order.code`")
        assert "`*limits`" in str(exc.value)

    def test_a_partial_binding_star_args_raises(self):
        def check(value, *limits):
            return value

        with pytest.raises(IncorrectUsageError) as exc:
            validator_entry(functools.partial(check, 1, 2), "field `Order.code`")
        assert "`*limits`" in str(exc.value)

    def test_a_partial_binding_unknown_arguments_raises(self):
        def check(value):
            return value

        with pytest.raises(IncorrectUsageError) as exc:
            validator_entry(functools.partial(check, 1, 2), "field `Order.code`")
        assert "binds arguments the IR cannot name" in str(exc.value)

    def test_a_keyword_catch_all_parameter_is_skipped(self):
        class Bounded:
            def __init__(self, limit, **options):
                self.limit = limit

            def __call__(self, value):
                return value

        entry = validator_entry(Bounded(3, strict=True), "field `Order.code`")
        assert entry["args"] == {"limit": 3}

    def test_arguments_are_named_by_init_when_the_class_defines_new(self):
        class Limited:
            def __new__(cls, *args, **kwargs):
                return super().__new__(cls)

            def __init__(self, limit):
                self.limit = limit

            def __call__(self, value):
                return value

        entry = validator_entry(Limited(5), "field `Order.code`")
        assert entry["args"] == {"limit": 5}

    def test_arguments_are_named_by_init_when_a_metaclass_defines_call(self):
        class Tracked(type):
            def __call__(cls, *args, **kwargs):
                return super().__call__(*args, **kwargs)

        class Limited(metaclass=Tracked):
            def __init__(self, limit):
                self.limit = limit

            def __call__(self, value):
                return value

        entry = validator_entry(Limited(5), "field `Order.code`")
        assert entry["args"] == {"limit": 5}

    def test_a_class_that_declares_its_signature_names_its_arguments(self):
        class Limited(BaseModel):
            limit: int

            def __call__(self, value):
                return value

        entry = validator_entry(Limited(limit=5), "field `Order.code`")
        assert entry["args"] == {"limit": 5}

    def test_an_object_whose_class_has_no_signature_records_no_args(self):
        class Lookup(dict):
            def __call__(self, value):
                return value

        assert "args" not in validator_entry(Lookup(), "field `Order.code`")

    def test_an_object_with_no_constructor_records_no_args(self):
        class NoArgs:
            def __call__(self, value):
                return value

        assert "args" not in validator_entry(NoArgs(), "field `Order.code`")
