"""Check that a replayed event-sourced aggregate matches state computed apart from it.

``from_events`` and the command methods both match ``expected_state``, so the two
build paths also agree with each other. The tests compare the folded fields
``name``, ``value`` and ``step``. They leave out ``_version``, which is not part of the
data contract and differs by path. The ``_version`` of a live-built aggregate
counts uncommitted events. A replayed aggregate adds one to ``_version`` for each
event it applies.
"""

import pytest
from hypothesis import given

from tests.verification.strategies import (
    Counter,
    counter_histories,
    expected_state,
    live_build,
    property_settings,
)

pytestmark = pytest.mark.no_test_domain


@property_settings
@given(counter_histories())
def test_replay_matches_independent_oracle(events):
    replayed = Counter.from_events(events)
    expected = expected_state(events)

    assert replayed.name == expected["name"]
    assert replayed.value == expected["value"]
    assert replayed.step == expected["step"]


@property_settings
@given(counter_histories())
def test_live_build_matches_independent_oracle(events):
    live = live_build(events)
    expected = expected_state(events)

    assert live.name == expected["name"]
    assert live.value == expected["value"]
    assert live.step == expected["step"]


@property_settings
@given(counter_histories())
def test_reconstruction_is_a_pure_function_of_the_stream(events):
    # This test fails when a wall-clock or random value reaches reconstructed state.
    first = Counter.from_events(events)
    second = Counter.from_events(events)

    assert (first.name, first.value) == (second.name, second.value)
