"""A projection's unique or stored identifier ``str`` needs a ``max_length``.

An ``auto()`` identifier annotated ``str`` on the ``uuid`` strategy needs none.
"""

import pytest

from protean import Index, Projection, ValueObject
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import auto, field


class TestDatabaseProjection:
    def test_an_identifier_str_raises(self, test_domain):
        class Balance(Projection):
            account: str = field(identifier=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Balance)

        assert "Projection `Balance` declares `account` as an identifier" in str(
            exc.value
        )

    def test_an_identifier_str_with_a_max_length_passes(self, test_domain):
        class Balance(Projection):
            account: str = field(identifier=True, max_length=20)

        test_domain.register(Balance)
        test_domain.init(traverse=False)

        assert Balance(account="ACC-1").account == "ACC-1"

    def test_the_added_id_raises_on_the_function_strategy(self, test_domain):
        class Balance(Projection):
            total: int = 0

        test_domain.config["identity_strategy"] = "function"
        test_domain._identity_function = lambda: "FN-1"
        test_domain.register(Balance)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = exc.value.args[0]["element"]
        assert "Projection `Balance` gets the added `id`" in message
        assert (
            "id: str = field(identifier=True, max_length=N, default_factory=...)"
            in message
        )

    def test_a_strategy_changed_after_registration_raises_at_init(self, test_domain):
        class Balance(Projection):
            account: str = auto(identifier=True)

        test_domain.register(Balance)
        test_domain.config["identity_strategy"] = "function"
        test_domain._identity_function = lambda: "FN-1"

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Projection `Balance` declares `account` as an identifier" in str(
            exc.value
        )

    def test_a_long_id_and_an_invalid_value_object_raise_together(self, test_domain):
        class Address(ValueObject):
            city: str = field(max_length=5)

        class Balance(Projection):
            address: Address | None = None

        test_domain.register(Address)
        test_domain.register(Balance)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Balance(id="a" * 37, address="Hyderabad")

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"],
            "address": ["Input should be an instance of Address"],
        }

    def test_a_long_id_and_an_invalid_field_raise_together(self, test_domain):
        class Balance(Projection):
            total: int = 0

        test_domain.register(Balance)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Balance(id="a" * 37, total="many")

        assert exc.value.messages["id"] == ["String should have at most 36 characters"]
        assert set(exc.value.messages) == {"id", "total"}

    def test_a_rebuild_reports_only_the_invalid_field(self, test_domain):
        class Balance(Projection):
            total: int = 0

        test_domain.register(Balance)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Balance.from_dict({"id": "a" * 40, "total": "many"}, rebuild=True)

        assert set(exc.value.messages) == {"total"}

    def test_a_subclass_of_an_abstract_projection_needs_the_max_length(
        self, test_domain
    ):
        class Balance(Projection, abstract=True):
            account: str = field(identifier=True)

        class DailyBalance(Balance):
            pass

        class MonthlyBalance(Balance):
            account: str = field(identifier=True, max_length=20)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(DailyBalance)
        test_domain.register(MonthlyBalance)
        test_domain.init(traverse=False)

        assert "Projection `DailyBalance` declares `account` as an identifier" in str(
            exc.value
        )
        assert MonthlyBalance(account="ACC-1").account == "ACC-1"

    def test_a_37_character_added_id_raises(self, test_domain):
        class Balance(Projection):
            total: int = 0

        test_domain.register(Balance)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Balance(id="a" * 37)

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }


class TestCacheProjection:
    def test_an_identifier_str_passes(self, test_domain):
        class Session(Projection, cache="default"):
            token: str = field(identifier=True)

        test_domain.register(Session)
        test_domain.init(traverse=False)

        assert Session(token="t" * 64).token == "t" * 64

    def test_a_37_character_added_id_raises(self, test_domain):
        class Session(Projection, cache="default"):
            total: int = 0

        test_domain.register(Session)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Session(id="a" * 37)

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_a_37_character_identifier_field_value_raises(self, test_domain):
        class Session(Projection, cache="default"):
            token: str = auto(identifier=True)

        test_domain.register(Session)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Session(token="t" * 37)

        assert exc.value.messages == {
            "token": ["String should have at most 36 characters"]
        }

    def test_a_cached_longer_id_still_loads(self, test_domain):
        class Session(Projection, cache="default"):
            total: int = 0

        test_domain.register(Session)
        test_domain.init(traverse=False)
        cache = test_domain.cache_for(Session)
        cache.add(Session.from_dict({"id": "a" * 40, "total": 3}, rebuild=True))

        loaded = cache.get(cache.key_for(Session, "a" * 40))

        assert loaded.id == "a" * 40
        assert loaded.total == 3

    def test_an_identifier_str_in_an_index_raises_at_init(self, test_domain):
        class Session(Projection, cache="default", indexes=[Index("token")]):
            token: str = field(identifier=True)

        test_domain.register(Session)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert (
            "Index `Index('token')` on Projection `Session` names `token`, a `str` "
            "with no `max_length`" in str(exc.value)
        )

    def test_an_indexed_auto_identifier_raises_on_the_function_strategy(
        self, test_domain
    ):
        class Session(Projection, cache="default", indexes=[Index("token")]):
            token: str = auto(identifier=True)

        test_domain.config["identity_strategy"] = "function"
        test_domain._identity_function = lambda: "FN-1"
        test_domain.register(Session)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Index `Index('token')` on Projection `Session` names `token`" in message
        assert "`auto(max_length=...)`" in message

    def test_a_unique_str_raises(self, test_domain):
        class Session(Projection, cache="default"):
            token: str = field(identifier=True)
            email: str = field(unique=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Session)

        assert "Projection `Session` declares `email` as unique" in str(exc.value)

    def test_an_identifier_str_that_sets_unique_raises(self, test_domain):
        class Session(Projection, cache="default"):
            token: str = field(identifier=True, unique=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Session)

        message = str(exc.value)
        assert "Projection `Session` declares `token` as unique" in message
        assert (
            "`token: str = field(identifier=True, unique=True, max_length=...)`"
            in message
        )

    def test_a_unique_auto_identifier_passes_on_the_uuid_strategy(self, test_domain):
        class Session(Projection, cache="default"):
            token: str = auto(identifier=True, unique=True)

        test_domain.register(Session)
        test_domain.init(traverse=False)

        assert len(Session().token) == 36

    def test_the_added_id_passes_on_the_function_strategy(self, test_domain):
        class Session(Projection, cache="default"):
            total: int = 0

        test_domain.config["identity_strategy"] = "function"
        test_domain._identity_function = lambda: "FN-1"
        test_domain.register(Session)

        test_domain.init(traverse=False)
