"""The ``wildcard`` sub-field maps the same on every supported elasticsearch-py version.

These tests build mappings in memory and need no Elasticsearch server.
"""

import datetime
import uuid
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any

import pytest
from elasticsearch import dsl as elasticsearch_dsl

from protean import Aggregate, ValueObject
from protean.adapters.database.elasticsearch import (
    _es_field_mapping_for,
    _holds_text_items,
    _wildcard_field_class,
)
from protean.fields import field
from protean.utils.reflection import attributes

TEXT_WITH_WILDCARD = {"type": "text", "fields": {"keyword": {"type": "wildcard"}}}


type Day = Annotated[str, field(choices=["2026-01-01", "alpha"])]
type Size = Annotated[int, field(choices=[1, 2])]


class Note(Aggregate):
    body: str | None = field(max_length=None, default=None)


class Level(Enum):
    LOW = "low"
    HIGH = "high"


class Rank(Enum):
    FIRST = 1
    SECOND = 2


class Labels(ValueObject):
    names: list[str] | None = None


class Catalog(Aggregate):
    tags: list[str] | None = None
    marks: set[str] | None = None
    refs: list[uuid.UUID] | None = None
    levels: list[Level] | None = None
    names: list[str] = field(default_factory=list)
    days: list[Day] = field(default_factory=list)
    labels: Labels | None = None
    counts: list[int] | None = None
    anything: list[Any] = field(default_factory=list)
    prices: list[Decimal] | None = None
    ranks: list[Rank] | None = None
    numbers: set[int] | None = None
    dates: list[datetime.date] | None = None
    times: list[datetime.time] | None = None
    blobs: list[bytes] | None = None
    flags: list[bool] | None = None
    ratios: list[float] | None = None
    sizes: list[Size] = field(default_factory=list)
    notes: dict[str, str] | None = None


def test_an_unbounded_string_maps_to_text_with_a_wildcard_subfield():
    mapping = _es_field_mapping_for(attributes(Note)["body"])

    assert mapping.to_dict() == TEXT_WITH_WILDCARD


@pytest.mark.parametrize(
    "name",
    ["tags", "marks", "refs", "levels", "names", "days", "labels_names"],
)
def test_a_list_or_set_of_text_items_maps_to_text_with_a_wildcard_subfield(name):
    field_obj = attributes(Catalog)[name]

    assert _es_field_mapping_for(field_obj).to_dict() == TEXT_WITH_WILDCARD
    assert _holds_text_items(field_obj) is True


@pytest.mark.parametrize(
    "name",
    [
        "counts",
        "anything",
        "prices",
        "ranks",
        "numbers",
        "dates",
        "times",
        "blobs",
        "flags",
        "ratios",
        "sizes",
        "notes",
    ],
)
def test_any_other_collection_keeps_the_dynamic_mapping(name):
    assert _es_field_mapping_for(attributes(Catalog)[name]) is None


def test_the_fallback_class_maps_to_wildcard_without_the_library_class(monkeypatch):
    monkeypatch.delattr(elasticsearch_dsl, "Wildcard", raising=False)

    field_cls = _wildcard_field_class.__wrapped__()

    assert field_cls().to_dict() == {"type": "wildcard"}
