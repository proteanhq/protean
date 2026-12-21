import pytest

from protean import Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, HasMany, String


def test_vo_cannot_contain_fields_marked_unique():
    with pytest.raises(IncorrectUsageError) as exception:

        class Balance(ValueObject):
            currency: String(max_length=3, required=True, unique=True)
            amount: Float(required=True)

    assert (
        str(exception.value)
        == "Value Objects cannot contain fields marked 'unique' (field 'currency')"
    )


def test_vo_cannot_contain_fields_marked_as_identifiers():
    with pytest.raises(IncorrectUsageError) as exception:

        class Balance(ValueObject):
            currency: String(max_length=3, required=True, identifier=True)
            amount: Float(required=True)

    assert (
        str(exception.value)
        == "Value Objects cannot contain fields marked 'identifier' (field 'currency')"
    )


class Address(Entity):
    street_address: String()


def test_vo_cannot_have_association_fields():
    with pytest.raises(IncorrectUsageError) as exception:

        class Office(ValueObject):
            addresses = HasMany(Address)

    assert str(exception.value) == (
        "Field `addresses` of `Office` is a `HasMany` field of `Address`. "
        "A value object holds no entity or aggregate. Declare a value object "
        "with the fields `Office.addresses` needs, and use it as the type."
    )
