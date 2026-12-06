"""The ``wildcard`` sub-field maps the same on every supported elasticsearch-py version.

These tests build mappings in memory and need no Elasticsearch server.
"""

from elasticsearch import dsl as elasticsearch_dsl

from protean.adapters.database.elasticsearch import (
    _es_field_mapping_for,
    _wildcard_field_class,
)
from protean.core.aggregate import BaseAggregate
from protean.fields import String
from protean.utils.reflection import attributes


class Note(BaseAggregate):
    body = String(max_length=None)


def test_an_unbounded_string_maps_to_text_with_a_wildcard_subfield():
    mapping = _es_field_mapping_for(attributes(Note)["body"])

    assert mapping.to_dict() == {
        "type": "text",
        "fields": {"keyword": {"type": "wildcard"}},
    }


def test_the_fallback_class_maps_to_wildcard_without_the_library_class(monkeypatch):
    monkeypatch.delattr(elasticsearch_dsl, "Wildcard", raising=False)

    field_cls = _wildcard_field_class.__wrapped__()

    assert field_cls().to_dict() == {"type": "wildcard"}
