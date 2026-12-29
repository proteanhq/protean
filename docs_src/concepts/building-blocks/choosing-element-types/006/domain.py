from protean import Domain, ValueObject

domain = Domain(name="MutableValueObject")


class Address(ValueObject):
    street: str | None = None
    city: str | None = None


domain.init()

# --8<-- [start:mutable_value_object]
# ❌ Bad: Trying to modify value object
address = Address(street="123 Main St", city="NYC")
address.street = "456 Oak Ave"  # Will raise IncorrectUsageError
# --8<-- [end:mutable_value_object]
