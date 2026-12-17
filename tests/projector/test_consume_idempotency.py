"""Consume-side idempotency for projectors (ADR-0017).

Event delivery is at-least-once. A non-idempotent accumulating projector
(``total_reviews += 1``) double-applies a redelivered event. An
``idempotent=True`` projector records a (message_id, handler) marker in the same
UnitOfWork as its read-model write, so a redelivery is skipped.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from protean import Aggregate, Event, Projection, Projector
from protean.core.projector import on
from protean.domain import Domain
from protean.exceptions import ConfigurationError, ObjectNotFoundError
from protean.fields import Identifier, Integer, String
from protean.utils import fqn
from protean.utils.consume_idempotency import (
    ProcessedMessage,
    cleanup_processed_messages,
)
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
)
from protean.utils.globals import current_domain
from tests.shared import FrozenClock, provider_adapter


class Product(Aggregate):
    name = String()


class ReviewApproved(Event, part_of=Product):
    product_id = Identifier()


class ProductStats(Projection):
    product_id = Identifier(identifier=True)
    total_reviews = Integer(default=0)


def _count_review(event: ReviewApproved) -> None:
    repo = current_domain.repository_for(ProductStats)
    try:
        stats = repo.get(event.product_id)
    except ObjectNotFoundError:
        stats = ProductStats(product_id=event.product_id, total_reviews=0)
    stats.total_reviews += 1
    repo.add(stats)


class RatingProjector(Projector, projector_for=ProductStats, aggregates=[Product]):
    """Count the approved reviews of a product by adding one per event, which is not idempotent."""

    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved) -> None:
        _count_review(event)


class IdempotentRatingProjector(
    Projector, projector_for=ProductStats, aggregates=[Product], idempotent=True
):
    """Count the approved reviews of a product, and skip a redelivered event."""

    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved) -> None:
        _count_review(event)


def _review_message(product_id: str, seq: int = 0) -> Message:
    """Build an event Message whose ``headers.id`` stays the same across redeliveries.

    ``seq`` gives different events for the same product different message ids.
    """
    event = ReviewApproved(product_id=product_id)
    headers = MessageHeaders(
        id=f"test::product-{product_id}-{seq}",
        type=ReviewApproved.__type__,
        stream=f"test::product-{product_id}",
    )
    metadata = Metadata(
        headers=headers,
        envelope=MessageEnvelope.build(event.payload),
        domain=DomainMeta(
            fqn="tests.projector.test_consume_idempotency.ReviewApproved",
            kind="EVENT",
            stream_category="test::product",
            version=1,
        ),
    )
    return Message(data=event.payload, metadata=metadata)


def _create_tables(test_domain):
    """Create the read-model and marker tables after the test registers its elements.

    The ``db`` fixture creates tables at setup, before the registration.
    ``setup_database`` creates the marker table too.
    """
    test_domain.setup_database()


def _register(test_domain, projector: type[Projector]):
    test_domain.register(Product)
    test_domain.register(ReviewApproved)
    test_domain.register(ProductStats)
    test_domain.register(projector)
    test_domain.init(traverse=False)


def _assert_redelivery_skipped_after_cleanup_with_clock_ahead(test_domain):
    _register(test_domain, IdempotentRatingProjector)
    _create_tables(test_domain)
    test_domain.clock = FrozenClock(datetime.now(UTC) + timedelta(days=8))
    product_id = str(uuid4())
    message = _review_message(product_id)

    IdempotentRatingProjector._handle(message)
    assert cleanup_processed_messages(test_domain) == 0
    IdempotentRatingProjector._handle(message)

    stats = current_domain.repository_for(ProductStats).get(product_id)
    assert stats.total_reviews == 1


class TestConsumeIdempotency:
    def test_redelivery_double_applies_without_idempotency(self, test_domain):
        _register(test_domain, RatingProjector)
        product_id = str(uuid4())
        message = _review_message(product_id)

        RatingProjector._handle(message)
        RatingProjector._handle(message)

        stats = current_domain.repository_for(ProductStats).get(product_id)
        assert stats.total_reviews == 2

    def test_idempotent_projector_applies_once_on_redelivery(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        product_id = str(uuid4())
        message = _review_message(product_id)

        IdempotentRatingProjector._handle(message)
        IdempotentRatingProjector._handle(message)

        stats = current_domain.repository_for(ProductStats).get(product_id)
        assert stats.total_reviews == 1

    def test_distinct_messages_are_each_applied(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        product_id = str(uuid4())

        IdempotentRatingProjector._handle(_review_message(product_id, seq=0))
        # A new message id for the same product is a second review.
        IdempotentRatingProjector._handle(_review_message(product_id, seq=1))

        stats = current_domain.repository_for(ProductStats).get(product_id)
        assert stats.total_reviews == 2

    def test_marker_recorded_with_message_and_handler_key(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        product_id = str(uuid4())
        IdempotentRatingProjector._handle(_review_message(product_id))

        repo = current_domain._get_processed_message_repo("default")
        handler_id = fqn(IdempotentRatingProjector.on_review_approved)
        assert repo.is_processed(f"test::product-{product_id}-0", handler_id)
        # Deduplication is per handler, so another handler has not processed the message.
        assert not repo.is_processed(f"test::product-{product_id}-0", "other.Handler")

    def test_idempotency_is_off_by_default(self, test_domain):
        _register(test_domain, RatingProjector)
        assert current_domain.has_idempotent_consumers is False

    def test_no_dedup_context_when_event_lacks_a_message_id(self, test_domain):
        from protean.utils.consume_idempotency import resolve_dispatch_context

        _register(test_domain, IdempotentRatingProjector)
        projector = IdempotentRatingProjector()
        # A plain object stands in for an event with no ``_metadata``.
        context = resolve_dispatch_context(
            projector, IdempotentRatingProjector.on_review_approved, object()
        )
        assert context is None

    def test_degrades_gracefully_when_provider_has_no_marker_store(
        self, test_domain, monkeypatch
    ):
        from protean.domain import Domain

        # A cache-backed projection, or one on an unmanaged provider, has no
        # atomic idempotency marker. Its projector then skips deduplication
        # without an error. The skipped deduplication is a documented limit.
        _register(test_domain, IdempotentRatingProjector)
        monkeypatch.setattr(
            Domain,
            "_get_processed_message_repo",
            lambda self, provider: (_ for _ in ()).throw(KeyError(provider)),
        )
        product_id = str(uuid4())
        message = _review_message(product_id)

        IdempotentRatingProjector._handle(message)
        IdempotentRatingProjector._handle(message)

        stats = current_domain.repository_for(ProductStats).get(product_id)
        assert stats.total_reviews == 2

    def test_processed_message_repo_is_lazily_initialized(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        test_domain._infrastructure.processed_message_repos.clear()
        assert test_domain._get_processed_message_repo("default") is not None

    def test_initialization_failure_is_wrapped_in_configuration_error(
        self, test_domain, monkeypatch
    ):
        from protean.domain import infrastructure

        # The providers exist. The marker model does not exist yet.
        _register(test_domain, RatingProjector)

        def _boom(*_args, **_kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(infrastructure, "clone_class", _boom)
        with pytest.raises(ConfigurationError, match="consume-side idempotency"):
            test_domain._infrastructure.initialize_processed_messages()


class FlakyProjector(
    Projector,
    projector_for=ProductStats,
    aggregates=[Product],
    idempotent=True,
):
    """Writes the read model, then crashes before commit on its first delivery."""

    _failed = {"done": False}

    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved) -> None:
        repo = current_domain.repository_for(ProductStats)
        try:
            stats = repo.get(event.product_id)
        except ObjectNotFoundError:
            stats = ProductStats(product_id=event.product_id, total_reviews=0)
        stats.total_reviews += 1
        repo.add(stats)
        if not FlakyProjector._failed["done"]:
            FlakyProjector._failed["done"] = True
            raise RuntimeError("crash after write, before commit")


@pytest.mark.database
class TestConsumeIdempotencyRelational:
    """The atomic guarantee is only real on a transactional provider."""

    @pytest.fixture(autouse=True)
    def reset(self):
        FlakyProjector._failed["done"] = False

    def test_dedup_on_a_relational_provider(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        _create_tables(test_domain)
        product_id = str(uuid4())
        message = _review_message(product_id)

        IdempotentRatingProjector._handle(message)
        IdempotentRatingProjector._handle(message)

        stats = current_domain.repository_for(ProductStats).get(product_id)
        assert stats.total_reviews == 1

    def test_cleanup_prunes_old_markers_on_a_relational_provider(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        _create_tables(test_domain)
        repo = current_domain._get_processed_message_repo("default")
        _old_marker(repo, "old", hours_ago=200)
        repo.mark("recent", "h")

        assert repo.cleanup_old_markers(retention_hours=168, batch_size=5000) == 1
        assert not repo.is_processed("old", "h")
        assert repo.is_processed("recent", "h")

    def test_redelivery_after_cleanup_with_the_clock_ahead_on_a_relational_provider(
        self, test_domain
    ):
        _assert_redelivery_skipped_after_cleanup_with_clock_ahead(test_domain)

    @pytest.mark.sqlite
    def test_duplicate_marker_is_rejected_by_unique_index(self, test_domain):
        from protean.core.unit_of_work import UnitOfWork

        # The unique index on (message_id, handler) is the concurrency guarantee.
        # The ``--sqlite`` option only enables this test. The ``--db`` option sets
        # the active provider. The in-memory provider enforces no unique index,
        # so it would accept the duplicate insert.
        if type(provider_adapter(test_domain)).__name__ == "MemoryDatabase":
            pytest.skip("unique index is enforced only by relational providers")

        _register(test_domain, IdempotentRatingProjector)
        _create_tables(test_domain)
        repo = current_domain._get_processed_message_repo("default")

        with UnitOfWork():
            repo.mark("msg-1", "handler-A")

        with pytest.raises(Exception), UnitOfWork():
            repo.mark("msg-1", "handler-A")

        # A different pair still inserts.
        with UnitOfWork():
            repo.mark("msg-1", "handler-B")
        assert repo.is_processed("msg-1", "handler-B")

    def test_failed_delivery_rolls_back_marker_and_read_model(self, test_domain):
        test_domain.register(Product)
        test_domain.register(ReviewApproved)
        test_domain.register(ProductStats)
        test_domain.register(FlakyProjector)
        test_domain.init(traverse=False)
        _create_tables(test_domain)

        product_id = str(uuid4())
        message = _review_message(product_id)
        message_id = f"test::product-{product_id}-0"
        handler_id = fqn(FlakyProjector.on_review_approved)
        repo = current_domain._get_processed_message_repo("default")

        # The marker and the read-model write share one transaction. The crash
        # rolls back both. Only a successful delivery commits the marker.
        with pytest.raises(Exception):
            FlakyProjector._handle(message)
        assert not repo.is_processed(message_id, handler_id)

        FlakyProjector._handle(message)
        assert repo.is_processed(message_id, handler_id)

        # A leaked marker would give a review count of 0. A leaked write would
        # give a review count of 2.
        stats = current_domain.repository_for(ProductStats).get(product_id)
        assert stats.total_reviews == 1


def _old_marker(repo, message_id, handler="h", hours_ago=200):
    """Write a marker with a backdated processed_at."""
    repo._dao.save(
        ProcessedMessage(
            message_id=message_id,
            handler=handler,
            processed_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        )
    )


class TestMarkerCleanup:
    def test_cleanup_deletes_markers_older_than_retention(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        repo = current_domain._get_processed_message_repo("default")
        # 200 hours is past the 168-hour retention. ``mark()`` stamps the second
        # marker with the current time.
        _old_marker(repo, "old", hours_ago=200)
        repo.mark("recent", "h")

        deleted = repo.cleanup_old_markers(retention_hours=168, batch_size=5000)

        assert deleted == 1
        assert not repo.is_processed("old", "h")
        assert repo.is_processed("recent", "h")

    def test_cleanup_deletes_in_bounded_batches(self, test_domain, monkeypatch):
        _register(test_domain, IdempotentRatingProjector)
        repo = current_domain._get_processed_message_repo("default")
        for i in range(5):
            _old_marker(repo, f"m{i}", hours_ago=200)

        # The spy records each batched delete, because one unbatched DELETE
        # would also delete all 5 rows.
        calls: list[int] = []
        original = repo._dao.delete_top

        def _spy(criteria, limit):
            calls.append(limit)
            return original(criteria, limit)

        monkeypatch.setattr(repo._dao, "delete_top", _spy)

        assert repo.cleanup_old_markers(retention_hours=168, batch_size=2) == 5
        # Three passes delete 2, 2 and 1 rows. ``calls`` records the ``limit``
        # argument of each pass, which is always 2. Three calls mean three
        # bounded batches.
        assert calls == [2, 2, 2]

    def test_cleanup_helper_prunes_across_the_domain(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        repo = current_domain._get_processed_message_repo("default")
        _old_marker(repo, "old", hours_ago=200)
        repo.mark("recent", "h")

        assert cleanup_processed_messages(test_domain, retention_hours=168) == 1
        assert repo.is_processed("recent", "h")

    def test_cleanup_helper_uses_config_retention_default(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        repo = current_domain._get_processed_message_repo("default")
        # Older than the 168-hour default.
        _old_marker(repo, "old", hours_ago=200)
        repo.mark("recent", "h")

        # With no explicit retention, the helper reads
        # ``[consume_idempotency.cleanup].retention_hours``.
        assert cleanup_processed_messages(test_domain) == 1
        assert not repo.is_processed("old", "h")
        assert repo.is_processed("recent", "h")

    def test_cleanup_rejects_non_positive_batch_size(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        repo = current_domain._get_processed_message_repo("default")
        with pytest.raises(ValueError, match="batch_size"):
            repo.cleanup_old_markers(retention_hours=168, batch_size=0)

    def test_cleanup_rejects_negative_retention(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        repo = current_domain._get_processed_message_repo("default")
        with pytest.raises(ValueError, match="retention_hours"):
            repo.cleanup_old_markers(retention_hours=-1, batch_size=5000)

    def test_cleanup_helper_is_noop_without_idempotent_consumers(self, test_domain):
        # No projector opted in, so no marker table exists.
        assert current_domain.has_idempotent_consumers is False
        assert cleanup_processed_messages(test_domain) == 0


# An instant in the real past: a marker stamped from real UTC would look years
# younger than this clock says, so the boundary tests below fail if ``mark()``
# ignores the domain clock.
T0 = datetime(2020, 1, 1, 12, 0, 0, tzinfo=UTC)


class TestMarkerAgeOnTheDomainClock:
    """``mark()`` and ``cleanup_old_markers`` measure age on the same clock."""

    def test_clock_ahead_of_real_time_keeps_a_fresh_marker(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        test_domain.clock = FrozenClock(datetime.now(UTC) + timedelta(days=8))
        repo = current_domain._get_processed_message_repo("default")
        repo.mark("m1", "h")

        assert repo.cleanup_old_markers(retention_hours=168, batch_size=5000) == 0
        assert repo.is_processed("m1", "h")

    def test_retention_boundary_follows_the_domain_clock(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        clock = FrozenClock(T0)
        test_domain.clock = clock
        repo = current_domain._get_processed_message_repo("default")
        repo.mark("m1", "h")

        clock.advance(timedelta(hours=167))
        assert repo.cleanup_old_markers(retention_hours=168, batch_size=5000) == 0
        assert repo.is_processed("m1", "h")

        clock.advance(timedelta(hours=2))
        assert repo.cleanup_old_markers(retention_hours=168, batch_size=5000) == 1
        assert not repo.is_processed("m1", "h")

    def test_mark_stamps_processed_at_from_the_domain_clock(self, test_domain):
        _register(test_domain, IdempotentRatingProjector)
        test_domain.clock = FrozenClock(T0)
        repo = current_domain._get_processed_message_repo("default")
        repo.mark("m1", "h")

        rows = repo._dao.query.filter(message_id="m1", handler="h").all().items
        assert len(rows) == 1
        assert rows[0].processed_at == T0

    def test_redelivery_after_cleanup_is_skipped_with_the_clock_ahead(
        self, test_domain
    ):
        _assert_redelivery_skipped_after_cleanup_with_clock_ahead(test_domain)

    @pytest.mark.no_test_domain
    def test_mark_reads_the_clock_of_the_repository_domain(self):
        owner = Domain(name="Owner")
        owner._initialize()
        other = Domain(name="Other")
        other.clock = FrozenClock(T0 + timedelta(days=30))

        with owner.domain_context():
            # Register nothing here. A projector keeps the handler map from its
            # first registration, so registering ``RatingProjector`` in a domain
            # named "Owner" keys it by "Owner.*" types, and every later test in
            # the "Test" domain finds no handler. The marker repository is created
            # on first use, so this test needs no projector.
            owner.clock = FrozenClock(T0)
            repo = owner._get_processed_message_repo("default")

            with other.domain_context():
                repo.mark("m1", "h")

            rows = repo._dao.query.filter(message_id="m1", handler="h").all().items
            assert len(rows) == 1
            assert rows[0].processed_at == T0
