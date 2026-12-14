"""Checks for a slice in a project from ``protean new``.

``tests/scaffold/test_slice_generator.py`` writes the slice into the project and
runs these checks there.
"""

from scaffolded.domain import scaffolded
from scaffolded.thing.aggregate import Thing
from scaffolded.thing.commands import CreateThing


def test_the_thing_is_read_back_by_its_authored_id() -> None:
    scaffolded.process(
        CreateThing(
            id="thing-1",
            name="a name",
            Text="a",
            note="b",
            Identifier="i",
            ref="r",
        )
    )

    found = scaffolded.repository_for(Thing).get("thing-1")

    assert (found.id, found.Text, found.note, found.Identifier, found.ref) == (
        "thing-1",
        "a",
        "b",
        "i",
        "r",
    )


def test_the_thing_raises_its_created_event_with_the_authored_id() -> None:
    thing = Thing.create(
        id="thing-1", name="a name", Text="a", note="b", Identifier="i", ref="r"
    )

    assert [(type(event).__name__, event.thing_id) for event in thing._events] == [
        ("ThingCreated", "thing-1")
    ]
