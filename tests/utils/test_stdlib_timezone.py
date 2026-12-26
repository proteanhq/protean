"""The framework's own elements hold every datetime in UTC, with a stdlib timezone.

pydantic-core gives a parsed offset its own ``TzInfo`` class, and a ``TzInfo``
freed at interpreter exit can crash the process.
"""

from datetime import UTC, datetime, timezone

import pytest
from pydantic import TypeAdapter

from protean.utils.consume_idempotency import ProcessedMessage
from protean.utils.eventing import MessageHeaders, Metadata
from protean.utils.outbox import Outbox

WITH_OFFSET = "2024-01-02T03:04:05+05:30"
SAME_INSTANT = datetime(2024, 1, 1, 21, 34, 5, tzinfo=UTC)


def _outbox(**overrides) -> Outbox:
    return Outbox(
        message_id="m1",
        stream_name="orders",
        type="Shop.OrderPlaced.v1",
        data={"order_id": "1"},
        metadata_=Metadata(headers=MessageHeaders(id="m1")),
        target_broker="default",
        **overrides,
    )


def _assert_same_instant_in_utc(value: datetime) -> None:
    assert value == SAME_INSTANT
    assert value.isoformat() == "2024-01-01T21:34:05+00:00"
    assert type(value.tzinfo) is timezone


def test_pydantic_alone_gives_a_parsed_offset_its_own_tzinfo():
    parsed = TypeAdapter(datetime).validate_python(WITH_OFFSET)

    assert type(parsed.tzinfo) is not timezone


@pytest.mark.parametrize(
    "name",
    [
        "created_at",
        "published_at",
        "last_processed_at",
        "next_retry_at",
        "locked_until",
    ],
)
def test_outbox_datetimes_read_from_text_are_utc(name):
    _assert_same_instant_in_utc(getattr(_outbox(**{name: WITH_OFFSET}), name))


def test_processed_message_time_read_from_text_is_utc():
    marker = ProcessedMessage(
        message_id="m1", handler="shop.Stats.count", processed_at=WITH_OFFSET
    )

    _assert_same_instant_in_utc(marker.processed_at)


@pytest.mark.parametrize("name", ["time", "deadline"])
def test_message_headers_read_from_strings_carry_a_stdlib_timezone(name):
    headers = MessageHeaders(id="msg-1", type="Test.Event.v1", **{name: WITH_OFFSET})

    _assert_same_instant_in_utc(getattr(headers, name))


@pytest.mark.parametrize(
    "build",
    [
        lambda naive: _outbox(created_at=naive).created_at,
        lambda naive: _outbox(locked_until=naive).locked_until,
        lambda naive: (
            (
                ProcessedMessage(message_id="m1", handler="h", processed_at=naive)
            ).processed_at
        ),
        lambda naive: MessageHeaders(id="m1", time=naive).time,
        lambda naive: MessageHeaders(id="m1", deadline=naive).deadline,
    ],
    ids=["created_at", "locked_until", "processed_at", "time", "deadline"],
)
def test_a_naive_time_is_taken_as_utc(build):
    _assert_same_instant_in_utc(build(SAME_INSTANT.replace(tzinfo=None)))


def test_the_nullable_datetimes_accept_none():
    headers = MessageHeaders(id="msg-1", time=None, deadline=None)

    assert (headers.time, headers.deadline) == (None, None)
    assert _outbox(published_at=None).published_at is None
