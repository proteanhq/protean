import json
from datetime import UTC, date, datetime

import pytest

from tests.serialization.strategies import (
    Inventory,
    Scalars,
    StockLevels,
    assert_entity_roundtrip,
    assert_value_object_roundtrip,
)

pytestmark = pytest.mark.no_test_domain


class TestAllDefaultValueObject:
    """An all-default value object is falsy and still serializes its fields (#1078).

    The main regression test for this bug is ``tests/value_object/test_all_default_roundtrip.py``.
    These tests repeat it through the shared round-trip helpers. The serialization suite
    then covers all three serialization regressions on its own.
    """

    def test_all_default_vo_serializes_its_fields(self):
        levels = StockLevels()
        # The bug hit only a falsy value object, which serialized as ``None``.
        assert bool(levels) is False
        assert levels.to_dict() == {"on_hand": 0, "reserved": 0}

    def test_all_default_vo_roundtrips(self):
        assert_value_object_roundtrip(StockLevels())

    def test_embedded_all_default_vo_is_present_and_roundtrips(self):
        item = Inventory(sku="SKU-1", levels=StockLevels())
        assert item.to_dict()["levels"] == {"on_hand": 0, "reserved": 0}
        assert_entity_roundtrip(item)


class TestDateTimeIsoFormat:
    """``DateTime`` serializes as ISO 8601 with the ``T`` separator, where ``str()`` gave a space (#1039)."""

    def test_naive_datetime_uses_iso_separator(self):
        dt = datetime(2020, 1, 2, 3, 4, 5, 123456)
        serialized = Scalars(a_datetime=dt).to_dict()["a_datetime"]
        assert serialized == "2020-01-02T03:04:05.123456+00:00"
        assert "T" in serialized and " " not in serialized

    def test_aware_datetime_roundtrips(self):
        dt = datetime(2020, 1, 2, 3, 4, 5, tzinfo=UTC)
        assert_value_object_roundtrip(Scalars(a_datetime=dt))


class TestDateJsonSerializable:
    """``Date`` serializes to an ISO string that ``json.dumps`` accepts (#1046).

    The bug made ``to_dict()`` return a raw ``datetime.date``, which ``json.dumps`` rejects.
    """

    def test_date_is_json_serializable(self):
        serialized = Scalars(a_date=date(2021, 5, 6)).to_dict()
        assert serialized["a_date"] == "2021-05-06"
        assert json.loads(json.dumps(serialized))["a_date"] == "2021-05-06"

    def test_date_roundtrips(self):
        assert_value_object_roundtrip(Scalars(a_date=date(2021, 5, 6)))
