"""An inner ``class Meta`` on an aggregate or entity raises ``ConfigurationError``.

Configuration goes through class keywords or decorator (or ``register``)
options. A decorated class with an inner ``Meta`` raises, so a setting in it
never goes unread.
"""

import pytest

from protean.exceptions import ConfigurationError
from protean.fields import HasMany, String


def test_inner_meta_on_a_decorated_aggregate_raises(test_domain):
    with pytest.raises(ConfigurationError, match="class keywords"):

        @test_domain.aggregate
        class Ledger:
            name = String()

            class Meta:
                schema_name = "custom_ledgers"


def test_decorator_options_configure_an_aggregate(test_domain):
    @test_domain.aggregate(schema_name="custom_ledgers", database="secondary")
    class Ledger:
        name = String()

    assert Ledger.meta_.schema_name == "custom_ledgers"
    assert Ledger.meta_.database == "secondary"


def test_inner_meta_on_a_decorated_entity_raises(test_domain):
    @test_domain.aggregate
    class Ledger:
        entries = HasMany("Entry")

    with pytest.raises(ConfigurationError, match="class keywords"):

        @test_domain.entity(part_of=Ledger)
        class Entry:
            memo = String()

            class Meta:
                schema_name = "custom_entries"


def test_decorator_options_configure_an_entity(test_domain):
    @test_domain.aggregate
    class Ledger:
        entries = HasMany("Entry")

    @test_domain.entity(part_of=Ledger, schema_name="custom_entries")
    class Entry:
        memo = String()

    test_domain.init(traverse=False)

    assert Entry.meta_.schema_name == "custom_entries"
