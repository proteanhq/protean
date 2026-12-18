"""An aggregate's ``to_dict()`` writes each type in its one JSON form."""

import json
import uuid
from datetime import time, timedelta, timezone

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError

ID_TEXT = "12345678-1234-5678-1234-567812345678"


class Opening(ValueObject):
    starts: time


class Venue(Aggregate):
    ref: uuid.UUID | None = None
    opens: time | None = None
    length: timedelta | None = None
    blob: bytes | None = None
    chunks: list[bytes] | None = None
    gaps: dict[str, timedelta] | None = None
    refs: set[uuid.UUID] | None = None
    opening: Opening | None = None


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Opening)
    test_domain.register(Venue)
    test_domain.init(traverse=False)


def test_uuid_writes_its_text():
    assert Venue(ref=uuid.UUID(ID_TEXT)).to_dict()["ref"] == ID_TEXT


@pytest.mark.parametrize(
    ("value", "written"),
    [
        (time(10, 30), "10:30:00"),
        (
            time(10, 30, 0, 500, tzinfo=timezone(timedelta(hours=5, minutes=30))),
            "10:30:00.000500+05:30",
        ),
    ],
)
def test_time_writes_iso_text(value, written):
    assert Venue(opens=value).to_dict()["opens"] == written


@pytest.mark.parametrize(
    ("value", "written"),
    [
        (timedelta(hours=2), "PT2H"),
        (timedelta(days=1, hours=2, minutes=3, seconds=4.5), "P1DT2H3M4.5S"),
        (timedelta(days=-1, seconds=3600), "-PT23H"),
        (timedelta(0), "PT0S"),
        (timedelta(microseconds=1), "PT0.000001S"),
    ],
)
def test_timedelta_writes_iso_duration(value, written):
    assert Venue(length=value).to_dict()["length"] == written


def test_bytes_writes_base64():
    assert Venue(blob=b"\x00\xffhi").to_dict()["blob"] == "AP9oaQ=="


def test_items_write_their_json_form_and_the_dict_dumps():
    venue = Venue(
        chunks=[b"\x00\xffhi"],
        gaps={"lunch": timedelta(hours=1)},
        refs={uuid.UUID(ID_TEXT)},
        opening=Opening(starts=time(9)),
    )
    data = venue.to_dict()

    assert (data["chunks"], data["gaps"], data["refs"], data["opening"]) == (
        ["AP9oaQ=="],
        {"lunch": "PT1H"},
        [ID_TEXT],
        {"starts": "09:00:00"},
    )
    json.dumps(data)


def test_time_with_an_offset_in_seconds_writes_text_the_constructor_refuses():
    venue = Venue(opens=time(10, tzinfo=timezone(timedelta(seconds=30))))
    data = venue.to_dict()

    assert data["opens"] == "10:00:00+00:00:30"
    with pytest.raises(ValidationError) as exc:
        Venue(**data)
    assert list(exc.value.messages) == ["opens"]
