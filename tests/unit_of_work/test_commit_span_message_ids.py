"""The commit span carries the ids of the message in context."""

from types import SimpleNamespace
from typing import Any

from protean.core.unit_of_work import _set_message_ids_on_span
from protean.utils.globals import g


class RecordingSpan:
    def __init__(self) -> None:
        self.attributes: dict[str, Any] = {}

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value


def test_no_message_in_context_sets_no_ids(test_domain):
    span = RecordingSpan()
    _set_message_ids_on_span(span)
    assert span.attributes == {}


def test_a_message_without_domain_metadata_sets_no_ids(test_domain):
    g.message_in_context = SimpleNamespace(metadata=SimpleNamespace(domain=None))
    span = RecordingSpan()
    _set_message_ids_on_span(span)
    assert span.attributes == {}


def test_a_message_with_domain_metadata_sets_both_ids(test_domain):
    g.message_in_context = SimpleNamespace(
        metadata=SimpleNamespace(
            domain=SimpleNamespace(correlation_id="corr-1", causation_id="cause-1")
        )
    )
    span = RecordingSpan()
    _set_message_ids_on_span(span)
    assert span.attributes == {
        "protean.correlation_id": "corr-1",
        "protean.causation_id": "cause-1",
    }
