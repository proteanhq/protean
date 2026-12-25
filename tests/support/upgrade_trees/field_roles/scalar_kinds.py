from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.fields import String


class InAggregate(Aggregate):
    key = String(identifier=True, max_length=20)


class InEntity(Entity):
    key = String(identifier=True, max_length=20)


class InCommand(Command):
    key = String(identifier=True, max_length=20)


class InEvent(Event):
    key = String(identifier=True, max_length=20)


class InProjection(Projection):
    key = String(identifier=True, max_length=20)


class InQuery(Query):
    key = String(identifier=True, max_length=20)


class InProcessManager(ProcessManager):
    key = String(identifier=True, max_length=20)


class InValueObject(ValueObject):
    key = String(identifier=True, max_length=20)
