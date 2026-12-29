"""Run only on providers that declare ``NATIVE_JSON``, such as PostgreSQL.

Memory and SQLite store JSON as serialized text.
"""

from typing import Any

import pytest

from protean import Aggregate
from protean.fields import field
from protean.port.database import DatabaseCapabilities


class JsonDocument(Aggregate):
    name: str = field(max_length=100)
    data: dict[str, Any] | list[Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(JsonDocument)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.NATIVE_JSON)
class TestNativeJsonStorage:
    def test_persist_flat_json(self, test_domain):
        doc = JsonDocument(
            name="flat",
            data={"key": "value", "count": 42, "active": True},
        )
        test_domain.repository_for(JsonDocument).add(doc)

        retrieved = test_domain.repository_for(JsonDocument).get(doc.id)
        assert retrieved.data == {"key": "value", "count": 42, "active": True}

    def test_persist_nested_json(self, test_domain):
        nested_data = {
            "level1": {
                "level2": {"level3": "deep_value"},
                "sibling": [1, 2, 3],
            },
            "top_list": [{"a": 1}, {"b": 2}],
        }
        doc = JsonDocument(name="nested", data=nested_data)
        test_domain.repository_for(JsonDocument).add(doc)

        retrieved = test_domain.repository_for(JsonDocument).get(doc.id)
        assert retrieved.data == nested_data
        assert retrieved.data["level1"]["level2"]["level3"] == "deep_value"
        assert retrieved.data["level1"]["sibling"] == [1, 2, 3]
        assert retrieved.data["top_list"][0] == {"a": 1}

    def test_persist_json_with_empty_dict(self, test_domain):
        doc = JsonDocument(name="empty", data={})
        test_domain.repository_for(JsonDocument).add(doc)

        retrieved = test_domain.repository_for(JsonDocument).get(doc.id)
        assert retrieved.data == {}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.NATIVE_JSON)
class TestNativeJsonNulls:
    def test_persist_default_json_field(self, test_domain):
        doc = JsonDocument(name="default-data")
        test_domain.repository_for(JsonDocument).add(doc)

        retrieved = test_domain.repository_for(JsonDocument).get(doc.id)
        assert retrieved.data == {}

    def test_persist_json_with_null_values(self, test_domain):
        doc = JsonDocument(
            name="null-values",
            data={"present": "yes", "absent": None},
        )
        test_domain.repository_for(JsonDocument).add(doc)

        retrieved = test_domain.repository_for(JsonDocument).get(doc.id)
        assert retrieved.data["present"] == "yes"
        assert retrieved.data["absent"] is None
