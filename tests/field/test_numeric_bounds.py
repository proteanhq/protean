"""A ``min_value`` or ``max_value`` bound must be one the IR can write as JSON.

A field rejects a NaN or infinite bound, a bound that overflows a float on a
field the IR writes it to as a float, and an integer bound with more digits
than Python writes as text. The class statement raises
``ValidationError`` keyed on the argument. ``ResolvedField`` raises it for a
Pydantic constraint in a ``FieldInfo``, which never passes through
``FieldSpec``.
"""

import datetime
import decimal
import sys
from typing import Annotated, Literal

import pytest
from annotated_types import Ge, Gt
from pydantic import Field
from pydantic.fields import FieldInfo

from protean import ValueObject
from protean.exceptions import ValidationError
from protean.fields import Custom, field
from protean.fields.resolved import ResolvedField
from protean.fields.spec import FieldSpec
from protean.utils.reflection import declared_fields

INF = float("inf")
TOO_LARGE = "is too large to write out: it has more digits than Python writes as text"


def _declare(annotation, **options) -> type:
    """Return a value object class whose field ``value`` takes ``options``."""

    class Subject(ValueObject):
        value: annotation = field(**options)

    return Subject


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
            (lambda: _declare(float, max_value=INF), "max_value", "inf"),
            (lambda: _declare(float, min_value=-INF), "min_value", "-inf"),
            (lambda: _declare(float, min_value=float("nan")), "min_value", "nan"),
            (lambda: _declare(decimal.Decimal, max_value=INF), "max_value", "inf"),
            (
                lambda: _declare(
                    decimal.Decimal, max_value=decimal.Decimal("Infinity")
                ),
                "max_value",
                "Infinity",
            ),
            (
                lambda: _declare(decimal.Decimal, min_value=decimal.Decimal("NaN")),
                "min_value",
                "NaN",
            ),
            (
                lambda: _declare(decimal.Decimal, min_value=decimal.Decimal("sNaN")),
                "min_value",
                "sNaN",
            ),
            (lambda: _declare(int, max_value=INF), "max_value", "inf"),
            (lambda: _declare(float, max_value="Infinity"), "max_value", "Infinity"),
            (
                lambda: _declare(decimal.Decimal, max_value="-Infinity"),
                "max_value",
                "-Infinity",
            ),
            (lambda: Custom(float, max_value=INF), "max_value", "inf"),
        ],
    )
    def test_raises_keyed_on_the_argument(self, declare, key, shown):
        """The class statement refuses a bound that is not finite."""
        assert _error(declare) == (key, f"must be a finite number, not {shown}")


class TestFloatOverflow:
    @pytest.mark.parametrize(
        ("declare", "key", "shown"),
        [
            (
                lambda: _declare(float, max_value=decimal.Decimal("1E+10000")),
                "max_value",
                "1E+10000",
            ),
            (
                lambda: _declare(float, min_value=decimal.Decimal("-1E+10000")),
                "min_value",
                "-1E+10000",
            ),
            (lambda: _declare(float, max_value="1e400"), "max_value", "1E+400"),
            (
                lambda: _declare(
                    int, max_value=decimal.Decimal("1" + "0" * 400 + ".5")
                ),
                "max_value",
                "1.000000E+400",
            ),
        ],
    )
    def test_raises_that_the_bound_does_not_fit_a_float(self, declare, key, shown):
        """The class statement refuses a bound that overflows a float."""
        assert _error(declare) == (key, f"{shown} does not fit a float")


