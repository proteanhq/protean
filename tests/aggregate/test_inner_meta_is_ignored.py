"""An inner ``class Meta`` on an aggregate or entity raises ``ConfigurationError``.

Configuration goes through class keywords or decorator (or ``register``)
options. A decorated class with an inner ``Meta`` raises, so a setting in it
never goes unread.
"""

import pytest

from protean import Aggregate, Entity
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, String


def test_inner_meta_on_a_decorated_aggregate_raises(test_domain):
    with pytest.raises(ConfigurationError, match="class keywords"):

        class Ledger(Aggregate):
            name = String()

            class Meta:
                stream_category = "custom_ledgers"

        test_domain.register(Ledger)


def test_decorator_options_configure_an_aggregate(test_domain):
    class Ledger(Aggregate, stream_category="custom_ledgers", database="secondary"):
        name = String()

    test_domain.register(Ledger)

    assert Ledger.meta_.stream_category == "test::custom_ledgers"
    assert Ledger.meta_.database == "secondary"


def test_inner_meta_on_a_decorated_entity_raises(test_domain):
    class Ledger(Aggregate):
        entries = HasMany("Entry")

    test_domain.register(Ledger)

    with pytest.raises(ConfigurationError, match="class keywords"):

        class Entry(Entity, part_of=Ledger):
            memo = String()

            class Meta:
                limit = 50

        test_domain.register(Entry)


def test_decorator_options_configure_an_entity(test_domain):
    class Ledger(Aggregate):
        entries = HasMany("Entry")

    test_domain.register(Ledger)

    class Entry(Entity, part_of=Ledger, limit=10):
        memo = String()

    test_domain.register(Entry)

    test_domain.init(traverse=False)

    assert Entry.meta_.limit == 10
