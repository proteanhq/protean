from unittest.mock import patch

import pytest

from protean import current_domain
from protean.core.projection import BaseProjection
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String
from protean.utils.eventing import Message, MessageHeaders, Metadata
from protean.utils.projection_rebuilder import (
    RebuildResult,
    _global_position,
    _replay_projector,
    _truncate_projection,
)

from .elements import (
    Balances,
    CachedSummary,
    Registered,
    Transacted,
    Transaction,
    TransactionProjector,
    User,
    UserDirectory,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered, part_of=User)
    test_domain.register(Transaction)
    test_domain.register(Transacted, part_of=Transaction)
    test_domain.register(Balances)
    test_domain.register(
        TransactionProjector,
        projector_for=Balances,
        aggregates=[Transaction, User],
    )
    test_domain.init(traverse=False)


class TestProjectionWithoutProjectors:
    @pytest.fixture(autouse=True)
    def register_orphan(self, test_domain):
        """Register a projection with no projector targeting it."""
        test_domain.register(UserDirectory)
        test_domain.init(traverse=False)

    def test_rebuild_returns_error(self, test_domain):
        result = test_domain.rebuild_projection(UserDirectory)

        assert not result.success
        assert len(result.errors) == 1
        assert "No projectors found" in result.errors[0]

    def test_rebuild_leaves_existing_data_in_place(self, test_domain):
        repo = current_domain.repository_for(UserDirectory)
        repo.add(UserDirectory(user_id="u-1", email="kept@example.com", name="Kept"))

        test_domain.rebuild_projection(UserDirectory)

        assert repo.get("u-1").email == "kept@example.com"


class TestReplayOrder:
    def test_events_dispatch_in_store_order_across_categories(self, test_domain):
        """Events dispatch in store order when the categories are listed in the opposite order.

        ``Registered`` is stored first and creates the row with the user's
        name. Replayed after ``Transacted``, it would fail on the row
        ``Transacted`` had already created, and the name would stay empty.
        """
        user = User.register(email="order@example.com", name="Order")
        current_domain.repository_for(User).add(user)
        txn = Transaction.transact(user_id=user.id, amount=200.0)
        current_domain.repository_for(Transaction).add(txn)
        _truncate_projection(test_domain, Balances, [TransactionProjector])

        categories = [Transaction.meta_.stream_category, User.meta_.stream_category]
        dispatched, skipped = _replay_projector(
            test_domain, TransactionProjector, categories, 500
        )

        assert (dispatched, skipped) == (2, 0)
        balance = current_domain.repository_for(Balances).get(user.id)
        assert (balance.name, balance.balance) == ("Order", 200.0)

    @pytest.mark.parametrize(
        "message",
        [
            Message(data={}),
            Message(data={}, metadata=Metadata(headers=MessageHeaders())),
        ],
        ids=["no-metadata", "no-event-store-metadata"],
    )
    def test_message_without_a_store_position_sorts_as_position_zero(self, message):
        assert _global_position(message) == 0


class TestLargeEventCount:
    def test_many_events_processed_correctly(self, test_domain):
        user = User.register(email="batch@example.com", name="Batch")
        current_domain.repository_for(User).add(user)

        for _i in range(25):
            txn = Transaction.transact(user_id=user.id, amount=1.0)
            current_domain.repository_for(Transaction).add(txn)

        result = test_domain.rebuild_projection(Balances)

        assert result.success
        # One Registered event plus 25 Transacted events.
        assert result.events_dispatched == 26

        balance = current_domain.repository_for(Balances).get(user.id)
        assert balance is not None
        assert balance.balance == 25.0

    def test_paged_rebuild_matches_single_page_rebuild(self, test_domain):
        user = User.register(email="pager@example.com", name="Pager")
        current_domain.repository_for(User).add(user)

        count = 25
        for _i in range(count):
            txn = Transaction.transact(user_id=user.id, amount=1.0)
            current_domain.repository_for(Transaction).add(txn)

        # One page holds every event.
        test_domain.rebuild_projection(Balances, batch_size=1_000)
        single_page = current_domain.repository_for(Balances).get(user.id).balance

        # A small page forces read_all across many page boundaries. The assert
        # keeps `count` above the page size, so the rebuild never fits in one page.
        paged_batch = 4
        assert count > paged_batch
        result = test_domain.rebuild_projection(Balances, batch_size=paged_batch)
        paged = current_domain.repository_for(Balances).get(user.id).balance

        assert result.success
        # One Registered event plus `count` Transacted events, each dispatched once.
        # If paging dropped or double-counted an event at a page boundary, the
        # balance would differ from the single-page result.
        assert result.events_dispatched == count + 1
        assert paged == single_page == float(count)


