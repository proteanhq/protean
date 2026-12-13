"""``field(pattern=...)``: the whole value must match the regular expression."""

import re

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.fields.validators import PatternValidator, RegexValidator

SKU = r"[A-Z]{3}-\d{3}"
SKU_MESSAGE = f"String should match pattern '{SKU}'"


@pytest.fixture
def product(test_domain):
    class Product(BaseAggregate):
        sku: str = field(pattern=SKU)

    test_domain.register(Product)
    test_domain.init(traverse=False)
    return Product


class TestPatternMatchesTheWholeValue:
    def test_a_full_match_passes(self, product):
        assert product(sku="ABC-123").sku == "ABC-123"

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("xABC-123", id="text-before"),
            pytest.param("ABC-1234", id="text-after"),
            pytest.param("ABC-123\n", id="trailing-newline"),
        ],
    )
    def test_a_partial_match_fails_with_the_pydantic_text(self, product, value):
        with pytest.raises(ValidationError) as exc:
            product(sku=value)

        assert exc.value.messages == {"sku": [SKU_MESSAGE]}

    def test_none_skips_the_check(self, test_domain):
        class Coupon(BaseAggregate):
            code: str | None = field(default=None, pattern=r"[A-Z]+")

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        assert Coupon().code is None
        assert Coupon(code=None).code is None

    def test_an_empty_string_is_checked(self, test_domain):
        class Coupon(BaseAggregate):
            code: str | None = field(default=None, pattern=r"[A-Z]+")

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Coupon(code="")

        assert exc.value.messages == {"code": ["String should match pattern '[A-Z]+'"]}

    def test_the_check_sees_the_sanitized_value(self):
        class Note(BaseAggregate):
            # Matches the escaped form of ``<script>`` and nothing with a raw ``<``.
            body: str = field(sanitize=True, pattern=r"&lt;script&gt;")

        domain = Domain(name="PatternAfterSanitize")
        domain.register(Note)
        domain.init(traverse=False)

        with domain.domain_context():
            assert Note(body="<script>").body == "&lt;script&gt;"
            with pytest.raises(ValidationError):
                Note(body="&lt;script&gt;x")


class TestPatternAtClassCreation:
    def test_an_invalid_expression_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Product(BaseAggregate):
                sku: str = field(pattern="[")

        message = str(exc.value)
        assert "`sku`" in message
        assert "`pattern`" in message

    def test_a_compiled_pattern_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Product(BaseAggregate):
                sku: str = field(pattern=re.compile(r"\d+"))

        message = str(exc.value)
        assert "`sku`" in message
        assert "`pattern`" in message

    def test_a_leading_global_flag_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Product(BaseAggregate):
                sku: str = field(pattern="(?i)abc")

        message = str(exc.value)
        assert message.startswith(
            "Field `sku` declares `pattern` as '(?i)abc', which does not "
            "compile inside an anchor"
        )
        assert message.endswith("Write the rule without a global flag such as `(?i)`.")

    def test_the_spec_and_resolved_field_carry_the_text(self, product):
        assert product.__protean_field_meta__["sku"].pattern == SKU
        assert product.__container_fields__["sku"].pattern == SKU


class TestRegexValidatorKeepsSearching:
    def test_regex_validator_through_validators_passes_a_partial_match(
        self, test_domain
    ):
        class Code(BaseAggregate):
            code: str = field(validators=[RegexValidator(r"\d")])

        test_domain.register(Code)
        test_domain.init(traverse=False)

        assert Code(code="a1").code == "a1"


class TestPatternValidator:
    def test_raises_on_a_partial_match(self):
        with pytest.raises(ValidationError) as exc:
            PatternValidator(r"\d")("a1")

        assert exc.value.messages == r"String should match pattern '\d'"

    def test_passes_a_full_match(self):
        assert PatternValidator(r"\d+")("12") is None
