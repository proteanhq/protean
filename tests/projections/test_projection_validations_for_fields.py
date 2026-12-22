import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import HasOne, Identifier, Reference, String
from protean.fields import ValueObject as ValueObjectField


class UserAggregate(Aggregate):
    name: String()


class Email(ValueObject):
    address: String()


class Role(Entity):
    name: String(max_length=50)


class User(Projection):
    first_name: String()


class UserView(Projection):
    user_id: Identifier(identifier=True)
    email = ValueObjectField(Email)


def test_that_projections_should_have_at_least_one_identifier_field(test_domain):
    with pytest.raises(IncorrectUsageError) as exception:
        test_domain.register(User)

    assert (
        exception.value.args[0]
        == "Projection `User` needs to have at least one identifier"
    )


def test_that_projections_can_have_value_object_fields():
    from protean.utils.reflection import _FIELDS

    cf = getattr(UserView, _FIELDS, {})
    assert "email" in cf
    assert isinstance(cf["email"], ValueObjectField)


def test_that_projections_cannot_have_references():
    with pytest.raises(IncorrectUsageError) as exception:

        class User(Projection):
            user_id: Identifier(identifier=True)
            role = Reference(Role)

    assert (
        exception.value.args[0]
        == "Field `role` of `User` is a `Reference` field of `Role`. A projection holds "
        "no entity or aggregate. Declare a value object with the fields "
        "`User.role` needs, and use it as the type."
    )


def test_that_projections_cannot_have_associations():
    with pytest.raises(IncorrectUsageError) as exception:

        class User(Projection):
            user_id: Identifier(identifier=True)
            role = HasOne(Role)

    assert (
        exception.value.args[0]
        == "Field `role` of `User` is a `HasOne` field of `Role`. A projection holds "
        "no entity or aggregate. Declare a value object with the fields "
        "`User.role` needs, and use it as the type."
    )
