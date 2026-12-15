"""Fixture: ``@handle`` takes a class, an event type string, or ``"$any"``."""

from typing import Any

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.domain import Domain
from protean.fields import Identifier
from protean.utils.mixins import handle

domain = Domain(name="Strict")


class Thing(Aggregate, domain=domain):
    thing_id: str = Identifier(identifier=True)


class ThingCreated(Event, part_of=Thing, domain=domain):
    thing_id: str = Identifier(required=True)


class CreateThing(Command, part_of=Thing, domain=domain):
    thing_id: str = Identifier(required=True)


class AuditHandler(EventHandler, part_of=Thing, domain=domain):
    @handle("$any")
    def on_any(self, event: Any) -> None: ...

    @handle(ThingCreated)
    def on_created(self, event: ThingCreated) -> None: ...

    @handle("Other.ThingFact.v1")
    def on_fact(self, event: Any) -> None: ...


class ThingCommands(CommandHandler, part_of=Thing, domain=domain):
    @handle(CreateThing)
    def create(self, command: CreateThing) -> str:
        return command.thing_id


# The decorated method keeps its message and result types.
reveal_type(AuditHandler.on_created)  # R: def (AuditHandler, ThingCreated)
reveal_type(ThingCommands().create(CreateThing(thing_id="t1")))  # R: str

# The framework calls a handler positionally, so a keyword call is an error.
ThingCommands().create(command=CreateThing(thing_id="t1"))  # E: call-arg

handle(42)  # E: arg-type
