"""Define the domain models, Hypothesis strategies and settings for the property tests.

The suite checks guarantees the framework claims over randomized histories:

* Replay: ``from_events`` rebuilds the state that ``expected_state`` computes
  independently. A wrong ``@apply`` handler then fails against a different
  implementation. See ``test_replay_determinism``.
* No skip: a checkpoint never skips a committed event. ``test_checkpoint_no_skip``
  checks this with a stateful model.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

from protean import Aggregate, Event, EventHandler
from protean.core.aggregate import apply
from protean.domain import Domain
from protean.fields import Identifier, Integer, String
from protean.server import Engine
from protean.utils import Processing, fqn
from protean.utils.mixins import handle
from tests.shared import init_without_logging

# A property test builds and folds many aggregates per example, so its latency
# varies. A wall-clock deadline would then fail at random under CI load. The
# properties assert ordering and correctness and never timing.
property_settings = settings(
    deadline=None,
    max_examples=200,
    suppress_health_check=[HealthCheck.too_slow],
)


class Created(Event, part_of="Counter"):
    counter_id = Identifier(required=True)
    name = String(max_length=50, required=True)


class Incremented(Event, part_of="Counter"):
    counter_id = Identifier(required=True)
    by = Integer(required=True)


class Renamed(Event, part_of="Counter"):
    counter_id = Identifier(required=True)
    name = String(max_length=50, required=True)


class Counter(Aggregate, event_sourced=True):
    """A named count whose state changes only through its events.

    A replayed stream and a live-built instance are therefore directly comparable.
    """

    name = String(max_length=50)
    value = Integer(default=0)
    # No handler sets it, so a replay takes the declared default.
    step = Integer(default=5)

    @classmethod
    def create(cls, counter_id: str, name: str) -> Counter:
        counter = cls(id=counter_id, name=name)
        counter.raise_(Created(counter_id=counter_id, name=name))
        return counter

    def increment(self, by: int) -> None:
        self.raise_(Incremented(counter_id=self.id, by=by))

    def rename(self, name: str) -> None:
        self.raise_(Renamed(counter_id=self.id, name=name))

    @apply
    def on_created(self, event: Created) -> None:
        self.id = event.counter_id
        self.name = event.name
        self.value = 0

    @apply
    def on_incremented(self, event: Incremented) -> None:
        self.value += event.by

    @apply
    def on_renamed(self, event: Renamed) -> None:
        self.name = event.name


class AllEvents(EventHandler, stream_category="$all"):
    """A handler that subscribes to ``$all``, the stream of every category.

    ``test_checkpoint_no_skip`` checks its checkpoint. The property calls
    ``_gap_safe_batch`` and moves the cursor itself, so the handler never runs.
    """

    @handle(Created)
    def on_created(self, event: Created) -> None:
        pass  # pragma: no cover — never invoked; the property drives the cursor


verification_domain = Domain(name="Verification")
verification_domain.config["event_processing"] = Processing.ASYNC.value
verification_domain.register(Counter)
verification_domain.register(Created)
verification_domain.register(Incremented)
verification_domain.register(Renamed)
verification_domain.register(AllEvents)
init_without_logging(verification_domain)


def build_all_subscription():
    """Return a fresh ``$all`` ``EventStoreSubscription`` from the verification domain.

    ``_gap_safe_batch`` depends only on ``current_position``, ``_gap_first_seen``
    and ``_gap_watermark``. It never touches the store, so the checkpoint property
    calls it without the async engine loop.
    """
    with verification_domain.domain_context():
        engine = Engine(verification_domain, test_mode=True)
    return engine._subscriptions[fqn(AllEvents)]


# ``String`` HTML-escapes ``& < >``, and escaping changes the length (``&``
# becomes ``&amp;``). Near the 50-character limit, an escaped character would
# make the value longer than ``max_length``, and assignment would fail. That
# failure belongs to the sanitizer tests. Without the three characters,
# sanitization changes nothing. This strategy then tests replay alone.
_names = st.text(
    alphabet=st.characters(
        min_codepoint=32, max_codepoint=126, exclude_characters="&<>"
    ),
    min_size=1,
    max_size=50,
)


@st.composite
def counter_histories(draw: st.DrawFn) -> list[Event]:
    """Draw a valid Counter history with one id.

    The history is a ``Created`` followed by any number of ``Incremented`` and
    ``Renamed`` events.
    """
    counter_id = str(uuid4())
    events: list[Event] = [Created(counter_id=counter_id, name=draw(_names))]
    for _ in range(draw(st.integers(min_value=0, max_value=12))):
        if draw(st.booleans()):
            events.append(
                Incremented(counter_id=counter_id, by=draw(st.integers(-1000, 1000)))
            )
        else:
            events.append(Renamed(counter_id=counter_id, name=draw(_names)))
    return events


def expected_state(events: list[Event]) -> dict:
    """Return the state a Counter history should produce, computed in plain Python.

    The computation is independent of the ``@apply`` handlers on ``Counter``.
    Tests compare ``from_events`` against this result. A broken handler then fails
    the test. Examples are a dropped rename, a mis-signed increment and an event
    applied out of order.
    """
    name = ""
    value = 0
    for event in events:
        if isinstance(event, Created):
            name, value = event.name, 0
        elif isinstance(event, Incremented):
            value += event.by
        else:
            # Histories hold only three event types, so this one is ``Renamed``.
            name = event.name
    return {"name": name, "value": value, "step": 5}


def live_build(events: list[Event]) -> Counter:
    """Build a Counter through ``create``, then ``increment`` and ``rename``.

    User code builds a Counter this way, while replay uses ``from_events``.
    """
    created = events[0]
    counter = Counter.create(counter_id=created.counter_id, name=created.name)
    for event in events[1:]:
        if isinstance(event, Incremented):
            counter.increment(event.by)
        else:
            counter.rename(event.name)
    return counter


def message_at(global_position: int):
    """Return a stand-in message with only ``metadata.event_store.global_position``.

    ``_gap_safe_batch`` reads only that attribute.
    """
    return SimpleNamespace(
        metadata=SimpleNamespace(
            event_store=SimpleNamespace(global_position=global_position)
        )
    )