class OtherCachedSummary(BaseProjection):
    user_id: Identifier(identifier=True)
    name: String()


class TestCacheBackedProjectionTruncation:
    def test_truncate_removes_every_entry_of_a_cache_backed_projection(
        self, test_domain
    ):
        test_domain.register(CachedSummary, cache="default")
        test_domain.register(OtherCachedSummary, cache="default")
        test_domain.init(traverse=False)
        cache = test_domain.cache_for(CachedSummary)
        cache.add(CachedSummary(user_id="1", name="Ada"))
        cache.add(CachedSummary(user_id="2", name="Grace"))
        other_cache = test_domain.cache_for(OtherCachedSummary)
        assert other_cache is cache
        other = OtherCachedSummary(user_id="3", name="Linus")
        cache.add(other)
        assert cache.count(cache.pattern_for(CachedSummary)) == 2

        _truncate_projection(test_domain, CachedSummary, [])

        assert cache.count(cache.pattern_for(CachedSummary)) == 0
        assert cache.get(cache.key_for(OtherCachedSummary, "3")) == other

    def test_truncate_deletes_rows_when_database_backed(self, test_domain):
        user = User.register(email="truncate@example.com", name="Truncate")
        current_domain.repository_for(User).add(user)
        repo = current_domain.repository_for(Balances)
        assert repo._dao.query.all().total == 1

        _truncate_projection(test_domain, Balances, [TransactionProjector])

        assert repo._dao.query.all().total == 0


class TestHandlerExceptionSkipsEvent:
    def test_generic_exception_is_caught_and_skipped(self, test_domain):
        user = User.register(email="fail@example.com", name="Fail")
        current_domain.repository_for(User).add(user)

        with patch.object(
            TransactionProjector,
            "_handle",
            side_effect=RuntimeError("Handler failure"),
        ):
            dispatched, skipped = _replay_projector(
                test_domain,
                TransactionProjector,
                list(TransactionProjector.meta_.stream_categories),
                500,
            )

        assert dispatched == 0
        assert skipped >= 1


class TestConfigurationErrorSkipsEvent:
    def test_unresolvable_event_skipped(self, test_domain):
        """A ConfigurationError from to_domain_object() is caught and skipped."""
        user = User.register(email="unresolvable@example.com", name="Unresolvable")
        current_domain.repository_for(User).add(user)

        with patch.object(
            TransactionProjector,
            "_handle",
            side_effect=ConfigurationError("Unknown event type"),
        ):
            result = test_domain.rebuild_projection(Balances)

        # A skipped event adds no entry to the errors list.
        assert result.success
        assert result.events_skipped >= 1
        assert result.events_dispatched == 0


class TestRebuildResultDataclass:
    def test_success_when_no_errors(self):
        result = RebuildResult(projection_name="Test")
        assert result.success is True

    def test_failure_when_errors_present(self):
        result = RebuildResult(projection_name="Test", errors=["Something went wrong"])
        assert result.success is False

    def test_default_values(self):
        result = RebuildResult(projection_name="Test")
        assert result.projectors_processed == 0
        assert result.categories_processed == 0
        assert result.events_dispatched == 0
        assert result.events_skipped == 0
        assert result.errors == []
