"""Class statements on ``Repository`` for the type-checker test.

The checkers read this file and never run it. Each bad keyword sits in its own
class, because a checker can stop at the first bad keyword of a class. Each
line marked ``unchecked`` holds a bad keyword on a Pydantic kind. Neither
checker reports it, because Pydantic's metaclass on these bases takes any
keyword.
"""

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    Repository,
    ValueObject,
)


class Order(Aggregate):
    pass


class OrderRepository(Repository, part_of=Order, database_type="memory"):
    pass


class MisspelledRepository(Repository, part_off=Order):  # bad: part_off
    pass


class MistypedRepository(Repository, part_of=Order, database_type=1):  # bad: type
    pass


class UnknownOnAggregate(Aggregate, bogus=1):  # unchecked: unknown
    pass


class MistypedOnAggregate(Aggregate, abstract="x"):  # unchecked: type
    pass


class UnknownOnEntity(Entity, bogus=1):  # unchecked: unknown
    pass


class UnknownOnValueObject(ValueObject, bogus=1):  # unchecked: unknown
    pass


class UnknownOnCommand(Command, bogus=1):  # unchecked: unknown
    pass


class MistypedOnEvent(Event, published=3):  # unchecked: type
    pass


class UnknownOnQuery(Query, bogus=1):  # unchecked: unknown
    pass


class UnknownOnProjection(Projection, bogus=1):  # unchecked: unknown
    pass


class UnknownOnProcessManager(ProcessManager, bogus=1):  # unchecked: unknown
    pass
