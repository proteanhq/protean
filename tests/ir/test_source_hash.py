"""Tests for the source hash and the validator entry the IR records."""

import functools
import hashlib
import re
import types
from datetime import date
from decimal import Decimal
from enum import Enum

import pytest

from protean.exceptions import IncorrectUsageError
from protean.ir.source_hash import source_hash, validator_entry
from tests.ir.support.source_hash import edited, plain, reformatted


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


class Colour(Enum):
    RED = "red"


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
