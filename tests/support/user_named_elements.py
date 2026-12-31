"""Elements that take the names of the Protean bases they build on."""

import protean


class Parcel(protean.Aggregate):
    contents: "Entity | None" = None


class Entity(protean.Entity, part_of=Parcel):
    name: str | None = None


class Event(protean.Event, part_of=Parcel):
    name: str | None = None
