"""Value objects that name ``Geo`` from another module without importing it."""

from protean.core.value_object import BaseValueObject
from protean.fields import String, ValueObject


class DescriptorAddress(BaseValueObject):
    city = String()
    geo = ValueObject("Geo")


class AnnotatedAddress(BaseValueObject):
    city = String()
    geo: "Geo | None" = None  # noqa: F821


class RequiredAddress(BaseValueObject):
    city = String()
    geo = ValueObject("Geo", required=True)


class RetryAddress(BaseValueObject):
    geo = ValueObject("RetryGeo")
