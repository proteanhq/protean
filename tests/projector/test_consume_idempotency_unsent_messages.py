"""An idempotent projector's broker messages survive a failed send (ADR-0017)."""

from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.fields import Identifier, Integer, String
from protean.utils import fqn
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
)
from protean.utils.globals import current_domain
from protean.utils.projection_rebuilder import _truncate_projection

OUT = "out"


class Product(BaseAggregate):
    name = String()


class ReviewApproved(BaseEvent):
    product_id = Identifier()


class ProductStats(BaseProjection):
    product_id = Identifier(identifier=True)
    total_reviews = Integer(default=0)


class AnnouncingProjector(BaseProjector):
    """Store the product's stats and announce the review on a broker."""

    calls: list[str] = []

    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved) -> None:
        type(self).calls.append(event.product_id)
        current_domain.repository_for(ProductStats).add(
            ProductStats(product_id=event.product_id, total_reviews=1)
        )
        current_domain.brokers["default"].publish(OUT, {"n": 1})


def _review_message(product_id: str) -> Message:
    event = ReviewApproved(product_id=product_id)
    headers = MessageHeaders(
        id=f"test::product-{product_id}-0",
        type=ReviewApproved.__type__,
        stream=f"test::product-{product_id}",
    )
    metadata = Metadata(
        headers=headers,
        envelope=MessageEnvelope.build(event.payload),
        domain=DomainMeta(
            fqn=fqn(ReviewApproved),
            kind="EVENT",
            stream_category="test::product",
            version=1,
        ),
    )
    return Message(data=event.payload, metadata=metadata)


def _store_marker(test_domain, product_id: str) -> None:
    """Store the marker a crash after the commit and before the send leaves."""
    repo = test_domain._get_processed_message_repo("default")
    with UnitOfWork():
        repo.mark(
            f"test::product-{product_id}-0",
            fqn(AnnouncingProjector.on_review_approved),
            [(OUT, {"n": 1}, "default")],
        )


def _sent(test_domain) -> list[dict]:
    adapter = test_domain.brokers["default"]._adapter
    return [m.payload for m in adapter.read(OUT, "check", 100)]


@pytest.fixture(autouse=True)
def _register(test_domain):
    AnnouncingProjector.calls = []
    test_domain.register(Product)
    test_domain.register(ReviewApproved, part_of=Product)
    test_domain.register(ProductStats)
    test_domain.register(
        AnnouncingProjector,
        projector_for=ProductStats,
        aggregates=[Product],
        idempotent=True,
    )
    test_domain.init(traverse=False)
    # The ``db`` fixture creates the tables before the registration.
    test_domain.setup_database()


@pytest.mark.transactional
class TestProjectorUnsentMessages:
    def test_a_failed_send_is_sent_on_the_redelivery(self, test_domain, monkeypatch):
        adapter = test_domain.brokers["default"]._adapter
        send = adapter.publish
        failures = {"left": 1}

        def publish(stream, message):
            if failures["left"]:
                failures["left"] -= 1
                raise RuntimeError("broker down")
            return send(stream, message)

        monkeypatch.setattr(adapter, "publish", publish)
        product_id = str(uuid4())
        message = _review_message(product_id)

        with pytest.raises(TransactionError):
            AnnouncingProjector._handle(message)
        AnnouncingProjector._handle(message)

        sent = [m.payload for m in adapter.read(OUT, "check", 100)]
        assert sent == [{"n": 1}]
        assert AnnouncingProjector.calls == [product_id]
        repo = test_domain._get_processed_message_repo("default")
        marker = repo.find_marker(
            f"test::product-{product_id}-0",
            fqn(AnnouncingProjector.on_review_approved),
        )
        assert marker is not None
        assert marker.unsent_messages is None

    def test_a_stored_message_is_sent_without_calling_the_handler(self, test_domain):
        product_id = str(uuid4())
        _store_marker(test_domain, product_id)

        AnnouncingProjector._handle(_review_message(product_id))

        assert _sent(test_domain) == [{"n": 1}]
        assert AnnouncingProjector.calls == []

    def test_a_rebuild_drops_the_stored_messages(self, test_domain):
        product_id = str(uuid4())
        _store_marker(test_domain, product_id)

        _truncate_projection(test_domain, ProductStats, [AnnouncingProjector])
        AnnouncingProjector._handle(_review_message(product_id))

        # The handler runs again and publishes once. The stored copy is gone.
        assert AnnouncingProjector.calls == [product_id]
        assert _sent(test_domain) == [{"n": 1}]
