"""Per-field ``validators=[...]`` skip empty values, so an optional validated field stays optional.

An omitted optional field arrives as ``None``, one of the ``empty_values``.
"""

import pytest

from protean import Aggregate
from protean.exceptions import ValidationError
from protean.fields import field
from protean.fields.validators import RegexValidator


class Account(Aggregate):
    name: str
    # Optional field carrying a format validator that is NOT None-aware.
    referral_code: str | None = field(
        validators=[RegexValidator(regex=r"^[A-Z0-9]{6,12}$", message="bad code")],
        default=None,
    )


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Account)
    test_domain.init(traverse=False)


def test_omitted_optional_field_skips_validators():
    account = Account(name="Acme")
    assert account.referral_code is None


def test_validator_still_runs_on_a_provided_value():
    with pytest.raises(ValidationError) as exc:
        Account(name="Acme", referral_code="bad!")
    assert "bad code" in str(exc.value)


def test_valid_provided_value_passes():
    account = Account(name="Acme", referral_code="ABC123")
    assert account.referral_code == "ABC123"
