"""An event with a ``uuid.UUID`` field is stored and read back as a ``UUID``.

Before this, the envelope checksum ran ``json.dumps`` over the payload, which
raised ``TypeError`` on the ``UUID`` object.
"""

import enum
import uuid

import pytest

from protean import Aggregate, Event
from protean.fields import Identifier


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Swatch(Aggregate):
    swatch_id = Identifier(identifier=True)


class SwatchPainted(Event, part_of=Swatch):
    swatch_id = Identifier(identifier=True)
    ref: uuid.UUID
    color: Color


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Swatch)
    test_domain.register(SwatchPainted)
    test_domain.init(traverse=False)


@pytest.mark.eventstore
def test_an_event_with_a_uuid_and_a_member_reads_back_as_raised(test_domain):
    ref = uuid.uuid4()
    identifier = str(uuid.uuid4())
    swatch = Swatch(swatch_id=identifier)
    swatch.raise_(SwatchPainted(swatch_id=identifier, ref=ref, color=Color.RED))

    test_domain.repository_for(Swatch).add(swatch)

    messages = test_domain.event_store.read(f"test::swatch-{identifier}")
    assert len(messages) == 1
    assert messages[0].data["ref"] == str(ref)
    assert messages[0].data["color"] == "red"

    event = messages[0].to_domain_object()
    assert type(event.ref) is uuid.UUID
    assert event.ref == ref
    assert event.color is Color.RED
