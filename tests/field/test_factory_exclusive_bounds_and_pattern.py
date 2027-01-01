"""``greater_than``, ``less_than`` and ``pattern`` passed to ``FieldSpec``."""

import datetime
import decimal
import re

import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field

TOO_LARGE = "is too large to write out: it has more digits than Python writes as text"


class TestAMisfitRaises:
    @pytest.mark.parametrize(
        "declare, message",
        [
            pytest.param(
                lambda: FieldSpec(str, greater_than=5),
                "`FieldSpec(str)` declares `greater_than`, which fits only `int`, "
                "`float` and `Decimal`.",
                id="greater-than-on-string",
            ),
            pytest.param(
                lambda: FieldSpec(bool, greater_than=0),
                "`FieldSpec(bool)` declares `greater_than`, which fits only `int`, "
                "`float` and `Decimal`.",
                id="greater-than-on-boolean",
            ),
            pytest.param(
                lambda: FieldSpec(datetime.date, less_than=1),
                "`FieldSpec(date)` declares `less_than`, which fits only `int`, "
                "`float` and `Decimal`.",
                id="less-than-on-date",
            ),
            pytest.param(
                lambda: FieldSpec(int, pattern="x"),
                "`FieldSpec(int)` declares `pattern`, which fits only a `str` of kind `standard`.",
                id="pattern-on-integer",
            ),
            pytest.param(
                lambda: FieldSpec(str, field_kind="text", pattern="x"),
                "`FieldSpec(str, field_kind='text')` declares `pattern`, which fits only a `str` of kind `standard`.",
                id="pattern-on-text",
            ),
            pytest.param(
                lambda: FieldSpec(str, field_kind="identifier", pattern="x"),
                "`FieldSpec(str, field_kind='identifier')` declares `pattern`, which fits only a `str` of kind `standard`.",
                id="pattern-on-identifier",
            ),
            pytest.param(
                lambda: FieldSpec(int, min_value=1, greater_than=0),
                "`FieldSpec(int)` declares both `min_value` and `greater_than`, which "
                "bound the same side of the value. Keep one.",
                id="min-value-and-greater-than",
            ),
            pytest.param(
                lambda: FieldSpec(float, max_value=1.0, less_than=2.0),
                "`FieldSpec(float)` declares both `max_value` and `less_than`, which "
                "bound the same side of the value. Keep one.",
                id="max-value-and-less-than",
            ),
        ],
    )
    def test_the_spec_raises(self, declare, message):
        with pytest.raises(IncorrectUsageError) as exc:
            declare()

        assert str(exc.value) == message

    def test_an_invalid_pattern_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            FieldSpec(str, pattern="[")

        assert str(exc.value).startswith(
            "`FieldSpec(str)` declares `pattern` as '[', which is not a valid regular "
            "expression"
        )

    def test_a_compiled_pattern_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            FieldSpec(str, pattern=re.compile(r"\d+"))

        assert str(exc.value) == (
            "`FieldSpec(str)` declares `pattern` as re.compile('\\\\d+'). `pattern` takes "
            "the regular expression as a string."
        )

    def test_a_leading_global_flag_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            FieldSpec(str, pattern="(?i)abc")

        assert "does not compile inside an anchor" in str(exc.value)


class OrderWithCount(Aggregate):
    count: int | None = field(greater_than=0, default=None)


class OrderWithCode(Aggregate):
    code: str | None = field(pattern="A|B", default=None)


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
        spec = FieldSpec(decimal.Decimal, less_than=decimal.Decimal("9.50"))

        assert spec.less_than == decimal.Decimal("9.50")


class TestRepr:
    def test_repr_shows_the_exclusive_bounds(self):
        assert repr(FieldSpec(int, greater_than=0)) == "Integer(greater_than=0)"
        assert repr(FieldSpec(int, less_than=10)) == "Integer(less_than=10)"

    def test_repr_quotes_the_pattern(self):
        assert repr(FieldSpec(str, pattern="A|B")) == "String(pattern='A|B')"
