import re

import pytest

from protean.utils.eventing import Message
from tests.docs.support import DOCS, load_example

pytestmark = pytest.mark.no_test_domain


def test_the_published_event_is_marked_published():
    example = load_example(
        "patterns/publishing-events-to-external-brokers/001/domain.py"
    )

    assert example.OrderShipped.meta_.published is True


def _paths(message: dict) -> set[str]:
    """Return the dotted path of each metadata field in ``message``."""
    return {
        f"{part}.{name}"
        for part, fields in message["metadata"].items()
        if isinstance(fields, dict) and part not in ("event_store", "extensions")
        for name in fields
    }


def test_the_envelope_table_lists_every_field_as_kept_or_stripped():
    example = load_example("guides/server/external-event-dispatch/001/domain.py")
    with example.domain.domain_context():
        order = example.Order()
        order.ship("1Z999AA10123456784")
        message = Message.from_domain_object(order._events[0])
    kept = _paths(message.to_external_dict())
    stripped = _paths(message.to_dict()) - kept

    page = DOCS / "patterns" / "publishing-events-to-external-brokers.md"
    section = page.read_text(encoding="utf-8").split("## External Message Envelope")[1]
    rows = re.findall(r"^\| `([\w.*]+)` \| ([^|]*)\| ([^|]*)\|", section, re.MULTILINE)
    fields = [row for row in rows if not row[0].endswith(".*")]

    assert kept
    assert {name for name, keeps, _ in fields if keeps.strip()} == kept
    assert {name for name, _, strips in fields if strips.strip()} == stripped
    headers = message.to_external_dict()["metadata"]["headers"]
    assert (headers["idempotency_key"], headers["deadline"]) == (None, None)
