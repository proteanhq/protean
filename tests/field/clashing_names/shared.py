"""A shared type that quotes the name of a class of this module."""

from protean import ValueObject

type Places = list["Address"]


class Address(ValueObject):
    street: str
