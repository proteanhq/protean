import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.fields.association import _Reference
from protean.utils.reflection import id_field, value_object_fields


class UserAggregate(Aggregate):
    name: str | None = None


class Email(ValueObject):
    address: str | None = None


class Role(Entity):
    name: str | None = field(max_length=50, default=None)


class User(Projection):
    first_name: str | None = None


class UserView(Projection):
    user_id: str = auto(identifier=True)
    email: Email | None = None


def test_that_a_projection_without_an_identifier_field_gets_an_added_id(test_domain):
    test_domain.register(User)
    test_domain.init(traverse=False)

    assert id_field(User).field_name == "id"


def test_that_projections_can_have_value_object_fields(test_domain):
    test_domain.register(Email)
    test_domain.register(UserView)
    test_domain.init(traverse=False)

    assert list(value_object_fields(UserView)) == ["email"]

    view = UserView(email=Email(address="ada@example.com"))
    assert view.email == Email(address="ada@example.com")


def test_that_projections_cannot_have_references():
    with pytest.raises(IncorrectUsageError) as exception:

        class User(Projection):
            user_id: str = auto(identifier=True)
            role = _Reference(Role)

    assert (
        exception.value.args[0]
        == "Field `role` of `User` is a parent link of type `Role`. A projection holds "
        "no entity or aggregate. Declare a value object with the fields "
        "`User.role` needs, and use it as the type."
    )


def test_that_projections_cannot_have_associations():
    with pytest.raises(IncorrectUsageError) as exception:

        class User(Projection):
            user_id: str = auto(identifier=True)
            role: Role | None = None

    assert (
        exception.value.args[0]
        == "Field `role` of `User` names the entity `Role`. A projection holds "
        "no entity or aggregate. Declare a value object with the fields "
        "`User.role` needs, and use it as the type."
    )
