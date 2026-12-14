"""A ``min_value`` or ``max_value`` bound must be one the IR can write as JSON.

A field rejects a NaN or infinite bound, a bound that overflows a float on a
field the IR writes it to as a float, and an integer bound with more digits
than Python writes as text. ``FieldSpec`` raises ``ValidationError`` keyed on
the argument when the field is declared, and an element raises it for a
Pydantic constraint when Protean builds the class.
"""

import datetime
import decimal
import sys
from typing import Annotated, Literal

import pytest
from annotated_types import Ge, Gt
from pydantic import Field

from protean.core.aggregate import BaseAggregate
from protean.exceptions import ValidationError
from protean.fields import Auto, Custom, Date, Decimal, Float, Integer

INF = float("inf")
TOO_LARGE = "is too large to write out: it has more digits than Python writes as text"


def _error(declare) -> tuple[str, str]:
    with pytest.raises(ValidationError) as exc_info:
        declare()
    messages = exc_info.value.messages
    assert len(messages) == 1
    ((key, (message,)),) = messages.items()
    return key, message


class TestNonFiniteBound:
    @pytest.mark.parametrize(
        ("declare", "key", "shown"),
        [
            (lambda: Float(max_value=INF), "max_value", "inf"),
            (lambda: Float(min_value=-INF), "min_value", "-inf"),
            (lambda: Float(min_value=float("nan")), "min_value", "nan"),
            (lambda: Decimal(max_value=INF), "max_value", "inf"),
            (
                lambda: Decimal(max_value=decimal.Decimal("Infinity")),
                "max_value",
                "Infinity",
            ),
            (
                lambda: Decimal(min_value=decimal.Decimal("NaN")),
                "min_value",
                "NaN",
            ),
            (
                lambda: Decimal(min_value=decimal.Decimal("sNaN")),
                "min_value",
                "sNaN",
            ),
            (lambda: Integer(max_value=INF), "max_value", "inf"),
            (lambda: Float(max_value="Infinity"), "max_value", "Infinity"),
            (lambda: Decimal(max_value="-Infinity"), "max_value", "-Infinity"),
            (lambda: Custom(float, max_value=INF), "max_value", "inf"),
        ],
    )
    def test_raises_keyed_on_the_argument(self, declare, key, shown):
        assert _error(declare) == (key, f"must be a finite number, not {shown}")


class TestFloatOverflow:
    @pytest.mark.parametrize(
        ("declare", "key", "shown"),
        [
            (
                lambda: Float(max_value=decimal.Decimal("1E+10000")),
                "max_value",
                "1E+10000",
            ),
            (
                lambda: Float(min_value=decimal.Decimal("-1E+10000")),
                "min_value",
                "-1E+10000",
            ),
            (lambda: Float(max_value="1e400"), "max_value", "1E+400"),
            (
                lambda: Integer(max_value=decimal.Decimal("1" + "0" * 400 + ".5")),
                "max_value",
                "1.000000E+400",
            ),
            (
                lambda: Auto(increment=True, max_value=decimal.Decimal("1E+400")),
                "max_value",
                "1E+400",
            ),
        ],
    )
    def test_raises_that_the_bound_does_not_fit_a_float(self, declare, key, shown):
        assert _error(declare) == (key, f"{shown} does not fit a float")


class TestIntegerTooLong:
    @pytest.mark.parametrize(
        ("declare", "key"),
        [
            (lambda: Integer(max_value=decimal.Decimal("1E+10000")), "max_value"),
            (lambda: Integer(min_value=-decimal.Decimal("1E+10000")), "min_value"),
            (lambda: Integer(max_value=10**5000), "max_value"),
            (lambda: Float(max_value=10**5000), "max_value"),
            (lambda: Integer(max_value="1E+10000"), "max_value"),
            (
                lambda: Decimal(choices=(1, 2), max_value=decimal.Decimal("1E+5000")),
                "max_value",
            ),
            (
                lambda: Decimal(
                    choices=(1, 2), max_value=decimal.Decimal("1E+999999999999")
                ),
                "max_value",
            ),
        ],
    )
    def test_raises_that_the_bound_is_too_large_to_write_out(self, declare, key):
        assert _error(declare) == (key, TOO_LARGE)

    def test_the_limit_is_the_one_str_applies(self):
        limit = sys.get_int_max_str_digits()
        assert limit > 0
        at_limit = decimal.Decimal(f"1E+{limit - 1}")
        str(int(at_limit))  # Python writes this many digits.
        Integer(max_value=at_limit)

        over_limit = decimal.Decimal(f"1E+{limit}")
        with pytest.raises(ValueError):
            str(int(over_limit))
        assert _error(lambda: Integer(max_value=over_limit)) == ("max_value", TOO_LARGE)

    def test_no_limit_accepts_any_length(self):
        previous = sys.get_int_max_str_digits()
        sys.set_int_max_str_digits(0)
        try:
            spec = Integer(max_value=decimal.Decimal("1E+10000"))
        finally:
            sys.set_int_max_str_digits(previous)

        assert spec.max_value == decimal.Decimal("1E+10000")


