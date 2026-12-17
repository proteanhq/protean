import pytest

from protean import EventSourcedRepository
from protean.exceptions import NotSupportedError


def test_event_sourced_aggregate_cannot_be_initialized():
    with pytest.raises(NotSupportedError) as exc:
        EventSourcedRepository()

    assert str(exc.value) == "BaseEventSourcedRepository cannot be instantiated"
