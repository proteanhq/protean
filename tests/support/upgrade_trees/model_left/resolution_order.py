# isort: skip_file
from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as Embedded

d = Domain()


class First(Aggregate, abstract=True):
    label = String(referenced_as="first_label")


class Second(Aggregate, abstract=True):
    label = String(referenced_as="second_label")


class Both(First, Second):
    pass


class Twice(Aggregate):
    title = String(referenced_as="old_title")
    title = String()  # noqa: PIE794


class Address(ValueObject):
    city = String(referenced_as="town")


class HomeParty(Aggregate, abstract=True):
    home = Embedded(Address)


class WorkParty(Aggregate, abstract=True):
    home = Embedded(Address)


class Employee(HomeParty, WorkParty):
    pass