class TestIntegerTooLong:
    @pytest.mark.parametrize(
        ("declare", "key"),
        [
            (lambda: _declare(int, max_value=decimal.Decimal("1E+10000")), "max_value"),
            (
                lambda: _declare(int, min_value=-decimal.Decimal("1E+10000")),
                "min_value",
            ),
            (lambda: _declare(int, max_value=10**5000), "max_value"),
            (lambda: _declare(float, max_value=10**5000), "max_value"),
            (lambda: _declare(int, max_value="1E+10000"), "max_value"),
            (
                lambda: _declare(
                    decimal.Decimal,
                    choices=[1, 2],
                    max_value=decimal.Decimal("1E+5000"),
                ),
                "max_value",
            ),
            (
                lambda: _declare(
                    decimal.Decimal,
                    choices=[1, 2],
                    max_value=decimal.Decimal("1E+999999999999"),
                ),
                "max_value",
            ),
        ],
    )
    def test_raises_that_the_bound_is_too_large_to_write_out(self, declare, key):
        """The class statement refuses an integer bound that Python cannot write as text."""
        assert _error(declare) == (key, TOO_LARGE)

    def test_the_limit_is_the_one_str_applies(self):
        limit = sys.get_int_max_str_digits()
        assert limit > 0
        at_limit = decimal.Decimal(f"1E+{limit - 1}")
        str(int(at_limit))  # Python writes this many digits.
        _declare(int, max_value=at_limit)

        over_limit = decimal.Decimal(f"1E+{limit}")
        with pytest.raises(ValueError):
            str(int(over_limit))
        assert _error(lambda: _declare(int, max_value=over_limit)) == (
            "max_value",
            TOO_LARGE,
        )

    def test_no_limit_accepts_any_length(self):
        previous = sys.get_int_max_str_digits()
        sys.set_int_max_str_digits(0)
        try:
            subject = _declare(int, max_value=decimal.Decimal("1E+10000"))
        finally:
            sys.set_int_max_str_digits(previous)

        assert declared_fields(subject)["value"].max_value == decimal.Decimal(
            "1E+10000"
        )


class TestAcceptedBounds:
    @pytest.mark.parametrize(
        ("annotation", "key", "value"),
        [
            (float, "max_value", 1.5),
            (float, "max_value", sys.float_info.max),
            (float, "max_value", decimal.Decimal("1E+300")),
            (float, "min_value", decimal.Decimal("1E-10000")),
            (int, "max_value", decimal.Decimal("1E+300")),
            (int, "max_value", decimal.Decimal("0E+10000")),
            (int, "max_value", 10**300),
            (decimal.Decimal, "max_value", decimal.Decimal("1E+10000")),
            (decimal.Decimal, "max_value", "1E+10000"),
        ],
    )
    def test_is_kept_as_declared(self, annotation, key, value):
        subject = _declare(annotation, **{key: value})

        assert getattr(declared_fields(subject)["value"], key) == value

    # Another check refuses a class with one of these bounds, so each row builds
    # the field declaration alone.
    @pytest.mark.parametrize(
        ("python_type", "key", "value"),
        [
            (float, "max_value", "1e300"),
            # The IR writes an int bound as an int on any field.
            (float, "max_value", 10**400),
            (int, "min_value", True),
            (datetime.date, "min_value", datetime.date(2020, 1, 1)),
        ],
    )
    def test_the_bound_check_keeps_a_bound_that_another_check_refuses(
        self, python_type, key, value
    ):
        spec = FieldSpec(python_type, **{key: value})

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
        spec = FieldSpec(float, choices=[1, 2], max_value=decimal.Decimal("1E+400"))

        assert spec.max_value == decimal.Decimal("1E+400")

    def test_mixed_number_choices_check_the_bound_as_a_float(self):
        assert _error(
            lambda: _declare(
                decimal.Decimal, choices=[0.5, 1.5], max_value=decimal.Decimal("1E+400")
            )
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

    assert _error(lambda: _declare(float, min_value=bound)) == (
        "min_value",
        "-1.222222E+10400 does not fit a float",
    )


def _resolve(annotation) -> ResolvedField:
    field_info = FieldInfo.from_annotation(annotation)
    return ResolvedField("x", field_info, field_info.annotation)


class TestPydanticConstraint:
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
        assert _error(lambda: _resolve(annotation)) == (key, message)

    def test_a_finite_bound_is_kept(self):
        assert _resolve(Annotated[float, Field(le=1.5)]).max_value == 1.5
