"""Fixture: subclasses whose parents decide which keywords the constructor requires."""

from protean import ValueObject


class Named(ValueObject):
    name: str = "a"


class Titled(Named):
    name: str


Named()
Titled(name="a")
Titled()


class DefaultedSize(ValueObject):
    size: int = 1


class RequiredSize(ValueObject):
    size: int


class DefaultedSizeFirst(DefaultedSize, RequiredSize):
    pass


class RequiredSizeFirst(RequiredSize, DefaultedSize):
    pass


DefaultedSizeFirst()
RequiredSizeFirst()


class Root(ValueObject):
    name: str


class Same(Root):
    pass


class Defaulted(Root):
    name: str = "a"


class SameFirst(Same, Defaulted):
    pass


class DefaultedFirst(Defaulted, Same):
    pass


DefaultedFirst()
SameFirst()
