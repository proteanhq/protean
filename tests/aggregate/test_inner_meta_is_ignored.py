"""An inner ``class Meta`` on an aggregate or entity raises ``ConfigurationError``.

Configuration goes through class keywords. A class with an inner ``Meta``
raises at class creation, so a setting in it never goes unread.
"""

import pytest

from protean import Aggregate, Entity
from protean.exceptions import ConfigurationError
from protean.fields import field


class LedgerWithOptions(
    Aggregate, stream_category="custom_ledgers", database="secondary"
):
    name: str | None = None


class Ledger(Aggregate):
    entries: list["Entry"] = field(default_factory=list)


class Entry(Entity, part_of=Ledger, limit=10):
    memo: str | None = None


def test_inner_meta_on_an_aggregate_raises(test_domain):
    with pytest.raises(ConfigurationError, match="class keywords"):

        class Ledger(Aggregate):
            name: str | None = None

            class Meta:
                stream_category = "custom_ledgers"


def test_class_keywords_configure_an_aggregate(test_domain):
    test_domain.register(LedgerWithOptions)

    assert LedgerWithOptions.meta_.stream_category == "test::custom_ledgers"
    assert LedgerWithOptions.meta_.database == "secondary"


def test_inner_meta_on_an_entity_raises(test_domain):
    test_domain.register(Ledger)

    with pytest.raises(ConfigurationError, match="class keywords"):

        class Entry(Entity, part_of=Ledger):
            memo: str | None = None

            class Meta:
                limit = 50


def test_class_keywords_configure_an_entity(test_domain):
    test_domain.register(Ledger)
    test_domain.register(Entry)

    test_domain.init(traverse=False)

    assert Entry.meta_.limit == 10
