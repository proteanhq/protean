import decimal

from protean import Domain, ValueObject
from protean.fields import field

domain = Domain(name="ValueObjectWithIdentity")


# --8<-- [start:value_object_with_identity]
# ❌ Bad: Adding identity to value object
class Money(ValueObject):
    id: str = field(identifier=True, max_length=36)  # Will raise IncorrectUsageError
    amount: decimal.Decimal | None = None
    currency: str | None = None


# --8<-- [end:value_object_with_identity]

domain.init()
