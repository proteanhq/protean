"""``greater_than``, ``less_than`` and ``pattern`` passed to a field function."""

import decimal
import re

import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    Boolean,
    Custom,
    Date,
    Decimal,
    Float,
    Identifier,
    Integer,
    String,
    Text,
)
from protean.fields.spec import FieldSpec

TOO_LARGE = "is too large to write out: it has more digits than Python writes as text"


class TestAMisfitRaises:
    @pytest.mark.parametrize(
        "declare, message",
        [
            pytest.param(
                lambda: String(greater_than=5),
                "`String` declares `greater_than`, which fits only `Integer`, "
                "`Float` and `Decimal`.",
                id="greater-than-on-string",
            ),
            pytest.param(
                lambda: Boolean(greater_than=0),
                "`Boolean` declares `greater_than`, which fits only `Integer`, "
                "`Float` and `Decimal`.",
                id="greater-than-on-boolean",
            ),
            pytest.param(
                lambda: Date(less_than=1),
                "`Date` declares `less_than`, which fits only `Integer`, "
                "`Float` and `Decimal`.",
                id="less-than-on-date",
            ),
            pytest.param(
                lambda: Integer(pattern="x"),
                "`Integer` declares `pattern`, which fits only `String`.",
                id="pattern-on-integer",
            ),
            pytest.param(
                lambda: Text(pattern="x"),
                "`Text` declares `pattern`, which fits only `String`.",
                id="pattern-on-text",
            ),
            pytest.param(
                lambda: Identifier(pattern="x"),
                "`Identifier` declares `pattern`, which fits only `String`.",
                id="pattern-on-identifier",
            ),
            pytest.param(
                lambda: Custom(str, pattern="x"),
                "`FieldSpec` declares `pattern`, which fits only `String`.",
                id="pattern-on-custom",
            ),
            pytest.param(
                lambda: Integer(min_value=1, greater_than=0),
                "`Integer` declares both `min_value` and `greater_than`, which "
                "bound the same side of the value. Keep one.",
                id="min-value-and-greater-than",
            ),
            pytest.param(
                lambda: Float(max_value=1.0, less_than=2.0),
                "`Float` declares both `max_value` and `less_than`, which "
                "bound the same side of the value. Keep one.",
                id="max-value-and-less-than",
            ),
        ],
    )
    def test_the_field_function_raises(self, declare, message):
        with pytest.raises(IncorrectUsageError) as exc:
            declare()

        assert str(exc.value) == message

    def test_an_invalid_pattern_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            String(pattern="[")

        assert str(exc.value).startswith(
            "`String` declares `pattern` as '[', which is not a valid regular "
            "expression"
        )

    def test_a_compiled_pattern_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            String(pattern=re.compile(r"\d+"))

        assert str(exc.value) == (
            "`String` declares `pattern` as re.compile('\\\\d+'). `pattern` takes "
            "the regular expression as a string."
        )

    def test_a_leading_global_flag_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            String(pattern="(?i)abc")

        assert "does not compile inside an anchor" in str(exc.value)


class OrderWithCount(Aggregate):
    count = Integer(greater_than=0)


class OrderWithCode(Aggregate):
    code = String(pattern="A|B")


class TestAFittingDeclarationWorks:
    def test_integer_greater_than_bounds_the_value(self, test_domain):
        test_domain.register(OrderWithCount)
        test_domain.init(traverse=False)

        assert OrderWithCount(count=1).count == 1
        with pytest.raises(ValidationError) as exc:
            OrderWithCount(count=0)
        assert list(exc.value.messages) == ["count"]

    def test_string_pattern_matches_the_whole_value(self, test_domain):
        test_domain.register(OrderWithCode)
        test_domain.init(traverse=False)

        assert OrderWithCode(code="A").code == "A"
        with pytest.raises(ValidationError) as exc:
            OrderWithCode(code="AB")
        assert exc.value.messages == {"code": ["String should match pattern 'A|B'"]}


class TestFieldSpecChecksExclusiveBounds:
    @pytest.mark.parametrize("name", ["greater_than", "less_than"])
    @pytest.mark.parametrize(
        "python_type, bound, message",
        [
            pytest.param(
                float, float("inf"), "must be a finite number, not inf", id="inf"
            ),
            pytest.param(
                float, float("nan"), "must be a finite number, not nan", id="nan"
            ),
            pytest.param(
                decimal.Decimal,
                decimal.Decimal("NaN"),
                "must be a finite number, not NaN",
                id="decimal-nan",
            ),
            pytest.param(int, 10**5000, TOO_LARGE, id="too-long"),
        ],
    )
    def test_a_bound_the_ir_cannot_write_raises(
        self, name, python_type, bound, message
    ):
        with pytest.raises(ValidationError) as exc:
            FieldSpec(python_type, **{name: bound})

        assert exc.value.messages == {name: [message]}

    def test_a_decimal_exclusive_bound_builds(self):
        spec = Decimal(less_than=decimal.Decimal("9.50"))

        assert spec.less_than == decimal.Decimal("9.50")


class TestRepr:
    def test_repr_shows_the_exclusive_bounds(self):
        assert repr(Integer(greater_than=0)) == "Integer(greater_than=0)"
        assert repr(Integer(less_than=10)) == "Integer(less_than=10)"

    def test_repr_quotes_the_pattern(self):
        assert repr(String(pattern="A|B")) == "String(max_length=255, pattern='A|B')"
