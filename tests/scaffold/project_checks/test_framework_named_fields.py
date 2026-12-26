"""Checks for a slice in a project from ``protean new``.

``tests/scaffold/test_slice_generator.py`` writes the slice into the project and
runs these checks there.
"""

from scaffolded.domain import scaffolded
from scaffolded.thing.aggregate import Thing
from scaffolded.thing.commands import CreateThing


def test_the_thing_is_read_back_by_the_id_its_command_returns() -> None:
    thing_id = scaffolded.process(
        CreateThing(name="a name", field="a", note="b"), asynchronous=False
    )

    found = scaffolded.repository_for(Thing).get(thing_id)

    assert (found.thing_id, found.field, found.note) == (thing_id, "a", "b")


def test_the_thing_raises_its_created_event_with_its_id() -> None:
    thing = Thing.create(name="a name", field="a", note="b")

    assert [(type(event).__name__, event.thing_id) for event in thing._events] == [
        ("ThingCreated", thing.thing_id)
    ]
