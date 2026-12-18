"""``Outbox.data`` and ``Outbox.last_error`` accept only JSON content."""

from datetime import UTC, datetime

import pytest

from protean import Aggregate, Event
from protean.exceptions import ValidationError
from protean.fields import Identifier
from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata
from protean.utils.outbox import Outbox

BAD_MESSAGE = "Value at 'at' is of type datetime, which is not a JSON type"


class Sensor(Aggregate):
    name: str

    def record(self, value: float) -> None:
        self.raise_(Read(sensor_id=self.id, value=value))


class Read(Event, part_of=Sensor):
    sensor_id: Identifier(required=True)
    value: float | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["enable_outbox"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"
    test_domain.register(Outbox)
    test_domain.register(Sensor)
    test_domain.register(Read)
    test_domain.init(traverse=False)


def _metadata() -> Metadata:
    return Metadata(
        headers=MessageHeaders(id="m-1", type="Test.Read.v1", stream="test::sensor"),
        domain=DomainMeta(stream_category="test::sensor"),
    )


def _row(data: dict) -> Outbox:
    return Outbox.create_message(
        message_id="m-1",
        stream_name="test::sensor-1",
        message_type="Test.Read.v1",
        data=data,
        metadata=_metadata(),
    )


def test_data_refuses_non_json_content():
    with pytest.raises(ValidationError) as exc_info:
        _row({"at": datetime(2026, 1, 1, tzinfo=UTC)})

    assert exc_info.value.messages == {"data": [BAD_MESSAGE]}


def test_last_error_refuses_non_json_content_on_assignment():
    row = _row({"ok": 1})

    with pytest.raises(ValidationError) as exc_info:
        row.last_error = {"at": datetime(2026, 1, 1, tzinfo=UTC)}

    assert exc_info.value.messages == {"last_error": [BAD_MESSAGE]}
    assert row.last_error is None


def test_mark_failed_writes_json_content():
    row = _row({"ok": 1})

    row.mark_failed(RuntimeError("broker down"))

    assert row.last_error is not None
    assert row.last_error["message"] == "broker down"
    assert row.last_error["retry_count"] == 1


def test_an_event_holding_nan_fails_when_the_outbox_row_is_written(test_domain):
    sensor = Sensor(name="probe")
    sensor.record(float("nan"))

    with pytest.raises(ValidationError) as exc_info:
        test_domain.repository_for(Sensor).add(sensor)

    assert exc_info.value.messages == {
        "data": ["Value at 'value' is nan, which is not a JSON number"]
    }
