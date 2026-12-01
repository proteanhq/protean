"""Show which field types a projection accepts and which it rejects.

Usage:
    # These raise IncorrectUsageError:
    # - Projection with Reference field
    # - Projection with HasOne field
    # - Projection without identifier field
    # A ValueObject field is allowed and creates flattened shadow fields.
"""

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import (
    Decimal,
    HasOne,
    Identifier,
    Integer,
    Reference,
    String,
    ValueObject,
)

domain = Domain()


class Email(BaseValueObject):
    """An email address."""

    address: String(required=True)


class Role(BaseEntity):
    """A role a user holds."""

    name: String(max_length=50)


class User(BaseAggregate):
    """A person who uses the system."""

    name: String()


@domain.projection
class UserView:
    """A read model of a user."""

    user_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    email = ValueObject(Email)
    role_name: String(max_length=50)
    age: Integer(default=0)


@domain.projection
class OrderView:
    """A read model of an order."""

    order_id: Identifier(identifier=True, required=True)
    customer_name: String(max_length=100)
    customer_email: String(max_length=200)
    item_count: Integer(default=0)
    total_amount: Decimal(precision=19, scale=4, default=0)
    shipping_city: String(max_length=100)
    shipping_zip: String(max_length=20)


def demonstrate_value_object_allowed():

    class ProjectionWithVO(BaseProjection):
        user_id: Identifier(identifier=True)
        email = ValueObject(Email)

    return True


def demonstrate_reference_restriction():
    try:

        class BadProjection(BaseProjection):
            user_id: Identifier(identifier=True)
            role = Reference(Role)
    except IncorrectUsageError as e:
        return str(e.args[0])


def demonstrate_association_restriction():
    try:

        class BadProjection(BaseProjection):
            user_id: Identifier(identifier=True)
            role = HasOne(Role)
    except IncorrectUsageError as e:
        return str(e.args[0])


def demonstrate_missing_identifier():
    test_domain = Domain()

    class NoIdProjection(BaseProjection):
        first_name: String(max_length=50, required=True)

    try:
        test_domain.register(NoIdProjection)
    except IncorrectUsageError as e:
        return str(e.args[0])


if __name__ == "__main__":
    domain.init(traverse=False)

    result = demonstrate_value_object_allowed()
    print(f"ValueObject allowed in projections: {result}")
    assert result is True

    error = demonstrate_reference_restriction()
    print(f"Reference restriction: {error}")
    assert "Projections can only contain basic field types" in error
    assert "Reference" in error

    error = demonstrate_association_restriction()
    print(f"Association restriction: {error}")
    assert "Projections can only contain basic field types" in error
    assert "HasOne" in error

    error = demonstrate_missing_identifier()
    print(f"Missing identifier: {error}")
    assert "needs to have at least one identifier" in error

    print("\nField validation working correctly!")
