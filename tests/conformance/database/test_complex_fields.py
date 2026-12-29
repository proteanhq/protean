import decimal
from datetime import date
from typing import Any

import pytest

from protean import Aggregate
from protean.fields import field
from protean.port.database import DatabaseCapabilities


class TaggedItem(Aggregate):
    name: str = field(max_length=100)
    tags: list[str] = field(default_factory=list)


class MetadataHolder(Aggregate):
    name: str = field(max_length=100)
    metadata_field: dict[str, Any] | list[Any] = field(default_factory=dict)


class Config(Aggregate):
    name: str = field(max_length=100)
    tags: list[str] = field(default_factory=list)
    metadata_field: dict[str, Any] | list[Any] = field(default_factory=dict)


class Money(Aggregate):
    label: str = field(max_length=100)
    amount: decimal.Decimal | None = field(precision=19, scale=4, default=None)


class Campaign(Aggregate):
    label: str = field(max_length=100)
    starts_on: date | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(TaggedItem)
    test_domain.register(MetadataHolder)
    test_domain.register(Config)
    test_domain.register(Money)
    test_domain.register(Campaign)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestListFieldPersistence:
    def test_persist_with_populated_list(self, test_domain):
        item = TaggedItem(
            name="app-config",
            tags=["web", "production", "v2"],
        )
        test_domain.repository_for(TaggedItem).add(item)

        retrieved = test_domain.repository_for(TaggedItem).get(item.id)
        assert retrieved.name == "app-config"
        assert retrieved.tags == ["web", "production", "v2"]

    def test_persist_single_item_list(self, test_domain):
        item = TaggedItem(name="single-config", tags=["only"])
        test_domain.repository_for(TaggedItem).add(item)

        retrieved = test_domain.repository_for(TaggedItem).get(item.id)
        assert retrieved.tags == ["only"]
        assert len(retrieved.tags) == 1

    def test_list_preserves_order(self, test_domain):
        item = TaggedItem(
            name="ordered",
            tags=["z", "a", "m", "b"],
        )
        test_domain.repository_for(TaggedItem).add(item)

        retrieved = test_domain.repository_for(TaggedItem).get(item.id)
        assert retrieved.tags == ["z", "a", "m", "b"]


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestDictFieldPersistence:
    def test_persist_with_populated_dict(self, test_domain):
        holder = MetadataHolder(
            name="dict-config",
            metadata_field={"env": "production", "version": "2.0"},
        )
        test_domain.repository_for(MetadataHolder).add(holder)

        retrieved = test_domain.repository_for(MetadataHolder).get(holder.id)
        assert retrieved.metadata_field == {"env": "production", "version": "2.0"}

    def test_persist_with_nested_dict(self, test_domain):
        holder = MetadataHolder(
            name="nested-config",
            metadata_field={
                "database": {"host": "localhost", "port": 5432},
                "cache": {"ttl": 300},
            },
        )
        test_domain.repository_for(MetadataHolder).add(holder)

        retrieved = test_domain.repository_for(MetadataHolder).get(holder.id)
        assert retrieved.metadata_field["database"]["host"] == "localhost"
        assert retrieved.metadata_field["database"]["port"] == 5432
        assert retrieved.metadata_field["cache"]["ttl"] == 300

    def test_persist_dict_with_list_values(self, test_domain):
        holder = MetadataHolder(
            name="list-values",
            metadata_field={"tags": ["a", "b"], "scores": [1, 2, 3]},
        )
        test_domain.repository_for(MetadataHolder).add(holder)

        retrieved = test_domain.repository_for(MetadataHolder).get(holder.id)
        assert retrieved.metadata_field["tags"] == ["a", "b"]
        assert retrieved.metadata_field["scores"] == [1, 2, 3]

    def test_persist_nested_json_content_loads_back_equal(self, test_domain):
        content = {
            "price": 9.5,
            "stock": 3,
            "active": True,
            "note": None,
            "sizes": [{"label": "S", "widths": [1.5, 2.5]}, {"label": "M"}],
            "nested": {"deeper": [None, "", "x"]},
        }
        holder = MetadataHolder(name="json-content", metadata_field=content)
        test_domain.repository_for(MetadataHolder).add(holder)

        retrieved = test_domain.repository_for(MetadataHolder).get(holder.id)
        assert retrieved.metadata_field == content


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestComplexFieldUpdate:
    def test_update_list_field(self, test_domain):
        item = TaggedItem(name="update-list", tags=["alpha"])
        test_domain.repository_for(TaggedItem).add(item)

        retrieved = test_domain.repository_for(TaggedItem).get(item.id)
        retrieved.tags = ["alpha", "beta", "gamma"]
        test_domain.repository_for(TaggedItem).add(retrieved)

        updated = test_domain.repository_for(TaggedItem).get(item.id)
        assert updated.tags == ["alpha", "beta", "gamma"]

    def test_update_dict_field(self, test_domain):
        holder = MetadataHolder(
            name="update-dict",
            metadata_field={"key": "old_value"},
        )
        test_domain.repository_for(MetadataHolder).add(holder)

        retrieved = test_domain.repository_for(MetadataHolder).get(holder.id)
        retrieved.metadata_field = {"key": "new_value", "added_key": "extra"}
        test_domain.repository_for(MetadataHolder).add(retrieved)

        updated = test_domain.repository_for(MetadataHolder).get(holder.id)
        assert updated.metadata_field == {"key": "new_value", "added_key": "extra"}

    def test_update_list_and_dict_together(self, test_domain):
        config = Config(
            name="update-both",
            tags=["old"],
            metadata_field={"old_key": "old_value"},
        )
        test_domain.repository_for(Config).add(config)

        retrieved = test_domain.repository_for(Config).get(config.id)
        retrieved.tags = ["new"]
        retrieved.metadata_field = {"new_key": "new_value"}
        test_domain.repository_for(Config).add(retrieved)

        updated = test_domain.repository_for(Config).get(config.id)
        assert updated.tags == ["new"]
        assert updated.metadata_field == {"new_key": "new_value"}


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestDecimalFieldPersistence:
    def test_persist_and_retrieve_decimal(self, test_domain):
        money = Money(label="invoice", amount="10.2500")
        test_domain.repository_for(Money).add(money)

        retrieved = test_domain.repository_for(Money).get(money.id)
        assert isinstance(retrieved.amount, decimal.Decimal)
        assert retrieved.amount == decimal.Decimal("10.2500")

    def test_decimal_is_exact_not_float(self, test_domain):
        # 0.10 has no exact binary float value, so a Float-backed field would
        # drift here and a Decimal-backed one must not.
        money = Money(label="precise", amount="0.10")
        test_domain.repository_for(Money).add(money)

        retrieved = test_domain.repository_for(Money).get(money.id)
        assert retrieved.amount + decimal.Decimal("0.20") == decimal.Decimal("0.30")

    def test_every_digit_after_the_point_loads_back(self, test_domain):
        money = Money(label="four-digits", amount="10.1234")
        test_domain.repository_for(Money).add(money)

        retrieved = test_domain.repository_for(Money).get(money.id)
        assert retrieved.amount == decimal.Decimal("10.1234")

    def test_update_decimal(self, test_domain):
        repo = test_domain.repository_for(Money)
        money = Money(label="update", amount="5.0000")
        repo.add(money)

        retrieved = repo.get(money.id)
        retrieved.amount = decimal.Decimal("7.2500")
        repo.add(retrieved)

        assert repo.get(money.id).amount == decimal.Decimal("7.2500")


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestDateFieldPersistence:
    def test_persist_and_retrieve_date(self, test_domain):
        campaign = Campaign(label="summer", starts_on=date(2024, 6, 1))
        test_domain.repository_for(Campaign).add(campaign)

        retrieved = test_domain.repository_for(Campaign).get(campaign.id)
        assert retrieved.starts_on == date(2024, 6, 1)

    def test_update_date(self, test_domain):
        repo = test_domain.repository_for(Campaign)
        campaign = Campaign(label="update", starts_on=date(2024, 6, 1))
        repo.add(campaign)

        retrieved = repo.get(campaign.id)
        retrieved.starts_on = date(2024, 7, 15)
        repo.add(retrieved)

        assert repo.get(campaign.id).starts_on == date(2024, 7, 15)
