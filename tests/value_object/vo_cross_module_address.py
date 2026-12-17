"""Value objects that name ``Geo`` from another module without importing it."""

from protean import ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class DescriptorAddress(ValueObject):
    city = String()
    geo = ValueObjectField("Geo")


class AnnotatedAddress(ValueObject):
    city = String()
    geo: "Geo | None" = None  # noqa: F821


class RequiredAddress(ValueObject):
    city = String()
    geo = ValueObjectField("Geo", required=True)


class RetryAddress(ValueObject):
    geo = ValueObjectField("RetryGeo")
