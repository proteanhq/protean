import pytest

from protean import ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import Float, Integer, String


class Balance(ValueObject):
    currency: String(max_length=3, required=True)
    amount: Float(required=True)

    @invariant.post
    def check_balance_is_positive_if_currency_is_USD(self):
        if self.amount < 0 and self.currency == "USD":
            raise ValidationError({"balance": ["Balance cannot be negative for USD"]})


class NotedBalance(ValueObject):
    """`Balance`'s fields and invariant, plus two optional fields the invariant never reads."""

    currency: String(max_length=3, required=True)
    amount: Float(required=True)
    note: String(max_length=5)
    label: Integer()

    @invariant.post
    def check_balance_is_positive_if_currency_is_USD(self):
        if self.amount < 0 and self.currency == "USD":
            raise ValidationError({"balance": ["Balance cannot be negative for USD"]})


@pytest.fixture(autouse=True)
def register_vo(test_domain):
    test_domain.register(Balance)
    test_domain.register(NotedBalance)


def test_vo_invariant_raises_error_on_initialization(test_domain):
    with pytest.raises(ValidationError) as exc:
        Balance(currency="USD", amount=-100.0)

    assert str(exc.value) == "{'balance': ['Balance cannot be negative for USD']}"


class TestFieldValidationsBeforeInvariants:
    def test_field_validation_errors_prevent_invariant_checks(self, test_domain):
        with pytest.raises(ValidationError) as exc:
            NotedBalance(currency="USD", amount=-100.0)
        assert "balance" in exc.value.messages

        # Note too long (max_length=5), with currency and amount that fail the invariant
        with pytest.raises(ValidationError) as exc:
            NotedBalance(currency="USD", amount=-100.0, note="too long")

        assert "note" in exc.value.messages
        assert "balance" not in exc.value.messages

    def test_required_field_missing_prevents_invariant_checks(self, test_domain):
        with pytest.raises(ValidationError) as exc:
            Balance(currency="USD")

        assert "amount" in exc.value.messages
        assert "is required" in exc.value.messages["amount"][0]
        assert "balance" not in exc.value.messages

    def test_invalid_field_type_prevents_invariant_checks(self, test_domain):
        with pytest.raises(ValidationError) as exc:
            Balance(currency="USD", amount="not_a_number")

        assert "amount" in exc.value.messages
        assert "balance" not in exc.value.messages

    def test_invariants_run_when_field_validations_pass(self, test_domain):
        with pytest.raises(ValidationError) as exc:
            Balance(currency="USD", amount=-100.0)

        assert "balance" in exc.value.messages
        assert "cannot be negative for USD" in exc.value.messages["balance"][0]

    def test_multiple_field_errors_collected_before_invariant_check(self, test_domain):
        # Currency and amount fail the invariant. `note` fails its length check,
        # and `label` fails its type check.
        with pytest.raises(ValidationError) as exc:
            NotedBalance(currency="USD", amount=-100.0, note="too long", label="abc")

        assert "note" in exc.value.messages
        assert "label" in exc.value.messages
        assert "balance" not in exc.value.messages
