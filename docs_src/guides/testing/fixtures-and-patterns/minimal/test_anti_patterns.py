from unittest.mock import Mock

import pytest
from myapp.models import Money, User

from protean.exceptions import IncorrectUsageError, ValidationError


# --8<-- [start:mock]
# BAD: Mocking hides real behavior
def test_activation_with_a_mock():
    user = Mock(spec=User)
    user.status = "ACTIVE"
    user.activate()
    assert user.status == "ACTIVE"  # passes even if activate() is broken


# GOOD: Use real objects
def test_activation():
    user = User(name="John", email="john@example.com")
    user.activate()
    assert user.status == "ACTIVE"


# --8<-- [end:mock]


# --8<-- [start:shared_state]
# BAD: Module-level state without cleanup
users_created: list[User] = []


def test_one():
    users_created.append(User(name="Alice"))


def test_two():
    # users_created still has Alice from test_one!
    assert users_created == []  # fails without the fixture below


# GOOD: Use fixtures for cleanup
@pytest.fixture(autouse=True)
def reset_state():
    users_created.clear()
    yield


# --8<-- [end:shared_state]


# --8<-- [start:framework]
# BAD: Testing that a required field is required
def test_string_required():
    with pytest.raises(ValidationError):
        # name is required -- Protean already guarantees this
        User()  # type: ignore[call-arg]  # pyright: ignore[reportCallIssue]


# BAD: Testing value object immutability
def test_money_is_immutable():
    m = Money(amount=10.0)
    with pytest.raises(IncorrectUsageError):
        m.amount = 20.0  # Protean guarantees immutability


# GOOD: Test YOUR business rules and custom logic
def test_user_cannot_activate_without_email():
    user = User(name="John")
    with pytest.raises(ValidationError) as exc:
        user.activate()
    assert "email required for activation" in str(exc.value.messages)


# --8<-- [end:framework]
