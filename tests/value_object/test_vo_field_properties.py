import pytest

from protean import Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import field


def test_vo_cannot_contain_fields_marked_unique():
    with pytest.raises(IncorrectUsageError) as exception:

        class Balance(ValueObject):
            currency: str = field(max_length=3, unique=True)
            amount: float

    assert (
        str(exception.value)
        == "Value Objects cannot contain fields marked 'unique' (field 'currency')"
    )


def test_vo_cannot_contain_fields_marked_as_identifiers():
    with pytest.raises(IncorrectUsageError) as exception:

        class Balance(ValueObject):
            currency: str = field(identifier=True, max_length=3)
            amount: float

    assert (
        str(exception.value)
        == "Value Objects cannot contain fields marked 'identifier' (field 'currency')"
    )


class Address(Entity):
    street_address: str | None = None


def test_vo_cannot_have_association_fields():
    with pytest.raises(IncorrectUsageError) as exception:

        class Office(ValueObject):
            addresses: list[Address] = field(default_factory=list)

    assert str(exception.value) == (
        "Field `addresses` of `Office` names the entity `Address`. "
        "A value object holds no entity or aggregate. Declare a value object "
        "with the fields `Office.addresses` needs, and use it as the type."
    )