class TestAcceptedBounds:
    @pytest.mark.parametrize(
        ("factory", "key", "value"),
        [
            (Float, "max_value", 1.5),
            (Float, "max_value", sys.float_info.max),
            (Float, "max_value", decimal.Decimal("1E+300")),
            (Float, "min_value", decimal.Decimal("1E-10000")),
            (Float, "max_value", "1e300"),
            (Integer, "max_value", decimal.Decimal("1E+300")),
            (Integer, "max_value", decimal.Decimal("0E+10000")),
            (Integer, "max_value", 10**300),
            # The IR writes an int bound as an int on any field.
            (Float, "max_value", 10**400),
            (Integer, "min_value", True),
            (Decimal, "max_value", decimal.Decimal("1E+10000")),
            (Decimal, "max_value", "1E+10000"),
            (Date, "min_value", datetime.date(2020, 1, 1)),
        ],
    )
    def test_is_kept_as_declared(self, factory, key, value):
        spec = factory(**{key: value})

        assert getattr(spec, key) == value


class TestOptionalPythonType:
    # ``Custom`` accepts any type, such as ``int | None``. The IR writes a bound
    # on it as it writes one on ``int``.
    def test_an_integral_bound_is_checked_as_an_integer(self):
        spec = Custom(int | None, max_value=decimal.Decimal("1E+400"))

        assert spec.max_value == decimal.Decimal("1E+400")
        assert _error(
            lambda: Custom(int | None, max_value=decimal.Decimal("1E+10000"))
        ) == ("max_value", TOO_LARGE)

    def test_a_fractional_bound_is_checked_as_a_float(self):
        bound = decimal.Decimal("1" + "0" * 400 + ".5")

        assert _error(lambda: Custom(int | None, max_value=bound)) == (
            "max_value",
            "1.000000E+400 does not fit a float",
        )

    def test_a_decimal_bound_on_an_annotated_decimal_is_kept(self):
        spec = Custom(
            Annotated[decimal.Decimal, "meta"] | None,
            max_value=decimal.Decimal("1E+10000"),
        )

        assert spec.max_value == decimal.Decimal("1E+10000")


class TestLiteralPythonType:
    @pytest.mark.parametrize("python_type", [Literal[1, 2], Literal[True, 2] | None])
    def test_an_integral_bound_is_checked_as_an_integer(self, python_type):
        spec = Custom(python_type, max_value=decimal.Decimal("1E+400"))

        assert spec.max_value == decimal.Decimal("1E+400")

    @pytest.mark.parametrize("python_type", [Literal[1, 0.5], Literal["a", 1]])
    def test_any_other_literal_is_checked_as_a_float(self, python_type):
        assert _error(
            lambda: Custom(python_type, max_value=decimal.Decimal("1E+400"))
        ) == ("max_value", "1E+400 does not fit a float")


class TestChoices:
    def test_integer_choices_check_the_bound_as_an_integer(self):
        spec = Float(choices=(1, 2), max_value=decimal.Decimal("1E+400"))

        assert spec.max_value == decimal.Decimal("1E+400")

    def test_mixed_number_choices_check_the_bound_as_a_float(self):
        assert _error(
            lambda: Decimal(choices=(0.5, 1.5), max_value=decimal.Decimal("1E+400"))
        ) == ("max_value", "1E+400 does not fit a float")


def test_a_bound_on_a_decimal_subclass_is_checked_as_a_float():
    class Money(decimal.Decimal):
        pass

    assert _error(lambda: Custom(Money, max_value=decimal.Decimal("1E+10000"))) == (
        "max_value",
        "1E+10000 does not fit a float",
    )


def test_a_long_bound_is_shortened_in_the_message():
    bound = decimal.Decimal("-1" + "2" * 400 + "E+10000")

    assert _error(lambda: Float(min_value=bound)) == (
        "min_value",
        "-1.222222E+10400 does not fit a float",
    )


class TestPydanticConstraint:
    # A ``Field(le=...)`` bound never passes through ``FieldSpec``. The element
    # checks it when Protean builds the class.
    @pytest.mark.parametrize(
        ("annotation", "key", "message"),
        [
            (
                Annotated[float, Field(le=INF)],
                "max_value",
                "must be a finite number, not inf",
            ),
            (
                Annotated[float, Field(lt=INF)],
                "less_than",
                "must be a finite number, not inf",
            ),
            (
                Annotated[float, Field(ge=float("nan"))],
                "min_value",
                "must be a finite number, not nan",
            ),
            (
                Annotated[float, Field(gt=-INF)],
                "greater_than",
                "must be a finite number, not -inf",
            ),
            (
                Annotated[int, Field(le=decimal.Decimal("1E+10000"))],
                "max_value",
                TOO_LARGE,
            ),
            (
                Annotated[float, Gt(INF), Ge(0)],
                "greater_than",
                "must be a finite number, not inf",
            ),
            (
                Annotated[float, Field(lt=float("nan"), le=1.5)],
                "less_than",
                "must be a finite number, not nan",
            ),
        ],
    )
    def test_raises_keyed_on_the_bound(self, annotation, key, message):
        def declare():
            type(
                "Account",
                (BaseAggregate,),
                {"__module__": __name__, "__annotations__": {"x": annotation}},
            )

        assert _error(declare) == (key, message)

    def test_a_finite_bound_is_kept(self):
        account = type(
            "Account",
            (BaseAggregate,),
            {
                "__module__": __name__,
                "__annotations__": {"x": Annotated[float, Field(le=1.5)]},
            },
        )

        assert account.__container_fields__["x"].max_value == 1.5
