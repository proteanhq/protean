"""Value objects that name ``Geo`` from another module without importing it."""

from protean import ValueObject


class AnnotatedAddress(ValueObject):
    city: str | None = None
    geo: "Geo | None" = None  # noqa: F821


class RequiredAddress(ValueObject):
    city: str | None = None
    geo: "Geo"  # noqa: F821


class RetryAddress(ValueObject):
    geo: "RetryGeo | None" = None  # noqa: F821
