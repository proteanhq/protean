"""Fixture: ``dict[...]`` in the class body of every element kind.

The base class methods are visible on instances, but a bare name in the class
body does not resolve to them, so pydantic's ``BaseModel.dict`` does not
shadow the builtin.
"""

from typing import Any

from protean import Aggregate, Command, Entity, Event, Projection, Query, ValueObject
from protean.domain import Domain
from protean.fields import Dict, Identifier

domain = Domain(name="Strict")


class Snapshot(ValueObject, domain=domain):
    data: dict[str, Any] = Dict()


class Part(Entity, part_of="Thing", domain=domain):
    data: dict[str, Any] = Dict()


class Thing(Aggregate, domain=domain):
    data: dict[str, Any] = Dict()


class ChangeThing(Command, part_of=Thing, domain=domain):
    thing_id: str = Identifier(required=True)
    changes: dict[str, Any] = Dict()


class ThingChanged(Event, part_of=Thing, domain=domain):
    thing_id: str = Identifier(required=True)
    changes: dict[str, Any] = Dict()


class ThingView(Projection, domain=domain):
    thing_id: str = Identifier(identifier=True)
    data: dict[str, Any] = Dict()


class FindThings(Query, part_of=ThingView, domain=domain):
    filters: dict[str, Any] = Dict()


thing = Thing(data={"a": 1})
event = ThingChanged(thing_id="t1", changes={"a": 1})
reveal_type(thing.data)  # R: dict[str, Any]
reveal_type(event.changes)  # R: dict[str, Any]
reveal_type(Snapshot(data={}).data)  # R: dict[str, Any]
reveal_type(Part(data={}).data)  # R: dict[str, Any]
reveal_type(ChangeThing(thing_id="t1").changes)  # R: dict[str, Any]
reveal_type(ThingView(thing_id="t1").data)  # R: dict[str, Any]
reveal_type(FindThings(filters={}).filters)  # R: dict[str, Any]

# Inherited methods stay visible on instances.
reveal_type(event.to_dict())  # R: dict[str, Any]
thing.raise_(event)
